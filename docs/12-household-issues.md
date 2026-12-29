# 12. Issues in household investment decisions

Bugs and data problems that affect solar panels, heating, cars and energy labels, each with a possible fix. **Nothing has been fixed.** How the decisions work is
explained in [11. Household decisions](11-household-decisions.md). Issues for the whole model are in [10. Known issues](10-known-issues.md).

- [Overview](#overview)
- [Where to start](#where-to-start)
- [Energy labels](#energy-labels): H1, H2, H3, H13, H14
- [Cars](#cars): H5, H6, H12, H15
- [Heating](#heating): H7, H8, H11
- [Solar panels](#solar-panels): H9, H10
- [Several decisions](#several-decisions): H4
- [Smaller points](#smaller-points)
- [How this was tested](#how-this-was-tested)

## Overview

**Impact** is the effect on household results: *high* means that the main conclusion for that decision is unreliable.
**Where** says whether the cause is in the code or in the merged database.

| # | Issue | Affects | Impact | Where |
|---|---|---|---|---|
| [H1](#h1-the-number-of-renovations-is-an-artefact) | The number of renovations is an artefact | labels | high | code |
| [H2](#h2-only-labels-a-and-a-can-be-chosen) | Only labels A and A+ can be chosen | labels | high | data |
| [H3](#h3-the-cost-of-one-renovation-is-charged-another-is-carried-out) | The cost of one renovation is charged, another is carried out | labels | medium | code |
| [H4](#h4-hours-with-unmet-demand-set-the-price-households-see) | Hours with unmet demand set the price households see | heating, cars, PV | high | code and data |
| [H5](#h5-most-cars-are-missing-at-the-start) | Most cars are missing at the start | cars | high | data |
| [H6](#h6-more-is-retired-than-exists) | More is retired than exists | cars, heating | medium | data and code |
| [H7](#h7-agents-choose-technologies-that-are-not-allowed) | Agents choose technologies that are not allowed | heating | high | code |
| [H8](#h8-ground-source-heat-pumps-get-electricity-almost-for-free) | Ground-source heat pumps get electricity almost for free | heating | high | data and code |
| [H9](#h9-solar-panels-get-the-worst-emission-score) | Solar panels get the worst emission score | PV | medium | data |
| [H10](#h10-the-payback-test-for-solar-panels-does-nothing) | The payback test for solar panels does nothing | PV | high | code |
| [H11](#h11-the-dummy-heating-option-is-too-cheap-and-too-clean) | The dummy heating option is too cheap and too clean | heating | medium | code and data |
| [H12](#h12-smart-charging-has-no-value) | Smart charging has no value | cars, heating | medium | code and data |
| [H13](#h13-the-houses-at-the-start-do-not-match-demand) | The houses at the start do not match demand | labels | high | data |
| [H14](#h14-reported-renovation-costs-are-too-high) | Reported renovation costs are too high | labels (costs) | medium | code |
| [H15](#h15-the-limit-on-growth-is-skipped-for-cars) | The limit on growth is skipped for cars | cars | medium | code |

## Where to start

1. **Data first: H5, H13, H2, H8 and H6.** They need no change in the code, and H5 and H13 have the largest effect.
2. **Then H7 and H4**, which decide most of the heating results.
3. **Then H1 and H3**, which need a decision on *how renovation should work*, not only a repair.
4. **H10** last: it affects all power plants and needs a new calibration.

Two warnings:

- **Don't fix H1 or H2 on their own.** Without H1, renovations almost stop. Without H2, agents choose *new houses with label GFE*. See below.
- **H9 also reaches the planned household module.** [The plan](../HOUSEHOLD_INVESTMENT_MODULE.md) says that the buffer block sits only in the choice module that it replaces.
  But the same flag also changes the scores, and those set the amount of solar panels. The plan still uses 41% of that result, for rental homes.

## Energy labels

### H1. The number of renovations is an artefact

**What happens.** A renovation is counted as an *extra* house that fills a shortage. Afterwards, [`invest_decommissioning`](../code/invest/invest_decommissioning.py#L29) removes the old house. The number
of houses stays the same, so the same shortage comes back in every period.

| Flats (thousand) | 2025 | 2030 | 2035 | 2040 | 2045 | 2050 |
|---|---|---|---|---|---|---|
| Needed | 3041 | 3109 | 3146 | 3160 | 3157 | 3143 |
| In the model, every period | 2877 | 2877 | 2877 | 2877 | 2877 | 2877 |
| Shortage = number of renovations | 164 | 232 | 269 | 283 | 280 | 266 |

So the model has 1.5 million flat renovations up to 2050 because the *same* missing flats are "built" again and again. It also has 8% too few flats in 2050,
which makes heat demand too low. This is the cause of the missing houses in [Known issues](10-known-issues.md#balances-that-do-not-close).

**Possible fix.** Separate the two decisions:
- *New houses* fill the shortage, at the cost of a new house, and remove nothing.
- *Renovation* gets its own rule, for example a share of the existing houses per period, where staying at the current label is one of the options.

Only removing the double count isn't enough. The shortage of flats would then be just the growth in demand: 68 thousand in 2030, 36 in 2035, 14 in 2040 and
none after that. Renovations would almost disappear.

### H2. Only labels A and A+ can be chosen

**What happens.** In the merged database, GFE, DC and B have `buffer_capacity = 1` for all three house types. The code reads that as "storage, don't let agents choose it"
([`is_buffer`](../code/entities.py#L132)). They also have 0 for the emission and cost scores. In `simmodel.duckdb`, these values are 0. In total, 24 technologies in the merged database have the flag, including a blast furnace, so it looks like a
column with a different meaning in IESA-Opt.

**Possible fix.** Set `buffer_capacity` to 0 for technologies that aren't storage, in the merge or while loading.

**Not on its own.** I tested this. A GFE house has no investment cost, so if heat is cheap, it is the cheapest "new" house. In 2025, 85% of the choices for flats go to GFE, and 140 thousand of them are added.
Set the maximum stock of GFE and DC to what exists today at the same time.

### H3. The cost of one renovation is charged, another is carried out

**What happens.** [`invest_retrofit_potential`](../code/invest/invest_retrofit_potential.py#L33) uses the cost of the *cheapest* step to a label. The house that is removed is the
first in the list with stock left. A comment in [`invest_decommissioning`](../code/invest/invest_decommissioning.py#L39) says that the list has the cheapest sources first, but nothing sorts it: it has the order of the rows in the database.

| To A+, thousand € per house | Cost in the decision | Label that is really removed | Real cost of that step |
|---|---|---|---|
| Flats | 2.9 (from A) | B, later DC | 4.9, later 10.1 |
| Terraced | 4.1 (from A) | DC, later B | 12.8, later 7.0 |
| Other dwellings | 7.5 (from A) | B | 12.8 |

A+ looks 1.7 to 3.5 times cheaper than what is carried out. As there are always A houses left, the lowest cost never changes. The order can also change if someone rebuilds the database.

The [planned module](../HOUSEHOLD_INVESTMENT_MODULE.md) (section 4.3) gives 4.88 as the price of an upgrade from B to A+. The model really calculates with 2.93.

**Possible fix.** Sort the sources by cost in one place, for example in `invest_retrofit_potential`, and use the average cost of the houses that will really be removed.

### H13. The houses at the start do not match demand

**What happens.** The merged database has fewer houses than are needed in 2022:

| Thousand houses | At the start | Needed in 2022 | Missing |
|---|---|---|---|
| Flats | 2309 | 2916 | 607 |
| Terraced | 2858 | 3380 | 522 |
| Other dwellings | 1617 | 1747 | 130 |

Labels A and A+ are at their maximum in 2022, so the model fills the shortage with the cheapest label that has room: **1.3 million houses with label GFE**. They are never
renovated afterwards. For other dwellings, the minimum stocks of 2022 then add too many houses, so there is no shortage and hardly any renovation up to 2050.

**Possible fix.** Correct `stock_initial` so that it adds up to the demand of 2022 with the real distribution of labels, and make the minimum stocks of 2022 match it. In `simmodel.duckdb`, the starting
stock and demand are equal.

### H14. Reported renovation costs are too high

**What happens.** Agents decide with the retrofit cost, but the results use the full investment cost of the new label
([`results_system_costs`](../code/write/results_system_costs.py#L127)). In 2025, 164 thousand flats are upgraded:

| Cost per flat (thousand €) | Total |
|---|---|
| 2.9 in the decision | 0.48 B€ |
| 4.9 for the step from B, which is carried out | 0.80 B€ |
| 11.65 in the results (`new_build_cost`) | 1.92 B€ |

**Possible fix.** Save the retrofit cost per investment, and use it in `results_system_costs`.

## Cars

### H5. Most cars are missing at the start

**What happens.** The merged database starts with 2.68 million cars, but 9.25 million are needed in 2022. `simmodel.duckdb` has 9.34 million. The older ICE types seem to have been lost in the
merge: *ICE efficient* in the merged data has the same starting stock (1.7 million), retirement and costs as the newest ICE type (`TRC01_04`) in `simmodel.duckdb`.

The model buys the missing 6.6 million cars in 2022, for 65 B€. They all retire in 2040, and then 7.5 million electric cars are bought at once, for 105 B€. Until then, only few cars retire, so electric
cars grow slowly, no matter how attractive they are.

**Test.** With the full fleet at the start, and retirement spread as in `simmodel.duckdb`:

| Electric cars (million) | 2030 | 2035 | 2040 | Bought in 2040 |
|---|---|---|---|---|
| Now | 1.4 | 3.1 | 10.3 | 7.5 |
| With the full fleet | 3.0 | 5.2 | 9.2 | 4.3 |

This test also limits the retirement of bio-diesel cars to what exists (H6).

**Possible fix.** Add the missing 6.6 million cars to `stock_initial`, and spread their retirement (`dec_planned`) over 2025, 2030 and 2035. Consider bringing back the plug-in hybrid.

### H6. More is retired than exists

**What happens.** For some technologies, the planned retirement is larger than the starting stock:

| | Stock at the start | Planned retirement |
|---|---|---|
| ICE bio-diesel (`TRC01_03`) | 0.647 million | 1.7 million |
| Gas boiler (`LTR01_01`) | 42.9 GW | 45 GW |

The stock then becomes **negative**, which has two effects:

- The shortage is too large, so too many other cars are bought. In 2040 there are 10.59 million cars where 10.03 are needed.
- The stock is set back to 0, and that correction is recorded as an investment: 0.49 million bio-diesel cars in 2035 and 0.56 in 2040 (2.9 and 3.3 B€), and 2.1 GW of gas boilers in 2045.
  These cars don't exist, but they do "retire" 15 years later, so the problem returns in 2050.

**Test.** If retirement can't exceed the starting stock, the number of cars matches demand and these investments disappear.

**Possible fix.** Correct the data. Also limit the retirement in [`mod1_initialize`](../code/initialize/mod1_initialize.py#L175), which already calculates the difference (`decom_dif`) but doesn't use it, and give a warning.

### H12. Smart charging has no value

**What happens.** Flexible technologies should pay a lower electricity price. The code recognises only the text `DR shifting`
([`invest_tech_LCOPs`](../code/invest/invest_tech_LCOPs.py#L103)). In the merged database, FLEX cars are called `EV smart charge` and air-source heat pumps `BE shifting`. In `simmodel.duckdb`, both are `DR shifting`.

The normal and the FLEX car are therefore identical, and the model splits buyers exactly 50/50. That split has no meaning. The hourly power calculation
([`disp_initialize_power`](../code/dispatch/disp_initialize_power.py#L67)) looks for the same text, so these technologies don't shift their load there either.

**Possible fix.** Translate the IESA-Opt names while loading, or let the code accept them. Decide on purpose how `EV P-to-Grid` should count. Do this together with H8, which is in the same lines.

### H15. The limit on growth is skipped for cars

**What happens.** If a gap is left after the choices, [`invest_driver_technologies`](../code/invest/invest_driver_technologies.py#L45) fills it up to the *maximum stock* and ignores the investment potential.
In 2040, the limit for battery cars is 2.4 million per period, but 5.1 million are built. The same step for energy carriers does apply the limit. A comment there describes skipping it as a bug that was fixed.

**Possible fix.** Use the same limit in `invest_driver_technologies`. Fix H5 first, otherwise demand for cars can't be met in 2040.

## Heating

### H7. Agents choose technologies that are not allowed

**What happens.** Technologies with a maximum stock of 0 still take part in the choice, and they also set the lowest cost that the others are compared with.

In 2035, hydrogen costs 0 (the price of 2030), so the hydrogen boiler is by far the cheapest: 2.7 €/GJ against 13.1 for district heating. All other systems get a cost score of 0 and **all four agent types pick hydrogen**. Its maximum stock in 2035 is 0, so nothing is built.
The model fills the gap by cost, with 10.3 GW of district heating that nobody chose.

| New in 2035 (GW) | Now | Test: without technologies that aren't allowed |
|---|---|---|
| District heating | 10.3 | 0.5 |
| Gas boiler | 0 | 8.8 |
| Electric boiler | 0 | 1.0 |

It also happens in 2022 and 2025, for the hydrogen boiler, the electric boiler, the ground-source heat pump and some cars.

**Possible fix.** Leave out technologies without room (maximum stock ≤ remaining stock) in [`invest_multicriteria_performance`](../code/invest/invest_multicriteria_performance.py#L88) and
[`invest_tech_choices_per_act`](../code/invest/invest_tech_choices_per_act.py#L44). Both need it, otherwise the scores are still wrong. The hydrogen price of 0 in 2030 also needs a check. I did not look for its cause.

### H8. Ground-source heat pumps get electricity almost for free

**What happens.** `LTR02_05` has `DR shifting` with a non-negotiable share of **0**, in both databases. The code then uses the average price of the *cheapest 0%* of the hours, which is the single cheapest hour of the year
([`flex_adjusted`](../code/invest/invest_tech_LCOPs.py#L112)). The price ranges start with one hour.

| Electricity cost per GJ heat | 2025 | 2030 | 2035 | 2040 | 2045 | 2050 |
|---|---|---|---|---|---|---|
| Air-source heat pump | 93.6 | 8.4 | 3.3 | 0.5 | 45.2 | 22.1 |
| Ground-source, now | 0.03 | 0 | 0.02 | 0.02 | 0.02 | 0.02 |
| Ground-source, with the average price | 79.0 | 7.2 | 2.8 | 0.4 | 38.8 | 19.1 |

This is why all agents pick it in 2045, and 75% in 2050.

**Test.** With the average price, 95% pick the gas boiler with solar heat in 2045, and 75% pick the air-source heat pump in 2050.

**Possible fix.** Put a realistic share in the data. In the code, treat 0 as "no value", and check the formula: a *more* flexible technology now gets *fewer* hours to choose from. With a share of 0.2, the flexible 80% of
the use pays the price of the cheapest 20% of the hours.

### H11. The dummy heating option is too cheap and too clean

**What happens.** Houses with label A+, A or B can use *Dummy C-G tech*: heat from the C-G market, mostly gas boilers. Its cost is the price of that heat, and
[`post_prices`](../code/postprocess/post_prices.py#L135) includes only fuel and variable costs, not the investment, fixed costs or CO₂ tax. In 2030 the dummy costs 15.4 €/GJ, while the average C-G system costs 23.7.
It has no direct emissions, so it also gets the full emission score.

Heat pumps, which do pay all of their costs, compete with this. The dummy gets 100% of the choices up to 2035.

**Test.** With the full costs and emissions, the dummy still gets 85 to 95% up to 2035. The rest goes mostly to electric heaters with solar heat, and to ground-source heat pumps in 2025 because of H8. So this isn't the only reason that heat pumps don't grow: their investment cost, and the rule that anything above 1.5 × the
cheapest gets 0, matter more.

**Possible fix.** Give the dummy the average investment, fixed cost and emission factor of the C-G systems, only for the decision. Better: let A+, A and B houses choose a gas boiler directly, and remove the dummy.

## Solar panels

### H9. Solar panels get the worst emission score

**What happens.** Residential PV also has the buffer flag of H2. PV isn't chosen by agent types, so it seems harmless. But
[`invest_multicriteria_performance`](../code/invest/invest_multicriteria_performance.py#L88) skips flagged technologies too, so the emission score of PV stays **0** instead of 1. That score is used to decide how many GW are built.

**Test.** Without the flag, the model wants 8.4 GW instead of 7.1 GW in 2035. The maximum stock limits it to 7.95 GW.

**Possible fix.** Set `buffer_capacity` to 0 for `PNL01_16` (together with H2).

### H10. The payback test for solar panels does nothing

This is part of a [known issue for all power plants](10-known-issues.md#power-investment-tests-that-always-pass). For residential PV it means:

- **The payback time is always 0 years**, because the stock of the current period is still 0 at that moment. So PV always gets the full score for cost. With the existing stock, it would be 16 years in 2035, and **no PV would be built at all** after 2025.
- **Utilisation is always about 1**, so that test always passes.
- Only the capture rate is left. PV is built if it is above 0.7, no matter how much it costs.

PV is also judged as an investment by *Medium companies*, with a return of 10% instead of the 5% of Consumers, and without the value of own use. A household usually looks at its own bill, not at the wholesale market.

**Possible fix.** For the payback time, see [Known issues](10-known-issues.md#power-investment-tests-that-always-pass). For households, it would be better to take PV out of the power plant rules and decide on the household's own payback time
(retail price for own use, market price for the rest). The [planned module](../HOUSEHOLD_INVESTMENT_MODULE.md) already includes an override for this.

## Several decisions

### H4. Hours with unmet demand set the price households see

**What happens.** Households buy electricity from the low-voltage grid at its *average* price of the previous period. If demand can't be met in an hour, the price in that hour is 10,000 €/MWh. A few hundred of these hours dominate the average:

| Low-voltage electricity | 2022 | 2025 | 2030 | 2035 | 2040 | 2045 | 2050 |
|---|---|---|---|---|---|---|---|
| Hours with unmet demand | 811 | 0 | 1 | 1 | 469 | 233 | 141 |
| Median price (€/MWh) | 178 | 109 | 19 | 2 | 4 | 4 | 2 |
| **Average price, used for decisions** (€/MWh) | **1075** | **100** | **39** | **6** | **553** | **274** | **164** |
| High-voltage average (€/MWh) | 166 | 100 | 42 | 74 | 135 | 115 | 90 |

The price jumps from 6 to 553 €/MWh and back, and so do the choices for heating.

**Test.** With the high-voltage price instead, in each period separately:

| Decision in | Now | With the high-voltage price |
|---|---|---|
| 2025, cars | 0% battery electric | 75% battery electric |
| 2040, heating A+, A, B | 100% electric heater + solar | 100% dummy (mostly gas) |
| 2040, heating C-G | 100% electric boiler | 60% district heating, 25% gas + wood, 15% hydrogen |
| 2045, heating A+, A, B | 100% ground-source heat pump | 100% air-source heat pump |

**Cause.** The high-voltage grid has no such hours in the same years, so the shortage is between the two grids. The transformer (`PNL06_01`) is at its maximum stock in every period, from 9 GW in 2022 to 40 GW in 2050, so it is the likely limit. I haven't investigated this further.

**Possible fix.** Find out why the low-voltage grid is short, and correct that first. In addition, leave the hours with unmet demand out of the average that is used for decisions, or cap them: a household doesn't pay 10,000 €/MWh.

## Smaller points

**Checked in the data or the run**

- **Some starting stock never retires**, because it has no planned retirement: 7.12 GW of residential PV (lifetime 25 years) and 0.33 million electric cars (lifetime 15 years). *Fix:* fill in `dec_planned`.
- **Heat demand per house jumps up in 2030.** `activity_efficiency_improvement` lowers it by 22% in 2022 and 25% in 2025, but by only 3% in 2030. The first two look like a calibration to recent years. If the saving was meant
  to last, heat demand from 2030 on is too high. *Check with whoever made the table.*
- **All cars have a positive social attitude**, also those on petrol and diesel. In `simmodel.duckdb` ICE cars are neutral. The criterion now makes no difference between cars. *Fix:* use the original values.
- **District heating has no investment cost** in either database, and its networks are not charged to the household. This makes it look cheap (see the [example](11-household-decisions.md#worked-example-label-c-g-in-2030)). *Check if this is on purpose.*
- **Investment costs of labels fall sharply** between 2040 and 2045, for example from 7.10 to 1.30 for flats with label A. Decisions use the constant retrofit costs, so only the reported costs are affected. *Check the source.*

**From the code, not tested separately**

- **The limit on growth applies per round** in [`invest_energy_technologies`](../code/invest/invest_energy_technologies.py#L114). For investments by choice, it isn't reduced by what earlier rounds built. In theory, a heating system can grow by up to three times its limit in one period.
  *Fix:* subtract the investments of earlier rounds.
- **A retrofit or new house uses the same price.** As soon as one house can be upgraded, new houses also cost only the retrofit price. This is solved together with H1.

## How this was tested

- **Replay.** The investment step (`mod2_invest`) was run separately, with the prices, stocks and indicators saved in `output/Policy + Agents/simulation_excel.duckdb`. Without changes, it gives the same investments as the saved run for all household technologies and periods.
- **Tests.** Each test changes one thing in memory and runs the same step again. No code or data in the repository was changed.
- **Limits.** Dispatch and prices were *not* recalculated. The tests show the direction and the size of the direct effect. The final numbers after a fix will differ, because prices will change too.
  Do a full run after each fix, and [compare it with the old one](09-code-map.md#check-that-a-change-did-only-what-i-wanted).
- H1 (after the fix), H3 and H14 were calculated from the data and the results, without a replay.

---

Fixed something? Remove it here, and update [11. Household decisions](11-household-decisions.md).
