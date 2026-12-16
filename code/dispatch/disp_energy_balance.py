# Function to determine the use of technologies
import numpy as np

# Calibration years: only here is technology_stocks.use_max applied as a ceiling on use (it holds the real
# 2022/2025 totals). Later periods rely on stock x cap2act plus next-period scarcity pricing.
CAPPED_PERIODS = (2022, 2025)

def disp_energy_balance(dimensions, activities, technologies, profiles, tech_use_hourly, report_gap, iP):

    # Export Parameters
    nIb = dimensions['nIb'] # # of iterations in the loop
    nA = dimensions['nA']
    nTb = dimensions['nTb']
    activities_names = activities.names
    activity_resolution = activities.resolution
    activities_net_volumes = activities.volumes[:, iP]
    activity_per_tech = technologies.balancers.activities
    activity_balances = technologies.balancers.activity_balances
    tech_stock = technologies.balancers.stocks.evolution[:, iP]
    tech_categories = technologies.balancers.categories
    cap2act = technologies.balancers.cap2acts
    hourly_profile_tech = technologies.balancers.profiles
    shedding_capacity = technologies.balancers.shedding.capacity
    profile_type = profiles.types
    hourly_profiles = profiles.shapes
    # Each hourly profile type's shape, resolved once instead of re-scanning
    # profile_type for every technology that uses it.
    profile_shape_by_type = {name: hourly_profiles[:, i] for i, name in enumerate(profile_type)}
    # Emission-type activities are now stored positive-for-emitters (IESA-Opt
    # convention) rather than negative, which flips activity_gap's sign below
    # for those columns only - see the un-negate right after it's computed.
    coord_emission_act = np.array([a.is_emission for a in activities.entities])

    # Iterate in a loop
    # technology_stocks.use_max caps use only in the calibration years (CAPPED_PERIODS: the real
    # 2022/2025 totals). From 2030 on Sim's own treatment of stocks applies: assume the stock
    # exists (use <= stock x cap2act) and penalise any shortfall in the next period through the
    # scarcity price. The use_max / use_min values are always read to recognise pinned interconnectors.
    stocks_obj = technologies.balancers.stocks
    tech_use_cap = getattr(stocks_obj, 'use_max', None)
    tech_use_cap = None if tech_use_cap is None else tech_use_cap[:, iP]
    calibration_year = activities.periods[iP] in CAPPED_PERIODS
    # Pinned interconnectors (use_min == use_max) are left exactly as the power
    # dispatch set them. The export link's activity ('Electricity EU') is not
    # 'hourly', so this loop would otherwise cut it back to use_max and discard
    # the extra export from wind/solar surplus hours.
    pinned_link = np.zeros(nTb, dtype=bool)
    use_min = getattr(stocks_obj, 'use_min', None)
    if use_min is not None and tech_use_cap is not None:
        pinned_link = (np.array(tech_categories) == 'XC Trade') & (use_min[:, iP] == tech_use_cap)
    tech_use = np.sum(tech_use_hourly, axis=0)
    tech_use_delta = np.zeros((nTb, nIb))  # Preallocate (in units of activity)

    # technology_stocks.use_min is the real 2022/2025 floor on a technology's use (e.g. the agriculture CHP's heat). Like use_max it
    # is applied only in the calibration years. A technology cannot be forced above what its stock (x cap2act) and use_max allow,
    # pinned interconnectors are left as the power dispatch set them, and only technologies balanced in this loop are floored (not the
    # daily gas/hydrogen networks nor the hourly electricity generators, which their own dispatch handles). A blank minimum is no floor.
    use_floor = np.zeros(nTb)
    if use_min is not None and calibration_year:
        _um = np.where(np.isfinite(use_min[:, iP]), use_min[:, iP], 0.0)
        _ceiling = tech_stock * cap2act
        if tech_use_cap is not None:
            _ceiling = np.where(np.isfinite(tech_use_cap), np.minimum(_ceiling, tech_use_cap), _ceiling)
        _res = {n: r for n, r in zip(activities_names, activity_resolution)}
        _own = np.array(activity_per_tech)
        _balanced_here = np.array([(_res.get(a) != 'daily') and not (_res.get(a) == 'hourly' and activities.entities[activities_names.index(a)].is_electricity)
                                   if a in _res else False for a in _own])
        use_floor = np.where(_balanced_here & ~pinned_link, np.minimum(np.maximum(_um, 0.0), np.maximum(_ceiling, 0.0)), 0.0)
        tech_use = np.maximum(tech_use, use_floor)
    for iI in range(nIb):
        for iA in range(nA):

            # Do the loop for all activities except daily ones and hourly electricity.
            # Other 'hourly' activities (district heat 'Heat LT Network') have no
            # hourly dispatch of their own, so they are balanced here like yearly ones;
            # otherwise their producers never run while consumers still draw from them.
            hourly_dispatched = activity_resolution[iA] == 'hourly' and activities.entities[iA].is_electricity
            if activity_resolution[iA] != 'daily' and not hourly_dispatched:

                # Identify the remaining gap
                act_balance = tech_use[:, None] * activity_balances
                activity_gap = activities_net_volumes[iA] - np.sum(act_balance[:, iA])
                if coord_emission_act[iA]:
                    activity_gap = -activity_gap

                # Calculate the remaining use space of technologies
                tech_use_max = tech_stock * cap2act
                if tech_use_cap is not None and calibration_year:
                    tech_use_max = np.where(np.isfinite(tech_use_cap), np.minimum(tech_use_max, tech_use_cap), tech_use_max)
                _supply_cap = getattr(technologies.balancers, 'supply_cap', None)
                if _supply_cap is not None:
                    tech_use_max = np.minimum(tech_use_max, _supply_cap)
                rem_use = np.maximum(tech_use_max - tech_use, 0)

                # Identify the involved technologies
                coord_tech_act = np.array(activity_per_tech) == activities_names[iA]
                coord_tech_prim = np.array(tech_categories) == 'Primary'
                coord_tech_shed = shedding_capacity > 0

                coord_i3 = coord_tech_act & ~coord_tech_prim & ~coord_tech_shed
                coord_i4 = coord_tech_act & ~coord_tech_shed
                
                if iI > 2:  
                    coord = coord_i4
                else:
                    coord = coord_i3
                coord = coord & ~pinned_link

                # Calculate the use factor of each technology in the selection
                if activity_gap > 0:
                    use_factor = rem_use[coord] / np.sum(rem_use[coord] + 1e-9)
                else:
                    use_factor = tech_use[coord] / np.sum(tech_use[coord] + 1e-9)

                # Adjust tech_use of the iteration
                tech_use_delta[coord, iI] = activity_gap * use_factor
                tech_use = tech_use.copy()
                tech_use_delta = tech_use_delta.copy()
                tech_use_max = tech_use_max.copy()
                tech_use[coord] = np.maximum(np.minimum(tech_use_max[coord], tech_use[coord] + tech_use_delta[coord, iI]), 0)
                tech_use[coord] = np.maximum(tech_use[coord], use_floor[coord])
                tech_use = tech_use.copy()

                # Update the hourly profile use
                if iI == nIb - 1:
                    tech_sel = np.where(coord_tech_act & ~pinned_link)[0]
                    nT = len(tech_sel)
                    for iT in range(nT):
                        tech_use_hourly[:, tech_sel[iT]] = tech_use[tech_sel[iT]] * profile_shape_by_type[hourly_profile_tech[tech_sel[iT]]]
        
    tech_use = (np.sum(tech_use_hourly, axis=0))

    # Report the remaining energy gaps
    if report_gap:
        
        # Calculate the gaps
        act_balance = (tech_use[:, np.newaxis] * np.ones((1, nA))) * activity_balances  # ntb x na
        activity_gap = activities_net_volumes - np.sum(act_balance, axis=0)

        # Print the activity gaps
        print(f"{'Activity':>60},{'Gap':>6}")
        for iA in range(nA):
            print(f"{activities_names[iA]:>60},{activity_gap[iA]:6.2f}")
            if activity_resolution[iA] in ('daily', 'hourly'):
                pos_balance = act_balance[:, iA] > 0
                print(f"*Total co-generated in processes: {np.sum(act_balance[pos_balance, iA]):6.2f}")

    return tech_use, tech_use_hourly