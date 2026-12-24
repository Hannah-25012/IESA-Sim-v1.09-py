# 4. Investment decisions

This step answers: *which technologies are built, replaced or retired in this period?*
It is run by [`mod2_invest`](../code/invest/mod2_invest.py#L18).

- [Overview](#overview)
- [Step 1: what is left, and what is missing](#step-1-what-is-left-and-what-is-missing)
- [Step 2: what does each technology cost](#step-2-what-does-each-technology-cost)
- [Step 3: each agent type chooses](#step-3-each-agent-type-chooses)
- [Step 4: from choice to capacity](#step-4-from-choice-to-capacity)
- [Worked example: buses in 2030](#worked-example-buses-in-2030)
- [Energy carriers](#energy-carriers)
- [Power plants](#power-plants)
- [Non-CO₂ gases and carbon capture](#non-co2-gases-and-carbon-capture)
- [Step 5: final stocks and retirement](#step-5-final-stocks-and-retirement)
- [Why was my technology not built?](#why-was-my-technology-not-built)

## Overview

```mermaid
flowchart TD
    A["Retire old stock"] --> B["Room to grow<br/>and retrofit options"]
    B --> C["Gap per driver<br/>demand minus what is left"]
    C --> D["Cost per unit (LCOP)<br/>with last period's prices"]
    D --> E["Scores and choice<br/>per agent type"]
    E --> F["Drivers"]
    F --> G["Non-CO2 gases, CCUS"]
    G --> H["Energy carriers<br/>3 rounds"]
    H --> I["Power plants"]
    I --> J["Apply minimum and maximum stock"]
    J --> K["Plan retirement"]
```

The order matters. Drivers come first because they create the demand for energy. The carriers follow, in three rounds,
because a hydrogen plant itself needs electricity, gas or biomass. Power plants come last and follow different rules.

## Step 1: what is left, and what is missing

**Existing stock** = stock at the end of the last period − planned retirement.

**Gap** (drivers) = demand − Σ (existing stock × `cap2act`), from [`invest_drivers_sufficiency`](../code/invest/invest_drivers_sufficiency.py#L3).

**Investment potential**, the most that can be added in this period, from
[`invest_investment_potential`](../code/invest/invest_investment_potential.py#L16):

| Case | Investment potential |
|---|---|
| the technology has a build rate | build rate + what retired since the last period, up to the maximum stock |
| no build rate, but there is something to retrofit | the stock that can be retrofitted |
| neither | 20% of the maximum stock + what retired, up to the maximum stock |

So the build rate limits *growth*. Replacing what retired doesn't count against it.

**Retrofits.** If a database row says that a house with label C can become a house with label A, the C houses that exist are
the retrofit potential of A. The cost of A is then the cheapest retrofit cost, not the cost of a new one. See
[`invest_retrofit_potential`](../code/invest/invest_retrofit_potential.py#L4).

## Step 2: what does each technology cost

All costs are put together in one number: the **levelised cost of production** (LCOP), in M€ per unit of activity.
It is calculated by [`invest_tech_LCOPs`](../code/invest/invest_tech_LCOPs.py#L6).

> LCOP = investment + fixed cost + variable cost + fuels + emissions

| Part | Formula |
|---|---|
| Investment | investment cost × annuity ÷ `cap2act` |
| Fixed cost | fixed cost ÷ `cap2act` |
| Variable cost | *s* × (variable cost + emission taxes − feed-in) |
| Fuels | *s* × Σ (fuel per unit × fuel price) |
| Emissions | *s* × Σ (emission per unit × emission price) |

with annuity = *r* ÷ (1 − (1 + *r*)^−lifetime), where *r* is the expected return of the agent profile.

Details that change the outcome:

- **Prices are those of the previous period.** The first period uses the starting prices from the input.
- *s* is the **share of the main product**. If a plant makes heat and power, *s* is the part of its energy output that is the
  main activity. For technologies that don't supply energy, *s* = 1.
- An **investment subsidy** lowers the investment by its percentage, if the technology is subject to it.
- **Fuel taxes** are inside the fuel price. **Emission taxes** are charged here, on what is emitted.
- **Flexible users pay less for electricity.** Technologies that can shed or shift load pay the average of the cheapest hours,
  not the average of all hours.

The maximum stock, build rate and utilisation play no role in the LCOP. The model assumes that a new technology runs at full
`cap2act`.

## Step 3: each agent type chooses

**Scores.** [`invest_multicriteria_performance`](../code/invest/invest_multicriteria_performance.py#L5) gives each technology a score between 0
and 1 on four criteria, compared with the other technologies that supply the same activity.

| Criterion | 1 means | 0 means | In between |
|---|---|---|---|
| Social attitude | Positive | Negative | Neutral = 0.5 |
| Emissions | lowest emissions | highest emissions | linear |
| Cost | lowest LCOP | LCOP is 1.5 × the lowest, or more | linear |
| Complexity | Low | High | Med = 0.5 |

**Choice.** [`invest_tech_choices_per_act`](../code/invest/invest_tech_choices_per_act.py#L4) multiplies the scores by the
[weights of each agent type](01-concepts.md#who-decides-agents) and adds them. Each type picks the one technology with
the highest total. When two are equal, the cheaper one wins, then the cleaner one.

The **share** of a technology is the sum of the population shares of the types that picked it. With four types there are at
most four winners. A small change in cost can therefore move a whole group, 60% of consumers for example, at once.

**Left out of the competition:** technologies with a buffer capacity in the data. In the current data these are 24
technologies, including houses with labels GFE, DC and B, the blast furnace and residential solar PV.
They can still be built in the later rounds of step 4.

## Step 4: from choice to capacity

For drivers this is done by [`invest_driver_technologies`](../code/invest/invest_driver_technologies.py#L4):

1. **By choice.** Each technology gets its share of the gap, up to its investment potential.
2. **By cost.** If a gap is left, technologies are filled in order of LCOP, cheapest first, up to their *maximum stock*. The build
   rate does not apply here.
3. **Last resort.** If there is still a gap, everything goes to the technology with the most room, even beyond its maximum.
   [`invest_techstock_check`](../code/invest/invest_techstock_check.py#L6) then cuts it back to the maximum, so demand can stay unmet.

A technology that nobody chose can thus still be built in round 2.

## Worked example: buses in 2030

This example was calculated by hand from the input data and matches the model output exactly. It uses the current database.

**1. The gap.** Demand in 2030 is 522.8 Mvkm. One unit of stock is a thousand buses, which can drive 61 Mvkm a year.

| Thousand buses | End of 2025 | Retires | Left |
|---|---|---|---|
| Diesel | 5.284 | 1.5 | 3.784 |
| Natural gas | 2.0 | 0.6 | 1.4 |
| Battery | 1.1 | 0 | 1.1 |
| **Total** | **8.384** | **2.1** | **6.284** |

What is left can drive 6.284 × 61 = 383.3 Mvkm. The gap is 139.5 Mvkm, or **2.287 thousand buses**.

**2. The cost.** Buses belong to *Small companies*: 8% return and a lifetime of 15 years give an annuity of 0.1168.
The prices are those of 2025: 14.44 €/GJ for gas and 27.75 €/GJ for electricity.

| €/km (= M€/Mvkm) | Investment | Fixed | Variable and tax | Fuel | **LCOP** |
|---|---|---|---|---|---|
| Natural gas | 0.118 | 0.331 | 0.096 | 0.211 | **0.757** |
| Battery | 0.335 | 0.249 | 0 | 0.250 | **0.834** |
| Synthetic diesel | | | | | 1.137 |
| Diesel | | | | | 1.140 |
| Hydrogen | | | | | 1.149 |
| Bio-diesel | | | | | 1.355 |

For natural gas: investment = 61.8 M€ × 0.1168 ÷ 61 = 0.118. Fuel = 0.014615 PJ × 14.44 = 0.211.
Tax = 0.0008 Mt × 120 €/t = 0.096.

**3. The scores.** Cost score of the battery bus: 1 − (0.834 − 0.757) ÷ (0.5 × 0.757) = 0.797.

| | Social | Emissions | Cost | Complexity |
|---|---|---|---|---|
| Natural gas | 0.5 | 0.334 | 1 | 0.5 |
| Battery | 1 | 1 | 0.797 | 0.5 |

**4. The choice.** Weighted totals, highest in bold:

| | Innovators (5%) | Early adopters (15%) | Majority (55%) | Laggards (25%) |
|---|---|---|---|---|
| Natural gas | 1.33 | 1.70 | **1.600** | **1.50** |
| Battery | **2.40** | **2.15** | 1.597 | 1.30 |

Battery gets 5 + 15 = 20% and gas gets 80%. Notice how close the Majority is: 1.600 against 1.597. If the battery bus were
a fraction cheaper, its share would jump from 20% to 75%.

**5. The capacity.**

- Battery: 20% of 2.287 = 0.457. It has no build rate, so its limit is 20% of the maximum stock of 2.0, or **0.400**.
- Gas: 80% of 2.287 = 1.830. The 0.057 that the battery bus couldn't fill goes to the cheapest technology with room, which is
  gas: **1.887**.

## Energy carriers

[`invest_energy_technologies`](../code/invest/invest_energy_technologies.py#L48) does the same for carriers other than electricity, with these
differences:

- **The gap comes from capacity.** Demand is what all installed technologies would use at full `cap2act`
  ([`invest_energy_sufficiency`](../code/invest/invest_energy_sufficiency.py#L4)). This is on the safe side: not everything runs all year.
- The gap is also limited by what the pipe or grid could carry, if it has a maximum.
- It repeats **three times**, because new plants create new demand.
- In round "by cost", the build rate **does** apply.
- Converters without a source are blocked. An example is a compressor from low- to high-pressure hydrogen when nobody makes
  hydrogen ([`_unfed_converters`](../code/invest/invest_energy_technologies.py#L7)).
- What is still missing after three rounds is assigned to the preferred producer, beyond its limits, and recorded as *scarcity*.
  Step 5 cuts it back to the maximum stock.

## Power plants

Electricity isn't filled up to a gap. [`invest_power_technologies`](../code/invest/invest_power_technologies.py#L4) asks for each plant type:
*did this kind of plant do well in the last period?*

Three indicators of the last period are used ([how they are made](06-prices-and-indicators.md#indicators-for-power-plants)):
**capture rate** (CR), **utilisation** (NUF) and **cash flow**.

**1. The gate.** A technology may be built if one of these holds:

- CR ≥ 1.1 and NUF ≥ 0.05: it earns well, even if it runs little (a peak plant)
- NUF ≥ 0.7 and CR ≥ 0.7: it runs a lot at reasonable prices (a base-load plant)
- it is storage
- it has no history. Then the indicators are undefined and count as passed

**2. Payback.** Investment ÷ yearly cash flow must be at most 10 years. Undefined counts as passed.

**3. How much.** Between 1 GW and the build rate. Without a build rate, the upper end is the room up to the maximum stock.
The position in this range is the average score over the agent types. The four criteria are as in step 3, but for cost the
payback time is used: 3 years or less scores 1 and 10 years scores 0.

**4. Limits.** The result is kept between the minimum and maximum stock.

Two consequences:

- Every type that passes gets at least 1 GW, if there is room. There is **no check on how much power is needed**.
- In the first period no power plants are built, because there is no history.

> **The gate and the payback test do not work as intended with the current data.** The payback time is always 0 or undefined, and
> utilisation is undefined for every plant with a flat profile. See
> [Known issues](10-known-issues.md#power-investment-tests-that-always-pass).

## Non-CO2 gases and carbon capture

- **Non-CO₂ gases** (methane, nitrous oxide, F-gases): from 2030, [`invest_nerghg_technologies`](../code/invest/invest_nerghg_technologies.py#L9)
  builds measures in the same way as step 4. It [skips some activities](10-known-issues.md#some-non-co2-measures-are-skipped).
- **Carbon capture and use**: [`invest_ccus_technologies`](../code/invest/invest_ccus_technologies.py#L5) has the same structure but
  [never builds anything](10-known-issues.md#direct-air-capture-is-never-built). Plants with built-in capture, such as a gas plant with
  CCS, are not affected: they compete as ordinary producers.

## Step 5: final stocks and retirement

[`invest_techstocks_def`](../code/invest/invest_techstocks_def.py#L4) adds up all investments and applies the limits:

- below the **minimum** stock: extra stock is added (*forced investment*)
- above the **maximum** stock: the excess is removed (*forced retirement*)
- technologies that are always available (Primary, trade links, transformers, inland generation, undispatched, most emission
  accounts) simply get their maximum stock

[`invest_decommissioning`](../code/invest/invest_decommissioning.py#L4) then plans retirement:

- new stock retires in the first period at or after *now + lifetime*
- a retrofit removes the technology it replaced
- stock that is removed early is taken off its later planned retirement, so it isn't retired twice

## Why was my technology not built?

Go through this list, in this order. Results are in `simulation_excel.duckdb`; see
[Results](07-results.md#why-was-this-technology-chosen) for a query that shows most of it at once.

| Question | Where to look |
|---|---|
| Was there a gap at all? | log, or `activity_gap_drivers` in the [debug dump](08-advanced-modes.md#debug-dump) |
| Was it cheap enough? | `technology_lcops`. At 1.5 × the cheapest, the cost score is 0 |
| Did any agent type pick it? | `technology_agent_choices` |
| Is it left out of the competition? | `buffer_capacity` in the input is not 0 |
| Is there room? | `max` in `technology_stocks`, `change_max` in `technologies` |
| Power plant: did it pass the gate? | `generator_indicators` of the **previous** period |
| Is it a retrofit? | `retrofittings`, and whether the source technology still has stock |

Next: [5. Dispatch](05-dispatch.md)
