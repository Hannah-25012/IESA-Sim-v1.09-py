# File to determine the required installed capacities for energy
import numpy as np

def invest_energy_sufficiency(dimensions, activities, technologies, techstock_exist, report_gap, iP):

    # Extract Parameters
    nA = dimensions['nA']
    activities_netvolumes = activities.volumes[:, iP]
    tech_entities = technologies.balancers.entities
    activity_balances = technologies.balancers.activity_balances

    # Calculate the activity balance of existing stock without electricity generation
    techstock_test = techstock_exist.copy()
    for tech in tech_entities:
        if tech.activity is not None and tech.activity.is_electricity:
            techstock_test[tech.idx] = 0

    cap2act = technologies.balancers.cap2acts.reshape(-1, 1)

    # debugging: ensure each outcome is rounded to exactly the same number of decimals (same is implemented in matlab)
    precision = 14 # define rounding precision
    intermediate_result = techstock_test * cap2act
    intermediate_result = np.round(intermediate_result, decimals=precision)
    actbalance_max = intermediate_result @ np.ones((1, nA))
    actbalance_max = np.round(actbalance_max, decimals=precision)
    actbalance_max *= activity_balances
    actbalance_max = np.round(actbalance_max, decimals=precision)

    # Calculate the gaps
    activity_gap = activities_netvolumes - np.sum(actbalance_max, axis=0)
    activity_gap = np.round(activity_gap, decimals=precision)
    activity_gap[activity_gap < 0] = 0

    # OPTION B: don't let the gap that drives force-investment (below, in
    # invest_energy_technologies.py) chase more NEW capacity than an
    # infra-linked activity's own delivery network could ever carry. Without
    # this, e.g. Hydrogen HD's exogenous demand target alone decides how
    # much electrolyzer capacity gets force-built, with no awareness that
    # the pipe delivering it (infrastructure_stocks.max) has its own,
    # separate ceiling - see disp_infrastructure.py, which only bounds what
    # gets REPORTED as built infra, not what invests upstream of it.
    #
    # infra_obj.cap2act converts GW of pipe -> PJ/DAY (matches
    # disp_infrastructure.py's own peak-daily-flow usage); activities_
    # netvolumes/activity_gap here are annual PJ, so *365 assumes the daily
    # peak could sustain all year - the most permissive (least risky)
    # annualisation of a daily figure, not an average-load assumption.
    for activity in activities.entities:
        if not activity.infrastructure:
            continue
        infra_obj = activity.infrastructure[0]
        if infra_obj.cap2act == 0:
            continue
        # cap2act is capacity per time step of the activity: per day for the daily gas/hydrogen/CCUS networks, per HOUR for the
        # hourly electricity and heat networks (electricity 0.0036 = 1 GW for one hour). The ceiling limits the PEAK step, and the
        # hourly values add up to the year, so a pipe of X per hour carries X * (annual flow / peak flow) per year, not X * 8760: the
        # heat load shape peaks 7.7x its average, i.e. about 1139 full-load hours (2022: 2.4 Mm -> 19.9 PJ against 18.2 PJ really
        # carried). Hourly networks take that ratio from the previous period's realised network profile, the same profile
        # disp_infrastructure sizes the pipe from; daily ones keep the permissive x365.
        steps_per_year = 365
        if activities.resolution[activity.idx] == 'hourly' and iP > 0:
            used = technologies.balancers.use.hourly[:, :, iP - 1]
            profile = -(used @ np.minimum(activity_balances[:, activity.idx], 0.0))
            if profile.size and profile.max() > 0 and profile.sum() > 0:
                steps_per_year = profile.sum() / profile.max()
        infra_capacity_annual = infra_obj.stock_max[iP] * infra_obj.cap2act * steps_per_year
        # BUGFIX: this was originally the NET balance (actbalance_max summed
        # across producers AND consumers) - for an activity with heavy
        # downstream consumption (e.g. Hydrogen HD), consumers' negative
        # contributions make that net strongly negative, which made
        # (infra_capacity_annual - already_supplied) come out LARGE instead
        # of tight, so the cap never actually bound anything. The infra
        # ceiling constrains GROSS THROUGHPUT (production flowing out to
        # consumers), not net surplus/deficit - isolate the producer side
        # only (positive activity_balance, mirroring disp_infrastructure.py's
        # own sign-based isolation of one side of the flow).
        producer_mask = activity_balances[:, activity.idx] > 0
        already_supplied = actbalance_max[producer_mask, activity.idx].sum()
        allowed_gap = max(0.0, infra_capacity_annual - already_supplied)
        if activity_gap[activity.idx] > allowed_gap:
            activity_gap[activity.idx] = allowed_gap

    # Extract only the energy gaps
    energy_gap = np.zeros((nA, 1))

    if report_gap:
        print(f"{'Activity':>60s}, {'Gap':>6s}")

    for activity in activities.entities:
        if activity.is_energy:
            energy_gap[activity.idx] = activity_gap[activity.idx]

            if report_gap:
                print(f"{activity.name:>60s}, {energy_gap[activity.idx][0]:6.2f}")

    return energy_gap
