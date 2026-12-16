# File to initialize power dispatch
import numpy as np
from disp_energy_balance import CAPPED_PERIODS

# Fuels that are a byproduct of another technology (see the must-run handling
# in disp_initialize_power).
BYPRODUCT_FUEL_ACTIVITIES = ('Blast Furnace Gas',)

# Calibration bid markup in EUR/MWh, {technology id: {year: markup}}. Added to a
# generator's cost in the hourly merit order only (it therefore also sets the
# price in hours where that plant is marginal); reported system costs still use
# the plant's real VOM. Old coal (PNL01_01) is cheaper than gas on paper: 150
# puts it behind the gas plants in the historical years. In 2022 this lowers coal
# power below CBS and raises gas power above it.
HISTORICAL_BID_MARKUP = {'PNL01_01': {2022: 150.0, 2025: 150.0}}

# Plants that run flat out in the calibration years (CAPPED_PERIODS) whenever they are available: their bid is set far below every other
# source, so they come first in the merit order of every hour (hour by hour, no look at the annual total). Nuclear (Borssele) does not
# follow the price: its real 2022/2025 use is at its use_min (13.6-13.7 PJ of a 14.1 PJ capacity) while the plain merit order let it
# be curtailed in surplus hours (12.3 PJ in 2025). The cost is the wind and solar that would then be curtailed instead.
MUST_RUN_CALIBRATION = ('PNL01_09',)
MUST_RUN_BID = -3000.0  # EUR/MWh

# 'Flat' generators whose annual use_max IS still applied as the same cap in
# every hour. Biomass - Power NL only: uncapped it burns far more biomass than CBS
# reports (2025: 9.0 TWh of biomass power against 5.1).
HOURLY_CAPPED_FLAT = ('PNL01_12',)

