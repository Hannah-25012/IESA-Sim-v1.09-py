# 5. Dispatch

Dispatch answers: *given what is installed, how much does everything run, and when?*
It is run by [`mod3_dispatch`](../code/dispatch/mod3_dispatch.py#L9).

- [Overview](#overview)
- [The yearly balance](#the-yearly-balance)
- [When there is not enough](#when-there-is-not-enough)
- [Electricity, hour by hour](#electricity-hour-by-hour)
- [Gas and hydrogen networks](#gas-and-hydrogen-networks)
- [Infrastructure](#infrastructure)
- [Calibration years: 2022 and 2025](#calibration-years-2022-and-2025)

## Overview

Everything depends on everything: an electrolyser needs power, a gas plant needs gas, and a power plant with
heat output changes the heat balance. The model solves this by going round until the numbers settle.

```mermaid
flowchart TD
    A["Yearly balance<br/>nIb rounds"] --> B["Supply limit<br/>cut what cannot be supplied"]
    B --> C["Power: hourly<br/>nIp rounds"]
    C --> D["Gas and hydrogen networks"]
    D -->|"nId times"| A
    D --> E["Closing: balance, limit,<br/>balance, limit"]
    E --> F["Size grids, pipes and gas storage"]
```

The dispatch starts from simple starting prices, from [`initialize_prices`](../code/initialize/initialize_prices.py#L4): the average
cost of the primary technologies with the same energy label, and for emissions the cost of an allowance, both corrected for taxes
([with a sign that looks wrong](10-known-issues.md#taxes-lower-the-cost-in-dispatch)). Electricity and gas prices are then
replaced by the calculated ones.

## The yearly balance

[`disp_energy_balance`](../code/dispatch/disp_energy_balance.py#L8) handles everything that isn't dispatched per hour or in the gas networks. For each activity:

1. Gap = demand − supply, at the current use.
2. If there is a gap, technologies that supply this activity run more, in proportion to the **room they have left**. If there is a
   surplus they run less, in proportion to **what they run now**.
3. Use stays between 0 and stock × `cap2act`.

After one pass over all activities, the first ones are out of balance again, because later ones changed their demand. So the pass
is repeated `nIb` times (10). Primary technologies, such as imports, join only from the fourth round. That gives domestic
production priority over import.

**Cost plays no role in this step.** Two boilers that make the same heat both run according to their capacity, even if one is
more expensive to run. Cost has already been weighed in the investment step.

The yearly use is spread over the hours with the profile of the technology.

## When there is not enough

If consumers of a carrier want more than its producers can make, [`disp_supply_limit`](../code/dispatch/disp_supply_limit.py#L11) steps in. It works
like a market:

1. For each consumer, calculate what one GJ of this carrier is worth to it: what it earns with it, minus its other costs.
   Technologies that serve final demand get a very high value, so they are cut last.
2. Serve consumers from high to low value until the supply is used up. The rest is cut.
3. The price moves halfway towards the value of the first consumer that wasn't fully served. It never goes below the starting price, nor
   above 10 times that price or 100 €/GJ, whichever is higher.

It applies to carriers with a yearly balance, not to electricity or the gas networks. It is switched off in 2022 and 2025.
It writes the `SUPPLYPRICE` lines in the log. What is still not balanced at the end is reported as `SUPPLYPRICE UNMET`, but it
is **not** corrected.

## Electricity, hour by hour

[`disp_power`](../code/dispatch/disp_power.py#L27) matches supply and demand on each Dutch grid (HV and LV) and the EU market for all 8760 hours.
The steps below are repeated `nIp` times (3 with the current settings), because each one changes the prices that the others react to.

### 1. Prepare

[`disp_initialize_power`](../code/dispatch/disp_initialize_power.py#L29) collects:

- **Fixed demand** per hour: everything that uses electricity and isn't flexible, minus what cogeneration delivers.
- **Availability** per plant and hour: stock × `cap2act` × profile. Wind and solar follow the weather. Other plants are flat.
- **Marginal cost** per plant: variable cost + fuel + CO₂, minus the income from other products such as heat.

### 2. Merit order

[`disp_power_generators`](../code/dispatch/disp_power_generators.py#L4) sorts the plants of each grid by marginal cost, per hour, and switches them on
until demand is met. The last one sets the price.

If the plants of a Dutch grid can't meet demand, the model first looks at the price of help from outside: a link to another grid
or load that can be shed. If that isn't enough either, the price becomes the VOLL. The demand that isn't met appears in the results
as the use of the *Undispatched* technologies (`PNL_UD`, `PNL_UD_LV`).

### 3. Flexibility

| Kind | What it does | Rule | Function |
|---|---|---|---|
| **Shedding** (electrolysers, some industry) | runs in the cheapest hours until the guaranteed yearly production is reached | only if there is spare power in that hour. Decided once, in the first round | [`disp_power_shedding`](../code/dispatch/disp_power_shedding.py#L4) |
| **Load shifting** (demand response) | moves load from expensive to cheap hours within a window of 1 day to 1 year | part of the load is fixed, and total use stays the same | [`disp_power_loadshifting`](../code/dispatch/disp_power_loadshifting.py#L5) |
| **Batteries** | charge when cheap and discharge when expensive | the best schedule for the year with known prices. The price difference must cover losses and `min_spread`. Charging needs spare power | [`disp_power_batteries`](../code/dispatch/disp_power_batteries.py#L4) |
| **Links** (HV–LV transformer, trade with the EU) | carry power towards the grid with a shortage or a higher price | not more than the receiver lacks or the sender can spare | [`disp_power_interconnectors`](../code/dispatch/disp_power_interconnectors.py#L33) |

To keep batteries from switching back and forth between rounds, their schedule is averaged over the rounds.

Smart charging, vehicle-to-grid and `BE shifting` exist as labels in the data, but **no code acts on them**. These technologies
follow their fixed profile.

### 4. Settle

After the last round, the links and the merit order are run once more, so that flows, use and prices belong together. Then the
results go back to the yearly balance of the next `nId` round.

## Gas and hydrogen networks

[`disp_gas`](../code/dispatch/disp_gas.py#L4) handles carriers with a daily resolution: natural gas and hydrogen, each on a high-pressure (HD) and a
low-pressure (LD) network. For each network:

1. Producers that aren't flexible run according to their profile.
2. Dispatchable producers (import stations, compressors) share what is left in proportion to their capacity.
3. National gas extraction (`Gas01_01`) and the LNG station (`Gas01_04`) can't use more than their source supplies.
4. When compressors move gas in both directions between HD and LD, only the net flow is kept.

**Price.** The average cost of production, plus the fuel tax, minus the feed-in. The price is then shaped over the hours: up to 25% higher in the hours
with the highest net demand and up to 25% lower in the quietest (`gas_premium`), while the yearly average stays the same.

**Storage.** Gas storage is sized on the largest daily surplus or shortage. It is not an investment decision with costs and
agents.

## Infrastructure

[`disp_infrastructure`](../code/dispatch/disp_infrastructure.py#L4) runs last. For each grid or pipe:

- needed capacity = highest hourly flow ÷ `cap2act`
- if that is more than what exists, it is built, up to the maximum in `infrastructure_stocks`

**The networks follow the flows, not the other way round.** If the need is above the maximum, the capacity is capped and a warning is printed,
but the flows of that period stay as they were. Investment in the *next* period does take the maximum into account.

## Calibration years: 2022 and 2025

These years are history, and the model should reproduce the statistics. The rules below apply only then. If you add another
historical year, you need to extend all of them.

| Rule | Where |
|---|---|
| yearly use can't go above `use_max` or below `use_min` | [`CAPPED_PERIODS`](../code/dispatch/disp_energy_balance.py#L6) |
| the minimum stock is high enough for `use_min` | [`_load_technologies`](../code/read/mod0_load_duckdb.py#L370) |
| no cuts or scarcity prices | [`SKIP_PERIODS`](../code/dispatch/disp_supply_limit.py#L6) |
| old coal plant (`PNL01_01`) bids 150 €/MWh extra, so it comes after gas | [`HISTORICAL_BID_MARKUP`](../code/dispatch/disp_initialize_power.py#L15) |
| nuclear always runs, by bidding −3000 €/MWh | [`MUST_RUN_CALIBRATION`](../code/dispatch/disp_initialize_power.py#L21) |
| yearly trade with the EU is fixed to the statistics, except for hours with a surplus of wind and solar | [`shift_pinned_trade`](../code/dispatch/disp_power_interconnectors.py#L4) |
| that trade is corrected in 2025 (7.0 PJ less export, 5.7 PJ more import) | [`HISTORICAL_TRADE_BASE_ADJUST`](../code/dispatch/disp_power.py#L25) |

The extra bids change the order and the price, but not the reported costs.

Trade links stay fixed in later years too, if `use_min` and `use_max` are equal.

Next: [6. Prices and indicators](06-prices-and-indicators.md)
