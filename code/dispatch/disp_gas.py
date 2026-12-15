# File to solve the dispatch of daily activities
import numpy as np

def disp_gas(dimensions, parameters, activities, technologies, profiles, policies,
             tech_use_hourly, prices_hourly, iP, final_pass=True):

    # Extract Parameters
    nH  = dimensions['nH']
    nHd = dimensions['nHd']
    nDy = dimensions['nDy']
    nTb = dimensions['nTb']
    gas_premium = parameters.scarcity.gas_premium
    periods = activities.periods
    activities_names = activities.names
    gaseous_activities = [a for a in activities.entities if a.is_gaseous]
    dispatchType_tech = technologies.balancers.dispatch
    # Emission-type activities are now stored positive-for-emitters (IESA-Opt
    # convention). 'CO2 CCUS Network' is emission-type AND daily-resolution
    # (is_gaseous), so it is itself one of the activities this whole function
    # dispatches/prices, not just a bystander column - restore the old
    # (negative-for-emitters) convention on this local copy once, up front,
    # so every use of activity_balances below (both when an emission activity
    # is the one being priced, and when its column is swept in as "some other
    # activity" via coord_noact) matches the old behavior.
    activity_balances = technologies.balancers.activity_balances.copy()
    coord_emission_act = np.array([a.is_emission for a in activities.entities])
    activity_balances[:, coord_emission_act] = -activity_balances[:, coord_emission_act]
    tech_stock = technologies.balancers.stocks.evolution[:, iP]
    cap2act = technologies.balancers.cap2acts
    _supply_cap = getattr(technologies.balancers, 'supply_cap', None)
    def _cap_use(coord, use):
        return use if _supply_cap is None else np.minimum(use, _supply_cap[coord])
    vom_cost = technologies.balancers.costs.voms[:, iP]
    hourly_profile_tech = technologies.balancers.profiles
    shedding_capacity = technologies.balancers.shedding.capacity
    buffer_up = technologies.balancers.buffers.up
    buffer_down = technologies.balancers.buffers.down
    buffer_capacity = technologies.balancers.buffers.capacity
    profileType = profiles.types
    hourly_profiles = profiles.shapes
    # Each hourly profile type's shape, resolved once instead of re-scanning
    # profileType for every technology that uses it.
    profile_shape_by_type = {name: hourly_profiles[:, i] for i, name in enumerate(profileType)}
    feedin_subject = technologies.balancers.policies.feedin_subject
    feedin_activities = policies.feedins.activities
    feedin_values = policies.feedins.values
    taxes_activities = policies.taxes.activities
    taxes_values = policies.taxes.values
    taxes_idx_by_name = {name: i for i, name in enumerate(taxes_activities)}
    feedin_idx_by_name = {name: i for i, name in enumerate(feedin_activities)}
    # A gas tax is a tax on gas delivered to its users, and it sits inside the gas price (that is how it reaches buyers). Gas that a
    # compressor moves from one gas network to another is not delivered to a user, so it must not carry the tax it was charged on the
    # first network into the second network's cost: the second network adds its own tax once. Without this the HD and LD prices
    # feed each other through the compressors and each pass added the tax again (10 EUR/GJ in 2035 became about 13 on HD).
    gas_network_tax = np.zeros(len(activities_names))
    for a in gaseous_activities:
        if a.name in taxes_idx_by_name:
            gas_network_tax[a.idx] = taxes_values[taxes_idx_by_name[a.name], iP]

    # Opposite one-to-one gas moves between two gas networks (HD to LD and LD to HD compressors): (technology i, technology j).
    # Dispatch sets each one's use as a share of its own network's residual demand, and each residual includes the other one's use, so
    # without a netting step both run all year and the amount going round in circles grows with the number of iterations. Only the net
    # flow means anything, so the smaller of the two is taken off both in every hour (each network's balance does not change).
    dispatch_flags = np.array(dispatchType_tech) == 'Daily dispatch'
    opposite_moves = []
    for act_a in gaseous_activities:
        for tech_i in act_a.technologies:
            i = tech_i.idx
            if not dispatch_flags[i] or activity_balances[i, act_a.idx] <= 0:
                continue
            for act_b in gaseous_activities:
                if act_b.idx == act_a.idx or activity_balances[i, act_b.idx] >= 0:
                    continue
                for tech_j in act_b.technologies:
                    j = tech_j.idx
                    if j <= i or not dispatch_flags[j] or activity_balances[j, act_b.idx] <= 0 or activity_balances[j, act_a.idx] >= 0:
                        continue
                    if np.allclose([activity_balances[i, act_a.idx], -activity_balances[i, act_b.idx],
                                    activity_balances[j, act_b.idx], -activity_balances[j, act_a.idx]], 1.0):
                        opposite_moves.append((i, j))

    # First we solve the yearly balance of operations
    # Dispatch technologies must meet the demand for all operation technologies
    coord_sheddingAll = shedding_capacity > 0
    for activity in gaseous_activities:

        # Identify the activity coord (the single column matching this activity)
        coord_act = np.zeros(len(activities_names), dtype=bool)
        coord_act[activity.idx] = True

        # Identify the main activity technologies (activity.technologies, its children)
        coord_main = np.zeros(nTb, dtype=bool)
        coord_main[[t.idx for t in activity.technologies]] = True
        coord_tech = coord_main & (np.array(dispatchType_tech) != 'Gas buffer')
        coord_demand = ~coord_main

        # Identify the dispatch type 'Daily dispatch'
        coord_dispatch = coord_tech & (np.array(dispatchType_tech) == 'Daily dispatch')
        coord_operate = coord_tech & (~coord_dispatch) & (~coord_sheddingAll)
        coord_shedding = coord_tech & (coord_sheddingAll)

        # First non-dispatchable technologies operate at their times
        nTo = np.sum(coord_operate)
        techUse_iTo = _cap_use(coord_operate, tech_stock[coord_operate] * cap2act[coord_operate])
        profiles_use = [p for p, flag in zip(hourly_profile_tech, coord_operate) if flag]
        techUse_hourly_iTo = np.zeros((nH, int(nTo)))
        for iTo in range(int(nTo)):
            techUse_hourly_iTo[:, iTo] = techUse_iTo[iTo] * profile_shape_by_type[profiles_use[iTo]]
        tech_use_hourly[:, coord_operate] = techUse_hourly_iTo
        # Gas extraction cannot take more national gas than its source may supply
        # (use_max, else capacity): run at full capacity it drew gas nobody paid for.
        extraction = coord_operate & (np.array(technologies.balancers.ids) == 'Gas01_01')
        if extraction.any() and 'National Natural Gas' in activities_names:
            source = activity_balances[:, activities_names.index('National Natural Gas')]
            limit = tech_stock * cap2act
            use_max = getattr(technologies.balancers.stocks, 'use_max', None)
            if use_max is not None:
                limit = np.fmin(limit, use_max[:, iP])
            supply = np.sum((limit * source)[source > 0])
            needed = -np.sum(np.sum(tech_use_hourly[:, extraction], axis=0) * source[extraction])
            if needed > supply:
                tech_use_hourly[:, extraction] *= supply / needed
        tech_use = np.sum(tech_use_hourly, axis=0)

        # Identify the yearly resulting demand for the activity
        act_demand = - np.sum( tech_use[coord_demand].reshape(-1, 1) *
                                activity_balances[coord_demand, :][:, coord_act] )

        # Identify the share of the demand already met by operating technologies
        generation_operation = np.sum( tech_use[coord_operate].reshape(-1, 1) *
                                       activity_balances[coord_operate, :][:, coord_act] )
        generation_shedding = np.sum( tech_use[coord_shedding].reshape(-1, 1) *
                                      activity_balances[coord_shedding, :][:, coord_act] )
        residual_demand = act_demand - generation_operation - generation_shedding
        weighted_stock = _cap_use(coord_dispatch, tech_stock[coord_dispatch] * cap2act[coord_dispatch])[:, np.newaxis] # Calculate the elementwise product of the two 1D arrays and reshape to (n,1)
        selected_activity = activity_balances[np.ix_(coord_dispatch, coord_act)] # Select the submatrix of activity_balances using np.ix_
        dispatch_potential = np.sum(weighted_stock * selected_activity) # Multiply elementwise and sum all elements

        # Display warning message if there's not enough installed capacity
        if residual_demand > dispatch_potential:
            print(f"!!! Warning: there is not enough installed dispatchable capacity to meet the residual demand of {activity.name} in the year {periods[iP]}")
            print(f".... Residual demand is {residual_demand:6.2f} PJ and max supply is {dispatch_potential:6.2f} PJ")

        # If there is residual demand < 0 then we are generating an excess
        if residual_demand < 0:
            print(f"!!! Warning: there is an excess production of {activity.name} in the year {periods[iP]}")
            print(f".... Residual demand is {residual_demand:6.2f} PJ")
            utilization_rate = 0
        else:

            # Utilization share of the dispatchable technologies
            if dispatch_potential > 0:
                utilization_rate = min(1, residual_demand / dispatch_potential)
            else:
                utilization_rate = 0

        # Use of dispatch technologies
        nTd = np.sum(coord_dispatch)
        techUse_iTd = utilization_rate * _cap_use(coord_dispatch, tech_stock[coord_dispatch] * cap2act[coord_dispatch])
        # The LNG station likewise cannot regasify more LNG than may be imported and
        # is not used elsewhere; the other dispatchable sources cover the rest.
        station = np.array(technologies.balancers.ids)[coord_dispatch] == 'Gas01_04'
        if station.any() and 'Natural Gas LNG' in activities_names:
            source = activity_balances[:, activities_names.index('Natural Gas LNG')]
            limit = tech_stock * cap2act
            use_max = getattr(technologies.balancers.stocks, 'use_max', None)
            if use_max is not None:
                limit = np.fmin(limit, use_max[:, iP])
            others = (source < 0) & (np.array(technologies.balancers.ids) != 'Gas01_04')
            left = np.sum((limit * source)[source > 0]) + np.sum((tech_use * source)[others])
            iSt = np.where(station)[0][0]
            maximum = max(left, 0.0) / -source[coord_dispatch][iSt]
            over = techUse_iTd[iSt] - maximum
            if over > 0:
                spare = tech_stock[coord_dispatch] * cap2act[coord_dispatch] - techUse_iTd
                spare[iSt] = 0.0
                techUse_iTd[iSt] = maximum
                if spare.sum() > 0:
                    techUse_iTd = techUse_iTd + spare * min(1.0, over / spare.sum())
        profiles_use = [p for p, flag in zip(hourly_profile_tech, coord_dispatch) if flag]
        techUse_hourly_iTd = np.zeros((nH, int(nTd)))
        for iTd in range(int(nTd)):
            techUse_hourly_iTd[:, iTd] = techUse_iTd[iTd] * profile_shape_by_type[profiles_use[iTd]]
        tech_use_hourly[:, coord_dispatch] = techUse_hourly_iTd
        tech_use = np.sum(tech_use_hourly, axis=0)

    # The opposite compressors are netted once, here, and only in the last dispatch iteration. The use values carry over from one
    # iteration to the next and each iteration sizes its supply against them, so netting an earlier one moves the settled state and
    # leaves the networks short. Each network's balance is untouched by the netting itself.
    # The gas prices are set after that, so each price weighs the flows that really happen (pricing inside the dispatch pass made a
    # network's price use the other network's compressor as it stood before that network was dispatched).
    if final_pass:
        for i, j in opposite_moves:
            circulating = np.minimum(tech_use_hourly[:, i], tech_use_hourly[:, j])
            tech_use_hourly[:, i] -= circulating
            tech_use_hourly[:, j] -= circulating
    for activity in gaseous_activities:
        coord_act = np.zeros(len(activities_names), dtype=bool)
        coord_act[activity.idx] = True
        coord_main = np.zeros(nTb, dtype=bool)
        coord_main[[t.idx for t in activity.technologies]] = True
        coord_tech = coord_main & (np.array(dispatchType_tech) != 'Gas buffer')
        tech_use = np.sum(tech_use_hourly, axis=0)

        # Identify the price value
        coord_noact = ~coord_act

        # Select the technologies that will define the prices
        coord_prices = coord_tech  # use coord_tech for all techs or coord_dispatch for the dispatch ones only
        if np.sum(tech_use[coord_prices]) > 0:

            # We identify if there is a tax for this activity
            taxes_effect = 0
            if activity.name in taxes_idx_by_name:
                taxes_effect = taxes_values[taxes_idx_by_name[activity.name], iP]

            # We identify if there is a feed-in for this activity
            feedin_effect_tech = 0
            if activity.name in feedin_idx_by_name:
                feedin_effect_tech = feedin_values[feedin_idx_by_name[activity.name], iP] * (
                    activity_balances[coord_prices, activity.idx] *
                    feedin_subject[coord_prices]
                )
            feedin_effect_tech = np.maximum(feedin_effect_tech, 0)

            # Obtain the price accordingly with the average of production costs
            term1 = np.sum( tech_use[coord_prices] *
                           (vom_cost[coord_prices] - feedin_effect_tech) ) # weighted yearly average numerator (vom cost adjusted for feedin)
            A = tech_use_hourly[:, coord_prices]
            B = prices_hourly[:, coord_noact] - gas_network_tax[coord_noact]   # other gas networks' prices are taken net of their own tax
            C = activity_balances[coord_prices, :][:, coord_noact]
            term2 = np.sum( A * np.dot(B, C.T) ) # weighted yearly average fuel cost component
            act_price = (term1 - term2) / np.sum(tech_use[coord_prices])

            # We adjust for taxes
            act_price = act_price + taxes_effect

            # We cap to positive values
            act_price = max(act_price, 0)

            # Report the hourly price (which will be changed below)
            prices_hourly[:, coord_act] = act_price

    # Now we solve the gas dispatch at a daily level where we identify the
    # largest storage peak needed, and the largest storage volume needed
    for activity in gaseous_activities: # CHECK: for the first gaseous activity (for Iid = 1), the tech_use of the buffer technologies 466 and 467 is modified and is incorrect. this is because hourly_balance is off from before.

        # Identify the coordinate
        coord_act = np.zeros(len(activities_names), dtype=bool)
        coord_act[activity.idx] = True
        coord_main = np.zeros(nTb, dtype=bool)
        coord_main[[t.idx for t in activity.technologies]] = True
        coord_buffer = coord_main & (np.array(dispatchType_tech) == 'Gas buffer')

        # Obtain the hourly/daily balance of the activity
        hourly_balance = np.sum(tech_use_hourly * (np.ones((nH, 1)) @ activity_balances[:, coord_act].T), axis=1)

        if np.any(hourly_balance != 0):
            # Daily balance: sum each day's nHd consecutive hours at once instead
            # of a per-day Python loop (hourly_balance is exactly nDy*nHd long).
            daily_balance = hourly_balance.reshape(nDy, nHd).sum(axis=1, keepdims=True)

            # Cummulative volumes per day
            daily_cummulative = np.cumsum(daily_balance, axis=0)

            # Buffer requirements
            buffer_upward_peak = np.max(daily_balance)
            buffer_downward_peak = np.min(daily_balance)
            # A gaseous activity whose daily balance never dips below zero
            # (no drawdown at all this period) has no downward peak to size
            # a buffer against - buffer_days would be x/0. Nothing below
            # needs a real buffer_days value for that case (buffers_shares
            # ends up 0 for every buffer, which correctly drives both
            # buffers_installations_* to 0 further down), so 0 is a safe,
            # inert stand-in rather than propagating inf/NaN through the
            # whole buffer-sizing chain.
            buffer_days = np.max(daily_cummulative) / buffer_downward_peak if buffer_downward_peak != 0 else 0.0

            # Buffer shares
            buffers_up = buffer_up[coord_buffer]
            buffers_down = buffer_down[coord_buffer]
            buffers_capacities = buffer_capacity[coord_buffer]
            # Clamped to >=0 (not just the raw 1-|ratio-1|, which goes
            # negative whenever a buffer's capacity/buffer_days ratio is
            # far from 1): a buffer tech with a poor-fit capacity should
            # get zero share of the peak, not a negative one. Without the
            # clamp, two buffer techs' shares can nearly cancel (one
            # strongly positive, one strongly negative), collapsing
            # shares_sum toward - but not exactly to - zero; the
            # shares_sum != 0 guard only catches the exact-zero case, so a
            # near-zero denominator still slipped through and blew
            # buffers_shares (and everything downstream: buffers_stock,
            # tech_stock, tech_use_hourly) up to an enormous magnitude.
            # With every term restricted to [0, 1], shares_sum is a sum of
            # non-negatives - it can only be near zero when every share is
            # itself near zero, in which case the ratio stays bounded
            # (worst case one term dominates and normalizes to ~1) instead
            # of blowing up from cancellation.
            buffers_shares = np.clip(1 - np.abs(buffers_capacities / buffer_days - 1), 0, None) if buffer_days != 0 else np.zeros_like(buffers_capacities)
            shares_sum = np.sum(buffers_shares)
            buffers_shares = buffers_shares / shares_sum if shares_sum != 0 else buffers_shares

            # Buffer installations
            up_weight = np.sum(buffers_up * buffers_shares)
            down_weight = np.sum(buffers_down * buffers_shares)
            # No buffer technology actually carries any share of the peak
            # (e.g. buffer_days == 0 above, or every buffers_up/down is
            # itself 0) - there's nothing to install, so 0 is the correct
            # answer, not an infinite/NaN one from dividing by an empty sum.
            buffers_installations_up = buffer_upward_peak / up_weight if up_weight != 0 else 0.0
            buffers_installations_down = buffer_downward_peak / down_weight if down_weight != 0 else 0.0
            if buffers_installations_up > buffers_installations_down:
                buffers_stock = buffer_upward_peak * buffers_shares
            else:
                buffers_stock = buffer_downward_peak * buffers_shares

            # Save the buffers data
            tech_stock[coord_buffer] = buffers_stock
            tech_use_hourly[:, coord_buffer] = - np.outer(hourly_balance, buffers_stock)

            # Modify the hourly price shapes
            avg_price = np.mean(prices_hourly[:, coord_act])
            max_val = np.max(-hourly_balance)
            min_val = np.min(-hourly_balance)
            # A perfectly flat -hourly_balance profile (max_val == min_val)
            # makes the intended 0..1 position-in-range ratio undefined
            # (0/0) - every hour is equally "the" value, so the midpoint
            # (0.5) is the natural convention: adjustment_vector comes out
            # uniformly 1 (no adjustment), which matches there being no
            # actual variation across hours to adjust for.
            spread = max_val - min_val
            ratio = (-hourly_balance - min_val) / spread if spread != 0 else np.full_like(hourly_balance, 0.5)
            adjustment_vector = 1 - gas_premium + 2 * gas_premium * ratio

            prices_hourly[:, coord_act] = prices_hourly[:, coord_act] * adjustment_vector.reshape(-1, 1)

            # Ensure average values in the intended levels - if the
            # adjustment above zeroed out the mean price entirely, rescaling
            # back to avg_price is undefined (x/0); leave prices as adjusted
            # rather than dividing by zero.
            adjusted_mean = np.mean(prices_hourly[:, coord_act])
            if adjusted_mean != 0:
                prices_hourly[:, coord_act] = prices_hourly[:, coord_act] * avg_price / adjusted_mean

    return tech_use_hourly, prices_hourly, tech_stock