def disp_initialize_power(dimensions, activities, technologies, profiles, tech_use_hourly, iP):

    # Extract Parameters
    nH = dimensions['nH']
    nA = dimensions['nA']
    nAk = dimensions['nAk']
    activities_names = activities.names
    elec_activities = [a for a in activities.entities if a.is_electricity]
    tech_entities = technologies.balancers.entities
    activity_balances = technologies.balancers.activity_balances
    tech_stock = technologies.balancers.stocks.evolution[:, iP]
    tech_subsector = technologies.balancers.subsectors
    tech_category = technologies.balancers.categories
    cap2act = technologies.balancers.cap2acts
    vom_cost = technologies.balancers.costs.voms[:, iP]
    shedding_capacity = technologies.balancers.shedding.capacity
    shedding_limits = technologies.balancers.shedding.limits
    shedding_guarantee = technologies.balancers.shedding.guarantee
    flexibility_form = technologies.balancers.flexibility.form
    flexibility_capacity = technologies.balancers.flexibility.capacity
    flexibility_volume = technologies.balancers.flexibility.volume
    flexibility_losses = technologies.balancers.flexibility.losses
    flexibility_nonnegotiable = technologies.balancers.flexibility.nonnegotiable
    flexibility_range_days = technologies.balancers.flexibility.range_days
    profile_type = profiles.types
    hourly_profiles = profiles.shapes
    # Each hourly profile type's shape, resolved once instead of re-scanning
    # profile_type for every technology that uses it.
    profile_shape_by_type = {name: hourly_profiles[:, i] for i, name in enumerate(profile_type)}

    # === Obtain figures for power dispatch ===
    # Identify generators, shedders, and interconnectors
    tech_generators_coord = np.array(
        (np.array([subsector == 'Inland generation' for subsector in tech_subsector], dtype=bool) |
        np.array([subsector == 'Generation' for subsector in tech_subsector], dtype=bool) |
        np.array([subsector == 'Undispatched' for subsector in tech_subsector], dtype=bool))
    )
    tech_shedding_coord = np.array((shedding_capacity > 0) & (tech_stock > 0), dtype=bool)
    tech_loadshifts_coord = np.logical_and(np.array(flexibility_form) == 'DR shifting', tech_stock > 0)
    # flexibility_form == 'Storage' also covers non-electricity storage (e.g. heat
    # network storage like "Heat LT Network") - restrict to technologies whose own
    # activity is actually electricity (elec_idx is not None), matching elec_activities
    # above, so a non-electricity storage tech that only gains stock in a later period
    # (stock_initial == 0 until then) doesn't get treated as a power-dispatch battery
    # once tech_stock > 0 - see bat_elec_idx below, which assumes every "battery" here
    # has a real position in activities.electricity.names.
    tech_elec_coord = np.array([t.activity.elec_idx is not None for t in tech_entities])
    tech_batteries_coord = np.logical_and.reduce([
        np.array(flexibility_form) == 'Storage', tech_stock > 0, tech_elec_coord
    ])
    # 'Transformer' (dbcompare-backend's own reclassification of same-country
    # 'XC Trade' technologies - see /unify's post-merge fixup) still needs the
    # same hourly power-flow/price-spread treatment as genuine cross-border
    # 'XC Trade' technologies: both move capacity between two priced
    # electricity nodes, just one crosses a country border and the other a
    # voltage tier. Only the subsector label differs now (so other code, e.g.
    # invest_techstocks_def.py's guarantee-availability check, can tell them
    # apart); dispatch itself treats them identically.
    #
    # Also match on CATEGORY=='XC Trade' (restricted to technologies whose
    # own activity is electricity, via tech_elec_coord above) - subsector
    # alone misses a real cross-border electricity trade technology whenever
    # its own subsector was never set to 'XC Trade'/'Transformer' in the
    # first place (e.g. PEU01_03 "Electricity Export to EU": category='XC
    # Trade', subsector='Power NL'; PNL04_01 "Electricity Import from EU":
    # category='XC Trade', subsector='Power EU' - neither subsector value
    # matches the check above). Confirmed live: without this, both fall
    # through to the plain-consumer bucket below instead - export then gets
    # treated as a FIXED, exogenously-decided quantity immune to domestic
    # price signals (keeps growing to its own ceiling regardless of how
    # severe a domestic shortage gets), and import stays locked at exactly
    # zero for the entire horizon, since neither ever enters the
    # price-spread-driven dispatch this function exists to drive. Scoped to
    # tech_elec_coord so a same-category trade technology for a different
    # commodity (e.g. gas, hydrogen) doesn't get pulled into electricity
    # dispatch by category alone.
    tech_interconnectors_coord = (
        np.isin(np.array(tech_subsector), ['XC Trade', 'Transformer']) |
        ((np.array(tech_category) == 'XC Trade') & tech_elec_coord)
    )
    nG = np.sum(tech_generators_coord)

    # Preallocate targets
    gen_per_elec = np.zeros((nG, nAk), dtype=bool)
    gen_xc_costs_hourly = np.zeros((nH, nG))
    gen_availability_hourly = np.zeros((nH, nG))
    gen_balance_hourly = np.zeros((nH, nA, nG))
    elec_demand_hourly = np.zeros((nH, nAk))
    elec_cogenerated = np.zeros((nAk, 1))

    # Build the hourly demand profiles of electricity
    for activity in elec_activities:
        iAk = activity.elec_idx

        # Identify technologies that are not generators, shedders, loadshifters, batteries, or interconnectors
        coord_act = np.zeros(nA, dtype=bool)
        coord_act[activity.idx] = True
        coord_tech = (
            (activity_balances[:, coord_act] != 0).any(axis=1).astype(int) *  # Ensures a column vector
            (1 - tech_shedding_coord.astype(int)) *
            (1 - tech_generators_coord.astype(int)) *
            (1 - tech_loadshifts_coord.astype(int)) *
            (1 - tech_batteries_coord.astype(int)) *
            (1 - tech_interconnectors_coord.astype(int))
        ).astype(bool)
        coord_tech = coord_tech.reshape(-1, 1)
        tech_sel = np.where(coord_tech)[0]

        # Sum their electricity demand
        nT = np.sum(coord_tech)
        for iT in range(nT):
            coord_itb = tech_sel[iT]
            elec_demand_hourly[:, iAk] -= tech_use_hourly[:, coord_itb] * activity_balances[coord_itb, coord_act]
            elec_cogenerated[iAk, 0] += max(0, np.sum(tech_use_hourly[:, coord_itb]) * activity_balances[coord_itb, coord_act])

    # Get the generators descriptions
    generator_techs = [t for t in tech_entities if tech_generators_coord[t.idx]]
    gen_vom = np.array(vom_cost[tech_generators_coord], dtype=float)
    for iG, tech_id in enumerate(np.array(technologies.balancers.ids)[tech_generators_coord]):
        markup = HISTORICAL_BID_MARKUP.get(tech_id, {}).get(int(activities.periods[iP]), 0.0)
        gen_vom[iG] += markup / 3.6  # EUR/MWh -> M EUR/PJ
        if tech_id in MUST_RUN_CALIBRATION and int(activities.periods[iP]) in CAPPED_PERIODS:
            gen_vom[iG] += MUST_RUN_BID / 3.6
    tech_subsector = np.array(tech_subsector)
    # Which of these nG generators are the VOLL/undispatched-electricity
    # placeholder (subsector=='Undispatched', e.g. PNL_UD/PNL_UD_LV) rather
    # than real generation - same order as generator_techs/activity_balance_gen
    # since it's indexed by the same tech_generators_coord mask. Used by
    # disp_power_generators.py to tell a node's REAL local capacity picture
    # apart from "covered, but only because the VOLL backstop stepped in" -
    # see that file's own comment on net_available_hourly for why this
    # distinction has to exist.
    gen_is_voll = (tech_subsector[tech_generators_coord] == 'Undispatched')
    activity_balance_gen = activity_balances[tech_generators_coord, :]
    generators_activity = tech_stock[tech_generators_coord] * cap2act[tech_generators_coord]
    _supply_cap = getattr(technologies.balancers, 'supply_cap', None)
    if _supply_cap is not None:
        generators_activity = np.minimum(generators_activity, _supply_cap[tech_generators_coord])

    # Identify the electricity activity and hourly availability profile per
    # generator, all at once instead of a per-generator Python loop.
    gen_elec_idx = np.array([gen.activity.elec_idx for gen in generator_techs])
    gen_act_idx = np.array([gen.activity.idx for gen in generator_techs])

    # A generator's node is normally its declared primary activity - but a
    # data row can declare one electricity node while its own balance
    # produces onto ANOTHER (confirmed: IESA-Opt's own native PNL01_17
    # "Solar PV - Rest" has activity 'Electricity NL - LV' yet its only
    # electricity balance is +1.0 on 'Electricity NL - HV'). Dispatching it
    # on the declared node leaves its real output balance on the other
    # node, which then gets zeroed out below only for the declared one, so
    # that leftover +1.0 is priced as revenue in the merit-order cost
    # (vom - balance*price): at HV price P the "generator" costs -P, sits at
    # the bottom of the LV merit order, and sets the LV price to -P (-9999.6
    # EUR/MWh whenever HV hit VOLL). Follow the balance instead: when the
    # declared activity carries no balance for this generator and exactly one
    # electricity activity has a positive one, that activity is its node.
    act_elec_idx = np.array([a.elec_idx if a.elec_idx is not None else -1 for a in activities.entities])
    is_elec_act = act_elec_idx >= 0
    declared_balance = activity_balance_gen[np.arange(nG), gen_act_idx]
    positive_elec = (activity_balance_gen > 0) & is_elec_act[None, :]
    for iG in np.where((declared_balance == 0) & (positive_elec.sum(axis=1) == 1))[0]:
        gen_act_idx[iG] = np.argmax(positive_elec[iG])
        gen_elec_idx[iG] = act_elec_idx[gen_act_idx[iG]]

    gen_per_elec[np.arange(nG), gen_elec_idx] = True
    activity_balance_gen[np.arange(nG), gen_act_idx] = 0

    # Emission-type activity_balances columns are now positive-for-emitters
    # (IESA-Opt convention). gen_balance_hourly is only ever consumed by
    # disp_power_generators.py's merit-order price einsum, where an unflipped
    # sign here would turn a carbon price into a carbon subsidy - negate just
    # those columns of this local copy so the priced balance matches the old
    # (negative-for-emitters) convention that einsum was written against.
    coord_emission_act = np.array([a.is_emission for a in activities.entities])
    activity_balance_gen[:, coord_emission_act] = -activity_balance_gen[:, coord_emission_act]

    gen_profile_matrix = np.column_stack([profile_shape_by_type[gen.profile] for gen in generator_techs])  # (nH, nG)
    gen_availability_hourly[:, :] = gen_profile_matrix * generators_activity[None, :]

    # Annual use ceiling (technology_stocks.use_max) for weather-driven generators and the
    # HOURLY_CAPPED_FLAT plants, in the calibration years only (CAPPED_PERIODS): scale the hourly
    # availability so its annual total cannot exceed it. From 2030 on Sim assumes the stock exists and
    # runs it as far as the hours allow; anything the stock cannot cover is penalised in the next period
    # through the scarcity price (see disp_energy_balance.py). Other dispatchable ('Flat' profile)
    # plants are NOT capped even then: their use_max values are annual 2022/2025 CBS calibration totals,
    # and applying them as the same cap in every hour left the plants unable to run in peak hours (lost
    # load). Their output is compared with CBS afterwards instead.
    _use_max = getattr(technologies.balancers.stocks, 'use_max', None)
    if _use_max is not None and activities.periods[iP] in CAPPED_PERIODS:
        _gen_cap = _use_max[tech_generators_coord, iP]
        for iG in np.where(np.isfinite(_gen_cap))[0]:
            if generator_techs[iG].profile == 'Flat' and np.array(technologies.balancers.ids)[tech_generators_coord][iG] not in HOURLY_CAPPED_FLAT:
                continue
            _avail = gen_availability_hourly[:, iG].sum()
            if _avail > _gen_cap[iG] > 0:
                gen_availability_hourly[:, iG] *= _gen_cap[iG] / _avail

    # Byproduct-fuel generators (CCGT BFG burns the steelworks' blast-furnace
    # gas). That gas is a byproduct: whatever the steel route produces is
    # burnt in the plant or flared, and flaring emits the same CO2. So the
    # plant is must-run up to the gas the steel technologies actually make,
    # not a price-taker on a fuel price - dispatching it on the BFG price
    # (135 vs an electricity price of 27-43) switched it off, 18.6 -> 2.2 PJ
    # of output from 2022 to 2025, where IESA-Opt holds 11.5 PJ (= the whole
    # BFG supply / the plant's 1.96 gas per unit of electricity). Two parts:
    # (1) cap annual availability at the gas left over, (2) drop the plant's fuel
    # and carbon cost from its merit-order cost (its emissions are still
    # reported from tech_use x activity_balances elsewhere, untouched).
    # Left over = what the producers actually run minus what the other consumers
    # (CHP BFG) burn, both from this year's current balancing pass.
    for byproduct in BYPRODUCT_FUEL_ACTIVITIES:
        if byproduct not in activities_names:
            continue
        iBy = activities_names.index(byproduct)
        others = ~tech_generators_coord
        supply = max(0.0, float(np.sum(tech_use_hourly[:, others], axis=0) @ activity_balances[others, iBy]))
        for iG in np.where(activity_balance_gen[:, iBy] < 0)[0]:
            max_energy = supply / -activity_balance_gen[iG, iBy]
            available = gen_availability_hourly[:, iG].sum()
            if available > max_energy:
                gen_availability_hourly[:, iG] *= max_energy / available
            activity_balance_gen[iG, :] = 0

    # gen_xc_costs_hourly stays all-zero: it used to be populated here for
    # 'Inland generation' generators via an interconnector-price lookup, but
    # that lookup compared profiles.interconnectors (a plain list) to a str
    # with `==`, which is unconditionally False - the branch never ran for
    # any dataset. Confirmed via a real A/B run (repairing the comparison
    # to be element-wise) that this is NOT behaviour-neutral - it does
    # change energy_prices/hourly_power_prices - but leaves system_costs
    # and system_emissions bit-identical across the full 2022-2050 horizon.
    # Removed as dead code; the repaired form and its measured impact are
    # kept on branch experiment/interconnector-price-fix (commit aba6bb4)
    # if this pricing behaviour is ever wanted as a deliberate modelling
    # change instead.

    # Obtain the hourly activity balances for every generator at once
    gen_balance_hourly[:, :, :] = np.broadcast_to(activity_balance_gen.T, (nH, nA, nG))

    gen_per_elec = gen_per_elec.astype(bool)

    # === Obtain figures for shedding of technologies ===
    shedding_techs = [t for t in tech_entities if tech_shedding_coord[t.idx]]
    nS = len(shedding_techs)

    # Preallocate targets
    shed_min_demand_hourly = np.zeros((nH, nS))
    shed_max_demand_hourly = np.zeros((nH, nS))
    shed_max_volume_hourly = np.zeros((nH, nS))
    shed_min_volume_hourly = np.zeros((nH, nS))
    shed_per_elec = np.zeros((nS, nAk), dtype=bool)
    shed_multiplier = np.zeros((nS, 1))

    # Shed guarantee
    shedding_guarantee_values = shedding_guarantee[tech_shedding_coord]
    shedding_limits_values = shedding_limits[tech_shedding_coord]
    shedding_capacity_values = shedding_capacity[tech_shedding_coord]

    # Shedding VOM - plays the same role for disp_power_generators' own
    # VOLL-avoidance check (see xc_vom's identical use for interconnectors)
    # as the delivered cost of curtailing this technology's demand instead
    # of paying the flat VOLL ceiling for the residual gap.
    shed_vom = vom_cost[tech_shedding_coord]

    # Obtain the min and max profiles
    tech_stock_shedding = tech_stock[tech_shedding_coord]
    cap2act_shedding = cap2act[tech_shedding_coord]

    for iS, shed in enumerate(shedding_techs):

        # Identify which electricity activities are involved
        elec_balance = 0
        for act in elec_activities:
            act_use = -shed.activity_balances[act.idx]
            if act_use > 0:
                shed_per_elec[iS, act.elec_idx] = True
                elec_balance = act_use

        # Save the shed multiplier
        shed_multiplier[iS, 0] = elec_balance

        # Get the hourly availability profiles of the shedding technologies.
        # shedding_capacity is now IESA-Opt's own convention: a plain
        # fraction (0-1) of installed capacity, matching IESA-Opt's
        # shed_capacity_percentage (Technologies sheet, "Asymetric
        # flexibility / Shedding capacity", now labeled "[%]"). IESA-Opt
        # derives its own absolute per-unit-capacity ceiling as
        # shed_capacity_percentage * peak(hourly_profile) * cap2act (see
        # julia-backend/src/parameters.jl's compute_shed_capacity!, used in
        # model/hourly.jl as shed_capacity(t,ps) * techStock(t,ps)) rather
        # than using the raw percentage directly - the peak-of-profile
        # factor is the piece Sim's old formula never had an equivalent of.
        # Sim's own hourly profiles are sum-normalized (integrate to 1.0
        # across the year - see HourlyProfiles sheet), so a Flat profile's
        # peak works out to ~1/8760, giving this the same order of
        # magnitude as the old "-EnergyBalance!CFrow/8760" formula it
        # replaces, just derived from Sim's own profile shapes instead of a
        # hand-written Excel formula referencing a value that's easy to get
        # out of sync with the technology's own actual profile.
        shed_profile = profile_shape_by_type[shed.profile]
        shed_peak_profile = np.max(shed_profile)
        ref_profile = (tech_stock_shedding[iS] * elec_balance *
                    cap2act_shedding[iS] * shed_profile)
        shed_potential = np.minimum(
            ref_profile * shedding_limits_values[iS],
            tech_stock_shedding[iS] * cap2act_shedding[iS] * shed_peak_profile * shedding_capacity_values[iS])

        # Get the min and max demands and shedding profiles
        shed_max_demand_hourly[:, iS] = ref_profile
        shed_min_demand_hourly[:, iS] = ref_profile - shed_potential
        # A shedding technology with zero stock in this period (e.g. not yet
        # invested into) has an all-zero ref_profile - dividing by its sum
        # would be 0/0 (NaN), which then poisons every activity the
        # technology touches, even where its own coefficient is 0 (NaN * 0
        # is still NaN). No reference profile means no meaningful volume
        # share to derive, so leave these at their zero-initialized default.
        ref_profile_sum = np.sum(ref_profile)
        if ref_profile_sum != 0:
            shed_max_volume_hourly[:, iS] = shed_max_demand_hourly[:, iS] / ref_profile_sum
            shed_min_volume_hourly[:, iS] = shed_min_demand_hourly[:, iS] / ref_profile_sum

    shed_per_elec = shed_per_elec.astype(bool)

    # === Obtain figures for load-shifting technologies ===
    loadshift_techs = [t for t in tech_entities if tech_loadshifts_coord[t.idx]]
    nL = len(loadshift_techs)

    # Preallocate targets
    loadshifts_demand_hourly = np.zeros((nH, nL))
    loadshifts_per_elec = np.zeros((nL, nAk), dtype=bool)
    loadshifts_per_uoa = np.zeros((nL, 1))
    loadshifts_efficiencies = 0
    loadshifts_capacities = 0
    loadshifts_min = 0
    loadshifts_range = 0

    # If there are loadshift technologies
    if nL > 0:
        loadshifts_efficiencies = 1 - flexibility_losses[tech_loadshifts_coord]
        loadshifts_capacities = flexibility_capacity[tech_loadshifts_coord] * tech_stock[tech_loadshifts_coord]
        loadshifts_min = flexibility_nonnegotiable[tech_loadshifts_coord]
        loadshifts_range = flexibility_range_days[tech_loadshifts_coord]

        # Obtain reference profiles
        tech_stock_loadshifts = tech_stock[tech_loadshifts_coord]
        cap2act_loadshifts = cap2act[tech_loadshifts_coord]

        for iL, loadshift in enumerate(loadshift_techs):

            # Identify which electricity activities are involved
            elec_balance = 0
            for act in elec_activities:
                act_use = -loadshift.activity_balances[act.idx]
                if act_use > 0:
                    loadshifts_per_elec[iL, act.elec_idx] = True
                    elec_balance = act_use
                    loadshifts_per_uoa[iL, 0] = act_use

            # Get the demand profile of the load-shifting technologies
            loadshifts_demand_hourly[:, iL] = (tech_stock_loadshifts[iL] * elec_balance *
                                            cap2act_loadshifts[iL] * profile_shape_by_type[loadshift.profile])

    # === Obtain figures for batteries ===
    battery_techs = [t for t in tech_entities if tech_batteries_coord[t.idx]]
    nB = len(battery_techs)

    # Preallocate targets
    bat_per_elec = np.zeros((nB, nAk), dtype=bool)
    bat_efficiency = 0.5
    bat_capacity = 0
    bat_volume = 0
    bat_vom = 0
    bat_stock = 0

    # Only if there are batteries
    if nB > 0:

        # Extract other necessary parameters
        bat_efficiency = 1 - flexibility_losses[tech_batteries_coord]
        bat_capacity = flexibility_capacity[tech_batteries_coord]
        bat_volume = flexibility_volume[tech_batteries_coord]
        bat_vom = vom_cost[tech_batteries_coord]
        bat_stock = tech_stock[tech_batteries_coord]

        # Identify the electricity activity for every battery at once
        bat_per_elec = np.zeros((nB, nAk)) # Preallocate
        bat_elec_idx = np.array([bat.activity.elec_idx for bat in battery_techs])
        bat_per_elec[np.arange(nB), bat_elec_idx] = 1

        bat_per_elec = bat_per_elec.astype(bool)

    # === Obtain figures for the interconnectors ===
    interconnector_techs = [t for t in tech_entities if tech_interconnectors_coord[t.idx]]
    nI = len(interconnector_techs)

    # Preallocate targets
    xc_efficiencies = np.zeros((nI, 1))
    xc_per_elec = np.zeros((nAk, nAk, nI), dtype=bool)
    xc_demand = np.zeros((nH, nI))
    xc_supply = np.zeros((nH, nI))
    # to/from index arrays for disp_power_generators' own VOLL-avoidance check
    # (an electricity node whose local generators can't meet demand should
    # still check whether a connected interconnector/transformer can close
    # the gap before falling back to VOLL) - preallocated here (not just
    # inside the nI>0 branch below) so they're valid, empty arrays rather
    # than undefined names when a dataset has no interconnectors at all.
    xc_to_idx = np.zeros(nI, dtype=int)
    xc_from_actidx = np.zeros(nI, dtype=int)
    xc_from_elecidx = np.zeros(nI, dtype=int)

    # Interconnector VOM
    xc_vom = vom_cost[tech_interconnectors_coord]

    # Identify the to and froms and the efficiencies
    techStock_interconnectors = tech_stock[tech_interconnectors_coord]
    cap2act_interconnectors = cap2act[tech_interconnectors_coord]

    if nI > 0:
        # Identify the to/from coordinates and efficiencies for every
        # interconnector at once instead of a per-interconnector loop.
        iAk_to_arr = np.array([xc.activity.elec_idx for xc in interconnector_techs])

        xc_balance_matrix = np.array([xc.activity_balances for xc in interconnector_techs])  # (nI, nA)
        from_idx_arr = np.argmax(xc_balance_matrix < 0, axis=1)  # first negative entry per interconnector

        activity_elec_idx = np.array([
            a.elec_idx if a.elec_idx is not None else -1 for a in activities.entities
        ])
        iAk_from_arr = activity_elec_idx[from_idx_arr]

        # Save the links
        xc_per_elec[iAk_to_arr, iAk_from_arr, np.arange(nI)] = True
        xc_to_idx = iAk_to_arr
        xc_from_actidx = from_idx_arr
        xc_from_elecidx = iAk_from_arr

        # Efficiency - an interconnector whose activity_balances row has no
        # negative entry at all (from_idx_arr then falls back to argmax's
        # index-0 tie-break, whatever that entry's sign) would divide by
        # zero here; fall back to 100% efficiency (no loss) for that one
        # interconnector rather than propagate inf/NaN into xc_supply below.
        from_balance = xc_balance_matrix[np.arange(nI), from_idx_arr]
        safe_from_balance = np.where(from_balance != 0, from_balance, 1.0)
        xc_efficiencies[:, 0] = np.where(from_balance != 0, -1 / safe_from_balance, 1.0)

        # Get the hourly availability profiles of the XC technologies
        ref_profile_matrix = np.column_stack([profile_shape_by_type[xc.profile] for xc in interconnector_techs])  # (nH, nI)

        # Supply and demand profiles
        xc_demand[:, :] = ref_profile_matrix * techStock_interconnectors[None, :] * cap2act_interconnectors[None, :]
        xc_supply[:, :] = -xc_demand * xc_efficiencies[:, 0][None, :]

    xc_per_elec = xc_per_elec.astype(bool)

    return (gen_vom, gen_balance_hourly, gen_availability_hourly, gen_xc_costs_hourly,
            gen_per_elec, elec_demand_hourly, shedding_guarantee_values, shed_max_volume_hourly,
            shed_min_volume_hourly, shed_per_elec, shed_max_demand_hourly,
            shed_min_demand_hourly, shed_multiplier, shed_vom, loadshifts_efficiencies, loadshifts_capacities,
            loadshifts_min, loadshifts_per_uoa, loadshifts_range, loadshifts_per_elec,
            loadshifts_demand_hourly, bat_efficiency, bat_capacity, bat_volume,
            bat_per_elec, bat_vom, bat_stock,
            xc_efficiencies, xc_vom, xc_per_elec, xc_demand, xc_supply, elec_cogenerated,
            xc_to_idx, xc_from_actidx, xc_from_elecidx, gen_is_voll,
            tech_generators_coord, tech_shedding_coord,
            tech_loadshifts_coord, tech_batteries_coord, tech_interconnectors_coord)
