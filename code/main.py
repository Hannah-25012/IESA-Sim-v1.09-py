# Main file from which all modules are called sequentially
import os
import sys

# The pipeline is organized by phase into subfolders (read/, initialize/, invest/,
# dispatch/, postprocess/, write/), but every module still uses flat
# `from module import thing` imports rather than package-qualified ones, so each
# phase folder needs to be on sys.path directly.
_code_dir = os.path.dirname(os.path.abspath(__file__))
for _phase_dir in ('read', 'initialize', 'invest', 'dispatch', 'postprocess', 'write'):
    _phase_path = os.path.join(_code_dir, _phase_dir)
    if _phase_path not in sys.path:
        sys.path.insert(0, _phase_path)

import time
import pickle
import numpy as np
from pathlib import Path
from mod0_read_data_save_duck import mod0_read_data_save_duck
from mod0_load_duckdb import load_from_duckdb
from mod1_initialize import mod1_initialize
from entities import link_entities
from mod2_invest import mod2_invest
from mod3_dispatch import mod3_dispatch
from mod4_postprocessing import mod4_postprocessing
from mod5_results import mod5_results
from mod6_save_duckdb import save_state_duckdb, save_excel_duckdb
from datastructures import Struct
from period_balances import apply_period_balances

def main(settings):

    # Record start time
    t_start = time.perf_counter()

    # Beginning message
    print("We are now going to start solving the defined simulation scenario")

    # Implement the settings
    input_file = settings['input']
    output_path = os.path.join('output', settings['scenario_name'])
    # results_write() (called from mod5_results, below) writes Excel reports
    # into output_path directly and doesn't create it first - only the
    # pickle-saving step further down does its own mkdir. A fresh checkout
    # (or container) with no output/ directory yet would otherwise crash
    # here, so ensure it exists up front regardless of save_output.
    os.makedirs(output_path, exist_ok=True)
    read_input = settings['read_input']
    save_output = settings['save_output']
    year_end = settings['year_end']
    plot_price_duration = settings['plot_price_duration']
    # Rolling-horizon foresight - off by default (a single myopic pass,
    # byte-identical to every run before this setting existed). When on,
    # run_pass() below is called foresight_passes times: pass 1 is the same
    # myopic run as always; each pass after that has invest_tech_LCOPs.py
    # discount each technology's own future fuels/emissions cost using the
    # PREVIOUS pass's own realized yearly price trajectory as its stand-in
    # for "the future" - the only concrete future available, since true
    # future prices don't exist until some pass has already produced them
    # (see invest_tech_LCOPs.py's own docstring for what this does and
    # doesn't change, and why). Only the LAST pass's results are kept.
    #
    # foresight_source='opt' replaces that self-iteration with a single
    # already-solved Opt results DB (foresight_from_opt.py): Opt jointly
    # solves its whole horizon by default, i.e. genuine perfect foresight,
    # so there is no fixed point to iterate toward - foresight_passes is
    # forced to 1 and the reference is built once, from Opt, inside pass 1.
    foresight = settings.get('foresight', False)
    foresight_source = settings.get('foresight_source', 'sim')
    foresight_opt_db = settings.get('foresight_opt_db')
    if foresight_source == 'opt':
        foresight = True
        foresight_passes = 1
    else:
        foresight_passes = settings.get('foresight_passes', 2) if foresight else 1
    # Frozen-mix scenario - off by default (byte-identical to a normal run).
    # When on, every investment routine that competes technologies against
    # each other - invest_tech_choices_per_act.py (feeds driver/energy/
    # nerghg/ccus technology choice), invest_driver_technologies.py,
    # invest_power_technologies.py, invest_nerghg_technologies.py, and both
    # the main LCOP-ordered fill tiers AND the final scarcity fallback inside
    # invest_energy_technologies.py - size new/replacement capacity by each
    # activity's OWN existing stock shares instead of ranking by
    # multicriteria/LCOP/SPBT: "nothing changes, expired capacity gets
    # replaced like-for-like." Falls back to the normal competitive/
    # winner-take-all pick for any activity/technology with zero current
    # stock (nothing to freeze there), and a technology's own stock_deploy
    # build-rate pace cap still applies even under frozen_mix - a demand
    # spike that outpaces what an incumbent can physically build in a period
    # still spills onto a competitively-chosen technology, deliberately, not
    # a gap to close (see invest_energy_technologies.py's own comment).
    # invest_ccus_technologies.py's own LCOP fallback tier is untouched - a
    # prior session confirmed it's dead code, unreachable with real data.
    frozen_mix = settings.get('frozen_mix', False)
    # frozen_from (a year) - with frozen_mix on, freeze the technology mix only for periods AFTER this year. Periods up to and including it run
    # exactly as a normal run, so a "nothing changes" baseline can start from the normal Sim's own values at that year (e.g. 2025) instead of
    # diverging from the first period. Unset = frozen in every period, as before.
    frozen_from = settings.get('frozen_from')
    # Policy-subsidy counterfactual - on by default (byte-identical to every
    # run before this setting existed). When false, zeroed right after
    # load_from_duckdb below, before either invest_tech_LCOPs.py (which
    # discounts a subsidized technology's effective investment/VOM cost with
    # these same arrays) or results_policy_cashflows.py (which reports the
    # resulting cashflow) ever see them - one intervention point instead of
    # a flag check duplicated in both. Taxes are a cost, not a subsidy, and
    # stay untouched.
    apply_subsidies = settings.get('apply_subsidies', True)
    # Leg mode - off by default (byte-identical to a normal run). On for a Sim leg that continues a finished run from the period before its
    # first period (handoff sim_continue with prev=...): the leg's first period then reads the carried previous-period prices and generator
    # indicators and invests in power like any later period. See leg_carry.py.
    leg_mode = settings.get('leg_mode', False)
    debug_dump = os.path.join('output', settings['scenario_name']) if settings.get('debug_dump', False) else None
    print("Settings were successfully implemented")

    # Read the data from the excel input file into the database, if requested.
    # db_path picks which duckDB file to read from/write to - defaults to
    # SIMmodel.duckdb in the working directory, but can be pointed at any
    # saved snapshot (e.g. to run straight off a previously-built database
    # without touching Excel at all, by setting read_input to false).
    db_path = settings.get('db_path') or "SIMmodel.duckdb"
    if read_input is True:
        print(f"Reading the excel file {input_file} into {db_path} ...")
        mod0_read_data_save_duck(input_file, db_path)
        print("The input data was retrieved successfully from the excel file")

    def run_pass(pass_num, foresight_reference):
        """One full, independent run of the horizon, from a fresh load of
        db_path, using foresight_reference (or None for the myopic
        baseline) for every period's LCOP. Fully independent of any other
        pass - load_from_duckdb/mod1_initialize both build brand new arrays
        every call, so nothing here can leak state between passes."""

        # Either way, the simulation runs off the database, not off dicts
        # built straight from Excel or off a stale pickle - it's the single
        # source of truth from here on.
        print(f"Loading input data from {db_path} ...")
        parameters, types, activities, profiles, technologies, agents, policies = load_from_duckdb(db_path)
        print("The input data was successfully loaded from the database")

        if not apply_subsidies:
            policies.subsidies.values[:] = 0
            policies.feedins.values[:] = 0
            print("apply_subsidies=false - investment and feed-in subsidy values zeroed")

        print(f"Time elapsed: {time.perf_counter() - t_start:.2f} seconds")

        # Initialize the simulation
        print("Initializing the simulation...")
        dimensions, types, activities, technologies, results = mod1_initialize(
            settings, types, activities, technologies, agents, policies
        )
        print("Initialization complete.")

        # Build the Activity/Technology/Infrastructure object graph (real
        # cross-references, resolved once here) on top of the now-finalized
        # arrays, so invest/dispatch/post-processing code can navigate
        # relationships (tech.activity, activity.technologies, ...) instead of
        # re-deriving index lists.
        activity_entities, tech_entities, infra_entities = link_entities(activities, technologies)
        activities.entities = activity_entities
        technologies.balancers.entities = tech_entities
        technologies.infra.entities = infra_entities
        print(f"Time elapsed: {time.perf_counter() - t_start:.2f} seconds")

        # Earlier investments of a leg that continues a run (fleet_vintage in the seeded DB): charged in capital_new_investment (leg_carry.py).
        from leg_carry import load_inherited_vintages
        print(f"inherited vintages loaded: {load_inherited_vintages(db_path, technologies)}")

        if leg_mode:
            from leg_carry import load_leg_carry
            print(f"leg_mode: carried previous-period state loaded: {load_leg_carry(db_path, technologies, activities)}")

        # Opt-sourced foresight: build the reference here, on pass 1, the
        # first point activity names/periods/fallback prices all exist -
        # unlike the self-iterated case, this reference doesn't change
        # between periods within the pass (foresight_passes is forced to 1,
        # so there is no later pass to rebuild it from anyway).
        if foresight_source == 'opt' and foresight_reference is None:
            from foresight_from_opt import load_opt_price_reference
            foresight_reference, opt_coverage = load_opt_price_reference(
                foresight_opt_db,
                activities.periods,
                activities.energies.names,
                activities.emissions.names,
                activities.energies.prices.initialized,
                activities.emissions.prices.initialized,
                price_ranges_hours=activities.energies.prices.price_ranges_hours,
            )
            print(f"Opt-fed foresight coverage: {opt_coverage}")

        # Begin the sequential running of modules for all periods
        if foresight:
            print(f"Simulation is on... (foresight pass {pass_num}/{foresight_passes}, "
                  f"source={foresight_source})")
        else:
            print("Simulation is on...")
        periods = activities['periods']
        n_periods = sum(year_end >= periods)

        # Loop through the periods
        for iP in range(n_periods):
            print(f"Now solving the period: {periods[iP]}...")

            # Per-period coefficients from IESA-Opt's efficiency learning (no-op without entries)
            apply_period_balances(technologies, iP)

            # Call the invest module
            print(f"-Determining investments for the period: {periods[iP]}...")
            activities, technologies = mod2_invest(
                dimensions, parameters, activities, technologies, agents, policies, iP,
                foresight_reference=foresight_reference,
                frozen_mix=frozen_mix and (frozen_from is None or periods[iP] > frozen_from), leg_mode=leg_mode,
                debug_dump=debug_dump
            )
            print("-Investment module routine complete.")
            print(f"Time elapsed: {time.perf_counter() - t_start:.2f} seconds")

            # Call the energy module
            print(f"-Determining the operation of technologies for the period: {periods[iP]}...")
            activities, technologies = mod3_dispatch(
                dimensions, parameters, activities, technologies, profiles, policies, iP
            )
            print("-Operation of technologies determined.")

            # Call the post-process module
            print(f"-Postprocessing parameters for the period: {periods[iP]}...")
            activities, technologies, results = mod4_postprocessing(
                dimensions, parameters, types, activities, technologies, profiles, policies, results, iP
            )
            print("-Parameters postprocessed.")

            # Message for finalized period
            # The decommissioning matrix as the NEXT period will find it: planned retirements, the expiry of every investment so far, the
            # "primary" technologies' retirements invest_techstocks_def wrote forward, and the corrections for retrofits. A later leg that
            # continues this run from this period starts from exactly this matrix (handoff_tier1.seed_sim_from_sim, prev=...) - none of it
            # can be rebuilt from the database alone.
            _bal = technologies.balancers
            if getattr(_bal, 'decom_after', None) is None:
                _bal.decom_after = np.zeros(np.shape(_bal.decommissionings) + (n_periods,), dtype=float)
            _bal.decom_after[:, :, iP] = _bal.decommissionings

            print(f"Period {periods[iP]} was finalized.")
            print(f"Time elapsed: {time.perf_counter() - t_start:.2f} seconds")

        if foresight:
            print(f"Foresight pass {pass_num}/{foresight_passes} is over.")
        else:
            print("Simulation is over.")

        return dimensions, parameters, types, activities, technologies, profiles, agents, policies, results

    # Pass 1 always starts from foresight_reference=None - with foresight off
    # (or foresight_source='sim', the self-iterated case) that means plain
    # myopic, reproducing the pre-foresight behavior exactly; run_pass fills
    # it in from Opt instead when foresight_source='opt'. Either way
    # foresight_passes is 1 there, so this loop runs exactly once.
    reference = None
    for pass_num in range(1, foresight_passes + 1):
        (dimensions, parameters, types, activities, technologies, profiles,
         agents, policies, results) = run_pass(pass_num, reference)
        if pass_num < foresight_passes:
            # Captured AFTER the pass completes, when .yearly holds every
            # period's own realized price (see post_prices.py) - this
            # becomes "the future" the next pass's LCOP calls look up.
            reference = Struct(
                energy_prices=activities.energies.prices.yearly.copy(),
                emission_prices=activities.emissions.prices.yearly.copy(),
                # each period's hourly price ranges too, so a shedding / demand-response technology's
                # future electricity cost is its cheap-hours price, as it is for today's period
                energy_price_ranges=activities.energies.prices.ranges.copy(),
            )

    # Generate the results
    print("Generating the results post-simulation...")
    results = mod5_results(
        dimensions, types, parameters, activities, technologies, agents, policies, results, output_path, plot_price_duration
    )
    print("Results generated successfully.")

    # Note: The commented-out part saves output to .mat file (if interaction with matlab is desired)
    # if save_output:
    #     output_file = os.path.join(output_path, '_variables.mat')
    #     from scipy.io import savemat
    #     savemat(output_file, {
    #         'dimensions': dimensions,
    #         'parameters': parameters,
    #         'types': types,
    #         'activities': activities,
    #         'technologies': technologies,
    #         'profiles': profiles,
    #         'results': results
    #     })
    #     print(f"Output saved to {output_file}")

    # Save output to .pkl file (better if the code runs only in Python)
    if save_output:
        output_file = Path(output_path) / 'simulation_results.pkl'
        output_file.parent.mkdir(parents=True, exist_ok=True)
        with open(output_file, 'wb') as file:
            pickle.dump({
                'dimensions': dimensions,
                'parameters': parameters,
                'types': types,
                'activities': activities,
                'technologies': technologies,
                'profiles': profiles,
                'results': results
            }, file)
        print(f"Output successfully saved to {output_file}")

        # Same output, as relational duckDB databases instead of a pickle:
        # one mirroring the Excel reports, one mirroring the full state above.
        # excel_db goes first and unconditionally - it's what
        # /outputs/{name}/results actually reads (see app.py's
        # _summarize_output) and what the results-download zip bundles.
        excel_db_path = str(Path(output_path) / 'simulation_excel.duckdb')
        save_excel_duckdb(types, activities, technologies, agents, results, excel_db_path)

        # save_state_duckdb writes full 8760-hour resolution across every
        # technology/activity and period as long-format tables (tens of
        # millions of rows, 800MB-1GB+) - nothing in the API path ever reads
        # it back (deliberately left out of the download zip - see app.py),
        # and building it has been enough to OOM-kill the container
        # mid-write. Off by default; settings.get (not settings[...]) so any
        # caller that predates this flag still gets the old always-on
        # behavior. Ordered after excel_db so a crash here no longer takes
        # the actually-used results down with it.
        if settings.get('save_state_duckdb', True):
            state_db_path = str(Path(output_path) / 'simulation_state.duckdb')
            save_state_duckdb(dimensions, parameters, types, activities, technologies, profiles, results, agents, state_db_path)


    # Print the last time stamp
    print(f"Total time elapsed: {time.perf_counter() - t_start:.2f} seconds")
