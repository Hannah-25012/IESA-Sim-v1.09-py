# 11. Household investment decisions

How the model currently decides on four household investments: **solar panels, heating systems, passenger cars and energy labels**.
This page describes what the code does today, not what it should do. Problems are marked with a code such as **H1** and explained in
[12. Household issues](12-household-issues.md).

- [The short version](#the-short-version)
- [What the four decisions share](#what-the-four-decisions-share)
- [Residential PV](#residential-pv)
- [Heating systems](#heating-systems)
- [Passenger cars](#passenger-cars)
- [Energy labels](#energy-labels)
- [What households do not take into account](#what-households-do-not-take-into-account)
- [Merged database or simmodel.duckdb](#merged-database-or-simmodelduckdb)
- [Look it up yourself](#look-it-up-yourself)

**Basis.** Branch `ioana-hh-decisions`, December 2026. Numbers come from `merged_2026-12-16_v76_steel.duckdb` and the run of 17 December 2026
(`output/Policy + Agents`). The investment step was replayed outside the model with the saved prices of that run. It gave the same investments for all
household technologies in all seven periods, so the worked examples show what the model really does.

## The short version

| | Solar panels | Heating | Cars | Labels |
|---|---|---|---|---|
| **What triggers it** | last period's market results | heat demand that installed systems can't cover | kilometres that the remaining cars can't drive | fewer houses in the model than needed |
| **Who decides** | *Medium companies*, 10% return | *Consumers*, 5% return | *Consumers*, 5% return | *Consumers*, 5% return |
| **How** | pass a market test, then a score sets the GW | each agent type picks one system | each agent type picks one car | each agent type picks one label |
| **Options that compete** | none, PV is judged alone | 6 for label C-G, 5 for label A+, A, B | 7 | 2: A and A+ |
| **Main code** | [`invest_power_technologies`](../code/invest/invest_power_technologies.py#L4) | [`invest_energy_technologies`](../code/invest/invest_energy_technologies.py#L48) | [`invest_driver_technologies`](../code/invest/invest_driver_technologies.py#L4) | [`invest_driver_technologies`](../code/invest/invest_driver_technologies.py#L4) and [`invest_decommissioning`](../code/invest/invest_decommissioning.py#L4) |

Three things to remember:

1. **There are no individual households.** There is one national stock per technology. "Consumers" are four groups with a fixed share of the population.
2. **The four decisions don't know about each other.** Nobody weighs a heat pump *together with* insulation or solar panels. They are linked only through
   heat demand and through the prices of the previous period.
3. **Nobody decides to renovate, or to switch before the end of life.** The model first calculates how much is missing, and then only asks *which* technology fills it.

## What the four decisions share

[4. Investment decisions](04-investment.md) explains the general method. This is the part you need here.

```mermaid
flowchart TD
    P["Prices of the previous period"] --> L["Cost per unit (LCOP)"]
    L --> S["Four scores per technology"]
    S --> C["Each agent type picks one"]
    G1["Missing houses and kilometres"] --> B1["Labels and cars are built"]
    C --> B1
    B1 --> G2["Missing heat"]
    G2 --> B2["Heating systems are built<br/>3 rounds"]
    C --> B2
    I["Market results of the previous period"] --> B3["Solar panels are built"]
    B2 --> B3
    B3 --> M["Apply minimum and maximum stock"]
    M --> R["Remove the old labels<br/>that were upgraded"]
```

The order is set in [`mod2_invest`](../code/invest/mod2_invest.py#L18).

### Costs

All costs become one number, the LCOP: the cost per unit of service.

> LCOP = investment × annuity ÷ `cap2act` + fixed cost ÷ `cap2act` + variable cost and CO₂ tax + fuel

- **Prices are those of the previous period.** A decision in 2030 uses the average prices of 2025. The first period uses starting prices from the input.
- The **annuity** spreads the investment over the lifetime at the return of the agent profile. For Consumers (5%): 0.0963 for a car (15 years), 0.1128 for a
  boiler or heat pump (12 years) and 0.0583 for a label (40 years).
- **CO₂** from homes and cars falls outside the ETS. It is taxed at 100 €/t in 2025, rising by 20 per period to 200 €/t in 2050.

### Scores and choice

Each technology gets four scores from 0 to 1, *compared with the other technologies for the same service*:

| Criterion | 1 | 0 |
|---|---|---|
| Social attitude | Positive | Negative (Neutral = 0.5) |
| Emissions | lowest direct emissions | highest direct emissions |
| Cost | cheapest | 1.5 × the cheapest, or more |
| Complexity | Low | High (Med = 0.5) |

Each agent type multiplies the scores by its weights, adds them up and picks the **single** best technology:

| Consumers | Share | Social | Emissions | Cost | Complexity |
|---|---|---|---|---|---|
| Innovators | 5% | 1 | 1 | 0.5 | 0 |
| Early adopters | 10% | 0.5 | 0.6 | 1 | 0.5 |
| Majority | 60% | 0 | 0.3 | 1 | 1 |
| Laggards | 25% | 0 | 0 | 1 | 1 |

If two are equal, the cheaper one wins, then the cleaner one. If they are still equal, the group is split evenly.

The Majority alone is 60%, so a small change in cost can move more than half of the market at once.

### From choice to capacity

1. **By choice.** Each technology gets its share of the gap, up to its *investment potential*: the build rate (`change_max`) plus what retired. Without a build rate, this is 20% of the
   maximum stock plus what retired.
2. **By cost.** What is left goes to the cheapest technology with room, then the next. So something that nobody picked can still be built.
3. **Limits.** At the end, every stock is kept between its minimum and maximum.

None of the cars and heating systems has a build rate in the data, so the 20% rule applies to all of them.

## Residential PV

**Technology:** `PNL01_16`, *Solar PV - Residential - Power NL*. It supplies `Electricity NL - LV`, the low-voltage grid.

### How it works

Solar panels are treated **as a power plant, not as a household purchase**. The choice between agent types described above is not used.
[`invest_power_technologies`](../code/invest/invest_power_technologies.py#L4) runs these steps from the second period on:

1. **Market test.** PV may be built if its *capture rate* in the previous period was at least **0.7**. That is the average price at the moments PV produces, divided by the average
   price of the year. (There is also a test on utilisation, but PV always passes it: see **H10**.)
2. **Payback test.** At most 10 years. This test currently has no effect (**H10**).
3. **How much.** Between 1 GW and the build rate of 10 GW:
   > new GW = 1 + (10 − 1) × average score

   The score uses the four criteria. For cost, it takes the payback time instead of the LCOP: 3 years or less gives 1, and 10 years gives 0.
4. **Limits.** The result is kept within the minimum and maximum stock.

PV is assigned to *Medium companies*, because the whole electricity grid is. The LCOP of PV (16.2 €/GJ, or 58 €/MWh, in 2030) is calculated and saved, but it doesn't influence the decision.

### Worked example: 2035

PV had a capture rate of 0.72 in 2030, so it passes. Its scores are: social 1, emissions 0, cost 1, complexity 0.5.
(Emissions should be 1, since PV emits nothing: see **H9**.)

| Medium companies | Population | Weighted total ÷ sum of weights | Average score |
|---|---|---|---|
| Innovators | 5% | 1.5 ÷ 2.5 | 0.600 |
| Early adopters | 25% | 1.75 ÷ 2.6 | 0.673 |
| Majority | 50% | 1.5 ÷ 2.3 | 0.652 |
| Laggards | 20% | 1.5 ÷ 2 | 0.750 |
| **Average** | | | **0.674** |

New PV = 1 + 9 × 0.674 = **7.07 GW**. The model output is 7.0692 GW.

### Result

| | 2022 | 2025 | 2030 | 2035 | 2040 | 2045 | 2050 |
|---|---|---|---|---|---|---|---|
| Capture rate it looks at | – | 0.32 | 0.46 | 0.72 | 0.40 | 0.55 | 0.47 |
| Passes? | no power investment in the first period | no | no | **yes** | no | no | no |
| New PV (GW) | 0 | 1.93 | 0 | 7.07 | 0 | 0 | 0 |
| Stock (GW) | 7.12 | 9.05 | 9.05 | 16.12 | 16.12 | 16.12 | 14.19 |

The 1.93 GW in 2025 is not a decision. It brings the stock to the minimum in the database (9.05 GW). So **the entire growth after 2025 depends on one year in which
the capture rate was just above 0.7**.

## Heating systems

**Technologies.** There are two separate markets, and which one a house belongs to depends on its label:

| Houses with label C-G | | Houses with label A+, A or B | |
|---|---|---|---|
| `LTR01_01` | gas boiler | `LTR02_01` | *Dummy C-G tech*: the same heat mix as C-G houses |
| `LTR01_02` | gas boiler + wood stove | `LTR02_02` | gas boiler + solar heat |
| `LTR01_03` | district heating | `LTR02_03` | electric heater + solar heat |
| `LTR01_04` | hybrid heat pump | `LTR02_04` | air-source heat pump |
| `LTR01_05` | electric boiler | `LTR02_05` | ground-source heat pump |
| `LTR01_06` | hydrogen boiler | | |

Stock is in GW. One GW can supply 5.4 PJ of heat a year. All systems last 12 years, except district heating (40) and the dummy (1).

**The dummy** isn't a real appliance. It lets well-insulated houses use heat from the C-G market, for example from a normal gas boiler. Because it lasts one year, it retires every period
and must be chosen again every period.

### How it works

[`invest_energy_technologies`](../code/invest/invest_energy_technologies.py#L48) treats heat as an energy carrier:

1. **What is missing?** Heat demand of all houses *minus* what the remaining systems could supply at full capacity. The label decides the heat demand per house, so better labels mean smaller gaps.
2. **Choice.** The agent types pick a system per market, with the LCOP and scores described above.
3. **Build**, by choice and then by cost.
4. **Repeat, three rounds in total.** This matters: if the dummy is built in round 1, it needs C-G heat, and that creates a new gap in the C-G market in round 2.

Systems are replaced only when they retire. Nobody replaces a working gas boiler because a heat pump has become cheaper.

### Worked example: label C-G in 2030

**The gap.** After retirement, 29.9 GW is left, enough for 161.5 PJ. In round 1, 42.8 PJ is missing. In the A+, A, B market, the dummy is built (14.2 GW), which adds
76.7 PJ of demand in round 2. Together: 119.6 PJ, or **22.1 GW**.

**The cost**, with prices of 2025 (gas 14.44 €/GJ, electricity 27.75 €/GJ) and a CO₂ tax of 120 €/t:

| €/GJ | Investment | Fixed | CO₂ tax | Fuel | **LCOP** | Cost score |
|---|---|---|---|---|---|---|
| District heating | 0 | 1.85 | 0 | 16.62 | **18.47** | 1 |
| Gas boiler | 1.04 | 0.19 | 7.13 | 15.16 | **23.52** | 0.45 |
| Gas boiler + wood stove | 1.78 | 1.30 | 5.44 | 15.10 | **23.61** | 0.44 |
| Electric boiler | 3.13 | 0.37 | 0 | 28.03 | **31.54** | 0 |
| Hybrid heat pump | 10.45 | 5.56 | 1.43 | 15.37 | **32.80** | 0 |
| Hydrogen boiler | 1.88 | 0.93 | 0 | 38.53 | **41.33** | 0 |

For the gas boiler: investment = 50 M€ × 0.1128 ÷ 5.4 = 1.04. Tax = 0.0594 Mt × 120 = 7.13. Fuel = 1.05 PJ × 14.44 = 15.16.

**The choice** (weighted totals, highest in bold):

| | Innovators 5% | Early adopters 10% | Majority 60% | Laggards 25% |
|---|---|---|---|---|
| District heating | **2.000** | **1.850** | 1.300 | 1.000 |
| Gas boiler | 0.227 | 0.954 | 1.454 | **1.454** |
| Gas boiler + wood stove | 0.459 | 1.086 | **1.515** | 1.444 |
| Hybrid heat pump | 1.800 | 1.230 | 0.740 | 0.500 |

The hydrogen boiler also scores 2.000 with Innovators, but district heating is cheaper and wins the tie.

**The capacity:** district heating 15% = 3.32 GW, gas boiler 25% = 5.53 GW, gas boiler + wood stove 60% = 13.28 GW. This equals the model output.

District heating is cheapest partly because it has **no investment cost** in the data. The heat pump scores 0 on cost because it is more than 1.5 × as expensive as district heating.

### Result

| Stock (GW) | 2022 | 2025 | 2030 | 2035 | 2040 | 2045 | 2050 |
|---|---|---|---|---|---|---|---|
| **C-G:** gas boiler | 42.9 | 29.0 | 19.5 | 9.5 | 3.4 | 0 | 0 |
| gas boiler + wood stove | 9.0 | 14.4 | 24.7 | 23.7 | 13.3 | 11.9 | 11.9 |
| district heating | 2.5 | 3.0 | 6.3 | 16.6 | 16.1 | 15.1 | 14.1 |
| hybrid heat pump | 1.5 | 1.5 | 1.5 | 0 | 0 | 0 | 0 |
| hydrogen boiler | 0 | 0 | 0 | 0 | 0 | 0.4 | 0.4 |
| **A+, A, B:** dummy | 9.9 | 11.7 | 14.2 | 14.6 | 0.8 | 0 | 0 |
| gas boiler + solar | 0.2 | 0.2 | 0.2 | 0.2 | 0 | 0 | 0.2 |
| electric heater + solar | 0.1 | 0.1 | 0.1 | 0.1 | 20.1 | 20.1 | 20.1 |
| air-source heat pump | 2.3 | 5.0 | 5.0 | 5.0 | 0 | 0 | 0 |
| ground-source heat pump | 0 | 0 | 0 | 0 | 0 | 1.9 | 2.7 |

How to read this:

- **Agents never pick the hybrid or the air-source heat pump.** The 2.7 GW of air-source heat pumps in 2025 is forced by the minimum stock (5 GW). They retire by 2040 and don't come back.
- **2035: every agent type picks the hydrogen boiler**, which isn't allowed that year (maximum stock 0). So the cheapest alternative, district heating, is built (**H7**).
- **2040: everyone picks electric heating**, because the electricity price of 2035 was only 6 €/MWh. One period later it is 553 €/MWh (**H4**).
- **2045: ground-source heat pumps win** because the model lets them pay almost nothing for electricity (**H8**).

## Passenger cars

**Technologies.** Stock is in million cars. Each drives 11,100 km a year.

| | Car | Uses | CO₂ tax? |
|---|---|---|---|
| `TRC01_02` | ICE efficient | road fuel | yes |
| `TRC01_03` | ICE on bio-diesel | bio-diesel | no |
| `TRC01_04` | ICE on synthetic diesel | synthetic diesel | yes |
| `TRC01_08` | battery electric | electricity | no |
| `TRC01_09` | battery electric, smart charging (FLEX) | electricity | no |
| `TRC01_10` | battery electric, vehicle-to-grid (V2G) | electricity | no |
| `TRC01_11` | hydrogen | hydrogen | no |

There is no plug-in hybrid in the merged database.

### How it works

1. **What is missing?** Kilometres needed (an input) *minus* what the remaining cars can drive, from [`invest_drivers_sufficiency`](../code/invest/invest_drivers_sufficiency.py#L3).
2. **Choice** by the agent types.
3. **Build** by choice, up to the investment potential. For a battery car in 2030 this is 20% of 10 million, so 2 million per period.
4. **By cost**, if there is still a gap. In this step only the *maximum stock* counts, not the investment potential (**H15**).

Cars are bought only when old ones retire, after 15 years, or when demand grows. How long people keep a car, second-hand cars and company cars are not modelled.

### Worked example: 2030

**The gap.** Demand is 109.5 billion km. The 8.80 million cars that are left can drive 97.7. Missing: 11.8 billion km, or **1.065 million cars**.

**The cost**, in € per 1000 km:

| | Investment | Fixed | CO₂ tax | Fuel | **LCOP** | Cost score |
|---|---|---|---|---|---|---|
| Synthetic diesel | 61.7 | 175.4 | 13.3 | 51.4 | **301.8** | 1.000 |
| ICE efficient | 61.7 | 175.4 | 13.3 | 51.8 | **302.2** | 0.998 |
| Battery electric and FLEX | 173.2 | 116.9 | 0 | 18.0 | **308.2** | 0.958 |
| Bio-diesel | 61.7 | 175.4 | 0 | 83.8 | **320.9** | 0.873 |
| V2G | 232.8 | 116.9 | 0 | 18.0 | **367.8** | 0.563 |
| Hydrogen | 424.5 | 303.6 | 0 | 34.9 | **763.0** | 0 |

For the battery car: investment = €19,957 × 0.0963 ÷ 11.1 = 173.2. Fuel = 0.65 GJ per 1000 km × 27.75 €/GJ = 18.0.

V2G costs more only because its lifetime is 10 years instead of 15.

**The choice:**

| | Innovators 5% | Early adopters 10% | Majority 60% | Laggards 25% |
|---|---|---|---|---|
| Synthetic diesel | 1.500 | 1.750 | 1.500 | **1.500** |
| ICE efficient | 1.499 | 1.748 | 1.498 | 1.498 |
| Battery electric and FLEX | **2.479** | **2.308** | **1.758** | 1.458 |
| Bio-diesel | 2.437 | 2.223 | 1.673 | 1.373 |

Battery cars win 75%. The normal and the FLEX version are identical in every respect, so they get exactly half each: 0.399 million. Synthetic diesel gets 25%: 0.266 million.

### Result

| Stock (million) | 2022 | 2025 | 2030 | 2035 | 2040 | 2045 | 2050 |
|---|---|---|---|---|---|---|---|
| ICE efficient | 8.28 | 8.49 | 7.89 | 7.09 | 0 | 0 | 0 |
| ICE bio-diesel | 0.65 | 0.91 | 0.31 | 0 | 0 | 0 | 0 |
| ICE synthetic diesel | 0 | 0 | 0.27 | 0.27 | 0.27 | 0.12 | 0.12 |
| Battery electric | 0.33 | 0.60 | 1.00 | 1.86 | 6.67 | 6.45 | 6.67 |
| Battery electric FLEX | 0 | 0 | 0.40 | 1.26 | 3.66 | 3.44 | 3.66 |
| *Cars needed* | *9.25* | *9.65* | *9.87* | *9.98* | *10.03* | *10.02* | *9.97* |

**Why does the fleet change all at once in 2040?** The database has only 2.7 of the 9.25 million cars at the start. The model "buys" the other 6.6 million in 2022, all in one period.
They all retire in 2040, and 7.5 million electric cars are bought in that single period. This is a gap in the data, not a tipping point in behaviour (**H5**).

## Energy labels

**Technologies.** Houses are counted in thousands, for three house types with five labels each.

| | GFE | DC | B | A | A+ |
|---|---|---|---|---|---|
| Flats | `Res02_01` | `Res02_02` | `Res02_03` | `Res02_04` | `Res02_05` |
| Terraced | `Res03_01` | `Res03_02` | `Res03_03` | `Res03_04` | `Res03_05` |
| Other dwellings (detached, semi-detached) | `Res04_01` | `Res04_02` | `Res04_03` | `Res04_04` | `Res04_05` |

A label improvement is a **retrofit**: an investment in a better label that removes a house with a worse one. Every step up is possible, for example from GFE straight to A+. The table
`retrofittings` holds the cost of each step. The costs are the same in every period.

### How it works

1. **How many?** Houses needed *minus* houses present, per house type. The number of renovations is therefore set by the number of houses, **not by a decision to renovate** (**H1**).
2. **What does it cost?** The LCOP is the cost of the *cheapest* possible step to that label, plus the cost of heat. For A+ this is always the step from A.
   See [`invest_retrofit_potential`](../code/invest/invest_retrofit_potential.py#L33).
3. **Which label?** Only A and A+ compete. GFE, DC and B are marked as *buffer* in the merged database and are left out (**H2**). A+ always wins.
4. **Build**, up to the build rate per period: 300,000 flats, 340,000 terraced houses and 200,000 other dwellings.
5. **Which house is upgraded?** [`invest_decommissioning`](../code/invest/invest_decommissioning.py#L29) goes through the possible origin labels and takes the first one with stock left. The order is the
   order of the rows in the database: B first for flats and other dwellings, DC first for terraced houses. This isn't the label that the cost was based on (**H3**).

### Worked example: flats in 2030

**How many.** 3109.5 thousand flats needed, 2877.0 present: **232.5 thousand** upgrades.

**The cost**, in thousand € per flat per year, with a heat price of 13.34 €/GJ (2025) for A+, A and B:

| | Retrofit cost used | Investment | Heat | **LCOP** | Cost score |
|---|---|---|---|---|---|
| A+ | 2.927 (from A) | 0.171 | 0.227 | **0.397** | 1 |
| A | 2.990 (from B) | 0.174 | 0.268 | **0.442** | 0.775 |

A+ costs slightly less to reach and also uses less heat. It has the same or a better score on every criterion, so **all four agent types pick A+**.

**Build.** 232.5 is below the build rate of 300, so everything is built.

**Remove.** 232.5 thousand flats are removed from label B (325.5 → 93.0). The total is 2877.0 again. So in 2035, the same shortage appears, and the same happens again.

### Result

| Upgrades to A+ (thousand) | 2022 | 2025 | 2030 | 2035 | 2040 | 2045 | 2050 |
|---|---|---|---|---|---|---|---|
| Flats | 0 | 164 | 232 | 269 | 283 | 280 | 266 |
| Terraced | 0 | 145 | 224 | 267 | 283 | 279 | 263 |
| Other dwellings | 0 | 0 | 10 | 32 | 40 | 38 | 30 |

| Stock in 2050 (thousand) | GFE | DC | B | A | A+ | Total | Needed |
|---|---|---|---|---|---|---|---|
| Flats | 961 | 71 | 0 | 250 | 1595 | 2877 | 3143 |
| Terraced | 1032 | 0 | 387 | 380 | 1581 | 3380 | 3643 |
| Other dwellings | 299 | 634 | 350 | 260 | 310 | 1853 | 1883 |

How to read this:

- **The worst houses are never renovated.** The number of GFE houses stays the same from 2022 to 2050, because GFE is late in the list of origins.
- **Flats and terraced houses are upgraded ten times as often as other dwellings.** This isn't about behaviour or cost. The model starts with too few flats and
  terraced houses, and with too many other dwellings.
- **In 2022, the model adds 1.3 million houses with label GFE**, because the starting stock doesn't match demand (**H13**).

## What households do not take into account

These are choices in the design of the model or the data, not bugs. They do matter when you interpret the results or compare them with the
[planned household module](../HOUSEHOLD_INVESTMENT_MODULE.md).

| Not included | Consequence |
|---|---|
| Energy tax, network tariffs and VAT on household energy | Households pay roughly the wholesale price. The only energy taxes are on gas (10 €/GJ from 2035) and road fuel (25 €/GJ from 2040) |
| Subsidies for heat pumps, insulation, electric cars and solar panels | All are zero in the data. The code supports them, see [how to add a policy](09-code-map.md#add-a-policy) |
| Own use of solar power and net metering | PV earns only the market price at the moment it produces |
| Income, savings, home ownership, neighbours | Agent types differ only in their four weights |
| Early replacement | Everything stays until the end of its life, except houses that are upgraded |
| Combining measures | The label choice doesn't consider which heating system fits it |

## Merged database or simmodel.duckdb

The code is the same, but the household data differ a lot. `simmodel.duckdb` has [the old sign for emissions](10-known-issues.md#smaller-points), so use it only to compare inputs, not for results.

| | Merged (current) | `simmodel.duckdb` |
|---|---|---|
| Car types | 7, no plug-in hybrid | 11, with six ICE types and the plug-in hybrid `TRC01_07` |
| Cars at the start (million) | 2.68, where 9.25 are needed in 2022 | 9.34, where 9.46 are needed in 2020 |
| Social attitude to ICE cars | Positive | Neutral |
| House labels at the start | 1.26 million short of demand in 2022 | equal to demand in 2020 |
| Labels GFE, DC, B can be chosen | no (buffer) | yes |
| Dummy C-G at the start | 0 GW | 20 GW |
| Air-source heat pump in 2030 | 1100 €/kW | 450 €/kW |
| Residential PV | `PNL01_16`, at most 30 GW in 2050, build rate 10 GW, lifetime 25 years | `PNL06_01`, at most 210 GW, build rate 40 GW, lifetime 15 years |
| Planned retirement of the first PV panels | none | 8 GW, spread over 2025 to 2050 |
| Flexible electricity price for FLEX cars and air-source heat pumps | no (**H12**) | yes |

## Look it up yourself

This shows cost, share and new stock for one market and one period. Change the activity and year as needed. Run it from the root of the repository.

```python
import duckdb
con = duckdb.connect("output/Policy + Agents/simulation_excel.duckdb", read_only=True)
print(con.execute("""
    SELECT t.id, t.name,
           (SELECT SUM(value) FROM technology_lcops l WHERE l.tech_id = t.id AND l.period = 2030) AS lcop,
           (SELECT SUM(value) FROM technology_agent_choices c WHERE c.tech_id = t.id AND c.period = 2030) AS share,
           i.investment AS new_stock, s.stock
    FROM technologies t
    JOIN technology_investments i ON i.tech_id = t.id AND i.period = 2030
    JOIN technology_stock s ON s.tech_id = t.id AND s.period = 2030
    WHERE t.activity_name = 'Passenger Cars'
    ORDER BY lcop
""").df())
```

Activities to use: `Passenger Cars`, `Heat LT Houses C-G`, `Heat LT Houses A+,A,B`, `Houses - Residential Flats`, `Houses - Residential Terrace`, `Houses - Residential Dwellings`.

For PV, look at `capture_rate` in the table `generator_indicators` for `PNL01_16`, in the period *before* the decision.

> `share` is what agents *wanted*, and `new_stock` is what was *built*. They differ if a limit applies, or if the model filled the gap by cost.

Next: [12. Household issues](12-household-issues.md)
