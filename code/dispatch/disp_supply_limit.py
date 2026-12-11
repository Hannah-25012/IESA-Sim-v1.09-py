# Option D + per-fuel scarcity price (experiment). Dispatch only: investment is not touched.
import numpy as np

TOL_ABS = 0.5           # PJ: ignore shortfalls smaller than this
TOL_REL = 0.002         # or smaller than this share of consumption
SKIP_PERIODS = (2022, 2025)   # calibration years keep their CBS pins
DAMPING = 0.5           # move this share of the way to the marginal value each iteration
CEIL_MULT, CEIL_MIN = 10.0, 100.0   # price ceiling: max(10 x starting price, 100 EUR/GJ)
FINAL_VALUE = 1e4       # value (EUR/GJ of fuel) of consumers that serve a final demand: cut last

def disp_supply_limit(dimensions, activities, technologies, tech_use_hourly, prices_hourly, iP, final=False):
    period = activities.periods[iP]
    if period in SKIP_PERIODS:
        return tech_use_hourly, prices_hourly
    nTb = dimensions['nTb']
    bal = technologies.balancers.activity_balances
    tech_use = np.sum(tech_use_hourly, axis=0)
    flows = tech_use[:, None] * bal
    net_vol = activities.volumes[:, iP]
    cap = technologies.balancers.supply_cap
    sprice = activities.supply_price          # per activity, nan = no scarcity price
    base = activities.supply_base             # starting (dispatch) price of each activity this period
    stocks = technologies.balancers.stocks
    use_max_all = np.minimum(stocks.evolution[:, iP] * technologies.balancers.cap2acts, cap)
    dispatch = np.array(technologies.balancers.dispatch)
    form = np.array(technologies.balancers.flexibility.form)
    cats = np.array(technologies.balancers.categories)
    use_min = getattr(stocks, 'use_min', None); use_cap = getattr(stocks, 'use_max', None)
    pinned = np.zeros(nTb, dtype=bool)
    if use_min is not None and use_cap is not None:
        pinned = (cats == 'XC Trade') & (use_min[:, iP] == use_cap[:, iP])
    exempt = (dispatch == 'Gas buffer') | (form == 'Storage') | pinned
    ents = activities.entities
    resolution = activities.resolution
    is_energy = np.array([a.is_energy for a in ents]); is_emis = np.array([a.is_emission for a in ents])
    other = ~is_energy & ~is_emis                    # demand / material activities

    # Margin of every technology at the current prices (EUR per unit of its activity)
    pbar = prices_hourly.mean(axis=0).copy()
    # Yearly fuels: dispatch only carries the fixed database price (0 for anything without a Primary source, e.g. the
    # heat chain). Value consumers with last period's yearly price instead (past information), or the current scarcity
    # price where one is set. Electricity and gas keep their current dispatch prices.
    if iP > 0:
        prev = activities.energies.prices.yearly[:, iP - 1]
        for a in ents:
            if a.energy_idx is not None and not a.is_electricity and resolution[a.idx] != 'daily':
                pbar[a.idx] = prev[a.energy_idx]
    pbar = np.where(np.isfinite(sprice), sprice, pbar)
    em_prices = (activities.emissions.prices.yearly[:, iP - 1] if iP > 0 else activities.emissions.prices.initialized)
    pem = np.zeros(len(ents))
    for a in ents:
        if a.is_emission and a.emission_idx is not None:
            pem[a.idx] = em_prices[a.emission_idx]
    vom = technologies.balancers.costs.voms[:, iP]
    margin = bal[:, is_energy] @ pbar[is_energy] - bal[:, is_emis] @ pem[is_emis] - vom
    serves_final = np.any(bal[:, other] > 0, axis=1)

    factor = np.ones(nTb)
    short_now = np.zeros(len(ents), dtype=bool)
    for act in ents:
        a = act.idx
        if not act.is_energy or act.is_electricity or act.is_emission or resolution[a] == 'daily':
            continue
        col = flows[:, a]
        producers = bal[:, a] > 0
        prod_max = np.sum(np.maximum(use_max_all[producers], tech_use[producers]) * bal[producers, a])
        consumers = (col < 0) & ~exempt
        cons = -col[consumers].sum()
        avail = prod_max - net_vol[a]
        if cons <= 0 or cons - avail <= max(TOL_ABS, TOL_REL * cons):
            continue
        short_now[a] = True
        idx = np.where(consumers)[0]
        rate = -bal[idx, a]                                   # GJ of fuel per unit of the consumer's activity
        value = (margin[idx] + rate * pbar[a]) / rate         # willingness to pay per GJ of this fuel
        value = np.where(serves_final[idx], FINAL_VALUE, value)
        order = idx[np.argsort(-value)]; vals = np.sort(value)[::-1]
        left = max(avail, 0.0); marginal = None
        for t, v in zip(order, vals):
            need = -col[t]
            served = min(need, left); left -= served
            factor[t] = min(factor[t], served / need if need > 0 else 1.0)
            if served < need - 1e-9 and marginal is None:
                marginal = v                                 # first consumer not fully served sets the price
        if marginal is None:
            marginal = vals[-1]
        p0 = base[a]; ceil = max(CEIL_MULT * p0, CEIL_MIN)
        target = min(max(marginal, p0), ceil)
        old = sprice[a] if np.isfinite(sprice[a]) else p0
        sprice[a] = old + DAMPING * (target - old)
        prices_hourly[:, a] = sprice[a]
        print(f"SUPPLYPRICE {period} {act.name}: consumed {cons:.1f}, max supply {avail:.1f} PJ, "
              f"marginal value {marginal:.2f}, price {old:.2f} -> {sprice[a]:.2f} EUR/GJ (start {p0:.2f})", flush=True)

    # Fuels that are no longer short relax back towards their starting price
    for a in np.where(np.isfinite(sprice) & ~short_now)[0]:
        if np.any((bal[:, a] < 0) & np.isfinite(cap) & ~exempt):
            prices_hourly[:, a] = sprice[a]          # consumers still held at a cut: the fuel is still scarce
            continue
        sprice[a] = sprice[a] + DAMPING * (base[a] - sprice[a])
        if abs(sprice[a] - base[a]) < 0.01:
            sprice[a] = np.nan; prices_hourly[:, a] = base[a]
        else:
            prices_hourly[:, a] = sprice[a]

    cut = factor < 1 - 1e-9
    if np.any(cut):
        cap[cut] = np.minimum(cap[cut], tech_use[cut] * factor[cut])
        tech_use_hourly[:, cut] = tech_use_hourly[:, cut] * factor[cut][None, :]
    if final:
        ids = technologies.balancers.ids
        capped = np.where(np.isfinite(cap))[0]
        print(f"SUPPLYPRICE {period} capped technologies: " + ", ".join(f"{ids[i]}={cap[i]:.1f}" for i in capped[np.argsort(-cap[capped])][:25]), flush=True)
        print(f"SUPPLYPRICE {period} settled prices: " + ", ".join(f"{ents[a].name}={sprice[a]:.2f}" for a in np.where(np.isfinite(sprice))[0]), flush=True)
        tech_use = np.sum(tech_use_hourly, axis=0)
        gap = net_vol - np.sum(tech_use[:, None] * bal, axis=0)
        for act in ents:
            if not act.is_emission and gap[act.idx] > max(TOL_ABS, 0.002 * abs(net_vol[act.idx])):
                print(f"SUPPLYPRICE UNMET {period} {act.name}: {gap[act.idx]:.1f} of {net_vol[act.idx]:.1f}", flush=True)
    return tech_use_hourly, prices_hourly
