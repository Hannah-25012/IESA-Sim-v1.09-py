# File to obtain the system costs of the energy transition
import numpy as np

def results_system_costs(dimensions, parameters, activities, technologies, results):

    # Extract parameters
    nP = dimensions['nP']
    nCc = dimensions['nCc']
    exports_value = parameters.exports_value
    activity_entities = activities.entities
    tech_entities = technologies.balancers.entities
    infra_entities = technologies.infra.entities
    energy_prices = activities.energies.prices.yearly
    inv_cost = technologies.balancers.costs.investments
    fom_cost = technologies.balancers.costs.foms
    vom_cost = technologies.balancers.costs.voms
    annuity_fact = technologies.balancers.costs.annuity
    tech_use = technologies.balancers.use.yearly
    tech_stock = technologies.balancers.stocks.evolution
    inv_cost_infra = technologies.infra.costs.investments
    fom_cost_infra = technologies.infra.costs.foms
    annuity_fact_infra = technologies.infra.costs.annuity
    tech_stock_infra = technologies.infra.stocks.evolution
    energy_exports = results.exports
    cost_categories = results.costs.categories

    # Obtain system costs for each indicator
    system_costs = np.zeros((nCc, nP))

    # Capital costs
    cost_coord = np.array(cost_categories) == 'capital'
    for iP in range(nP):

        # CHECK: Note of Manuel - % Simple definition based on stocks and current overnight costs
        # (although not the most accurate definition, it allows for a better comparisson against IESA-Opt) for the prev definition: v1.08

        # Include Balancing technologies
        for tech in tech_entities:
            # subsector='Undispatched' (VOLL, Value of Lost Load) and
            # "Indirect - <gas> <sector>" (IESA-Opt's own baseline non-
            # energy-GHG accounting) aren't physical capital at all - VOLL is
            # a scarcity-price placeholder and "Indirect -" technologies just
            # track what gets emitted before any abatement choice - see
            # invest_techstocks_def.py's own guaranteed-availability comments
            # for why their tech_stock is forced to a large, constant value
            # every period. This capital-cost formula charges an annualized
            # cost for *holding* tech_stock every period regardless of when
            # it was built, so forcing a large stock onto an accounting
            # placeholder charges a large, recurring, entirely fictitious
            # capital cost for it every single period (confirmed: one merged
            # run charged 71.7 BEUR for VOLL's stock alone in a single
            # period - not a one-time investment artifact, since zeroing the
            # separate technology_investments bookkeeping for these same
            # technologies left this number completely unchanged). Neither
            # technology exists in IESA-Sim's own native workbook with a
            # forced stock this large (VOLL's own native stock_initial is
            # already its full intended value, and "Indirect -" doesn't
            # exist there at all), so excluding them here has no native Sim
            # effect - it only removes a phantom charge unique to
            # unmatched Opt-sourced accounting placeholders.
            if tech.subsector == 'Undispatched' or tech.name.startswith('Indirect - '):
                continue
            system_costs[cost_coord, iP] += annuity_fact[tech.idx] * tech_stock[tech.idx, iP] * inv_cost[tech.idx, iP]

        # Include Infrastructure technologies
        for infra in infra_entities:
            system_costs[cost_coord, iP] += annuity_fact_infra[infra.idx] * tech_stock_infra[infra.idx, iP] * inv_cost_infra[infra.idx, iP]

    # Capital cost of NEW investments only, reported next to (not instead of)
    # the whole-stock 'capital' line above. IESA-Opt charges an annuity only
    # on investments made in its decision periods (each vintage for as long
    # as it lives, retrofits likewise) and treats the initial stock as sunk,
    # whereas the stock-based line above also bills every asset that already
    # existed in the base year (cars, planes, refineries ...: ~40 of Sim's
    # 50 BEUR in 2022 on the merged database). This line applies Opt's rule
    # to Sim's own investments so the two engines' capital costs compare
    # like for like. Kept out of results.costs.system / cost_categories on
    # purpose: it is an alternative view of 'capital', and adding it as a
    # category would double-count it in every total. Infrastructure
    # technologies are added below.
    periods_years = np.array(activities.periods, dtype=float)
    tech_investments = technologies.balancers.investments
    tech_lifetimes = np.asarray(technologies.balancers.costs.lifetimes, dtype=float)
    not_placeholder = np.array([not (t.subsector == 'Undispatched' or t.name.startswith('Indirect - '))
                                for t in tech_entities])
    capital_new = np.zeros(nP)
    for iP in range(nP):
        for iJ in range(iP + 1):
            # A vintage built in period iJ is charged in every period it is
            # still alive (age < lifetime), same window as Opt's InvMat_lifeTime.
            alive = (periods_years[iP] - periods_years[iJ]) < tech_lifetimes
            capital_new[iP] += np.sum(alive * not_placeholder * annuity_fact
                                      * tech_investments[:, iJ] * inv_cost[:, iJ])
    # Investments made before this run's first period (a leg that continues an earlier run: leg_carry.load_inherited_vintages) keep their annuity
    # for as long as they live, as Opt charges them ('capex_inherited'); otherwise a leg's capital falls round after round.
    inherited = getattr(technologies, 'inherited_vintages', None) or {"tech": [], "infra": []}
    # Rows at or after this run's first period are skipped: that period's own investments are already in tech_investments (no double count).
    for idx, year, cost in inherited["tech"]:
        if year < periods_years[0] and not_placeholder[idx]:
            alive_old = (periods_years - year) < tech_lifetimes[idx]
            capital_new += alive_old * (periods_years >= year) * annuity_fact[idx] * cost
    for idx, year, cost in inherited["infra"]:
        if year >= periods_years[0]:
            continue
        alive_old = (periods_years - year) < float(technologies.infra.costs.lifetimes[idx])
        capital_new += alive_old * (periods_years >= year) * annuity_fact_infra[idx] * cost

    # Infrastructure (pipes, cables) is included, as in Opt's capex: its build
    # history is saved as infrastructure_investments, so it has the same
    # vintage logic as the technologies above.
    infra_investments = technologies.infra.investments
    infra_lifetimes = np.asarray(technologies.infra.costs.lifetimes, dtype=float)
    for iP in range(nP):
        for iJ in range(iP + 1):
            alive_infra = (periods_years[iP] - periods_years[iJ]) < infra_lifetimes
            capital_new[iP] += np.sum(alive_infra * annuity_fact_infra
                                      * infra_investments[:, iJ] * inv_cost_infra[:, iJ])
    results.costs.capital_new_investment = capital_new

    # Lump-sum cost of what is BUILT in each period (build quantity x overnight
    # cost, no annuity), per technology and infrastructure item, M EUR. This is
    # the annual-spending view that CBS gross fixed capital formation reports;
    # capital_new_investment above is an annuity charge and is not. Same
    # placeholder exclusions and same scope (infrastructure included) as above.
    # In the base year the models book the whole existing fleet as an
    # investment, so the first period is not real new build.
    results.costs.new_build_tech = tech_investments * inv_cost * not_placeholder[:, None]
    results.costs.new_build_infra = infra_investments * inv_cost_infra

    # Fixed costs
    cost_coord = np.array(cost_categories) == 'fixed operational'
    system_costs[cost_coord, :] = np.sum(tech_stock * fom_cost, axis=0)
    system_costs[cost_coord, :] += np.sum(tech_stock_infra * fom_cost_infra, axis=0)

    # Variable costs
    cost_coord = np.array(cost_categories) == 'variable'
    coord_primary = np.array([tech.category == 'Primary' for tech in tech_entities]).astype(int)
    coord_emissions = np.array([tech.category == 'Emission' for tech in tech_entities]).astype(int)
    coord_external = np.array([tech.category == 'External' for tech in tech_entities]).astype(int)
    # Exports must also stay out of this bucket, same reasoning as Primary/
    # Emission/External below: an Exports-category technology's economics
    # belong entirely in the "exporting revenues" line above, computed from
    # results.exports (a physical export-flow quantity), never from this
    # technology's own vom_cost. IESA-Sim's own native Exports technologies
    # always carry vom_cost == 0 (their revenue is tracked purely via
    # exporting revenues, never through vom_cost - confirmed directly), so
    # this was never visibly wrong for native data - leaving Exports out of
    # this mask was a no-op there. IESA-Opt's own convention puts real
    # revenue directly into vom_cost, though (e.g. -49.80 EUR/unit for
    # "Exported Hydrogen" - confirmed), so on a merged database this
    # omission put the same revenue back into "variable" that
    # _reclassify_opt_export_technologies had just correctly pulled out of
    # "fuels" - just relocated to a different wrong bucket, not fixed
    # (confirmed: -552,124 in "variable" for Hyd03_02 alone in 2050 on a
    # fresh merge, large enough to flip that period's total system cost
    # negative).
    coord_exports = np.array([tech.category == 'Exports' for tech in tech_entities]).astype(int)
    nTb = len(tech_entities)
    coord_vom = (np.ones((nTb, 1)) - coord_primary.reshape(nTb, 1) - coord_emissions.reshape(nTb, 1)
                 - coord_external.reshape(nTb, 1) - coord_exports.reshape(nTb, 1))
    mask_vom = (coord_vom * np.ones((1, nP))) > 0
    system_costs[cost_coord, :] = np.sum(tech_use * vom_cost * mask_vom, axis=0)

    # Fuel costs
    cost_coord = np.array(cost_categories) == 'fuels'
    coord_fuel = coord_primary
    mask_fuel = (coord_fuel.reshape(nTb, 1) * np.ones((1, nP))) > 0
    system_costs[cost_coord, :] = np.sum(tech_use * vom_cost * mask_fuel, axis=0)

    # Emission costs
    cost_coord = np.array(cost_categories) == 'emissions'
    mask_emissions = (coord_emissions.reshape(nTb, 1) * np.ones((1, nP))) > 0
    system_costs[cost_coord, :] = np.sum(tech_use * vom_cost * mask_emissions, axis=0)

    # Export revenues
    cost_coord = np.array(cost_categories) == 'exporting revenues'
    energy_label_filtered = np.array([a.label for a in activity_entities if a.is_energy])
    coord_synfuels = (energy_label_filtered == 'Synfuels')  # CHECK: computed but not used later
    coord_oil = np.array([tech.activity is not None and tech.activity.name == 'Crude Oil' for tech in tech_entities])
    if exports_value > 0:
        energy_exports_mult = energy_exports
        system_costs[cost_coord, :] = - np.sum(energy_exports_mult, axis=0) * exports_value * vom_cost[coord_oil, :]
    else:
        system_costs[cost_coord, :] = - np.sum(energy_exports * energy_prices, axis=0)

    # VOLL (value of lost load) penalty, reported next to (not instead of)
    # system_costs. It is already inside 'variable' above (Undispatched
    # technologies are ordinary conversion technologies here). IESA-Opt is
    # hard-constrained and can never leave demand unserved, so it has no
    # such cost; a Sim run that dispatches VOLL is paying a scarcity price
    # for unmet demand, which is a penalty and not a like-for-like system
    # cost. Saved as its own series so the Sim/Opt comparison can show total
    # cost with and without it. Not added to any category (double count).
    coord_voll = np.array([t.subsector == 'Undispatched' for t in tech_entities]).reshape(nTb, 1)
    results.costs.voll = np.sum(tech_use * vom_cost * coord_voll, axis=0)
    # The same unmet-demand energy priced at the 'voll' PARAMETER (the price ceiling hourly dispatch
    # uses, 2777.78 per GJ = 10,000 EUR/MWh in the native data) instead of the VOLL technology's own
    # vom (869.03 per GJ = 3,128 EUR/MWh), which is what system_costs charges. Reported only as a second
    # series; it never enters system_costs.
    results.costs.voll_at_ceiling = np.sum(tech_use * coord_voll, axis=0) * float(parameters.voll)

    # Save Variables
    results.costs.system = system_costs

    return results
