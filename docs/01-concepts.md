# 1. Concepts

This page explains the ideas you need before anything else in the documentation makes sense.
No code knowledge is needed.

- [What the model answers](#what-the-model-answers)
- [Activities and technologies](#activities-and-technologies)
- [Stock, use and capacity](#stock-use-and-capacity)
- [Kinds of activities](#kinds-of-activities)
- [Time](#time)
- [Who decides: agents](#who-decides-agents)
- [Prices](#prices)
- [Emissions and policies](#emissions-and-policies)
- [What the model does not do](#what-the-model-does-not-do)
- [Units and signs](#units-and-signs)
- [Glossary](#glossary)

## What the model answers

Given a demand scenario, a set of technologies and a set of policies: what does the Dutch energy system
look like in each period up to 2050? That means installed capacities, energy use, hourly electricity prices,
system costs and greenhouse gas emissions.

The model covers all sectors that use energy or emit greenhouse gases: homes, services, agriculture, industry,
refineries, transport, power, heat networks, gas, hydrogen and ammonia. It also covers non-CO₂ gases and land use.
Neighbouring countries appear only as one electricity market you can trade with.

## Activities and technologies

Everything in the model is either an **activity** or a **technology**.

- An **activity** is something that is supplied and demanded: bus kilometres, low-temperature heat for houses,
  electricity on the high-voltage grid, hydrogen, or tonnes of CO₂.
- A **technology** turns some activities into others: a battery bus turns electricity into bus kilometres.

Each technology has one **main activity**, the thing it exists to supply. Its recipe is a row of coefficients
(the *activity balance*). Positive means it produces, negative means it consumes, per unit of the main activity.
This is the recipe of a bus on natural gas (`TRB01_04`):

| Activity | Coefficient | Meaning |
|---|---|---|
| Buses | +1 | supplies 1 million vehicle-kilometres (Mvkm) |
| Natural Gas LD | −0.014615 | needs 0.014615 PJ of gas from the low-pressure network |
| CO2 Air n-ETS | +0.0008 | emits 0.0008 Mt of CO₂ outside the emissions trading system |

All recipes together form one large table: technologies in rows, activities in columns. Almost every calculation
in the model is this table multiplied by something. Demand for electricity, for example, is never typed in. It is
the sum over all technologies of *how much they run* times *how much electricity they need*.

```mermaid
flowchart LR
    G["Gas extraction<br/>and import"] --> HD["Natural Gas HD"]
    HD --> LD["Natural Gas LD"]
    LD --> B1["Natural gas bus"]
    W["Wind, solar,<br/>power plants"] --> HV["Electricity HV"]
    HV --> LV["Electricity LV"]
    LV --> B2["Battery bus"]
    B1 --> BUS["Buses (Mvkm)<br/>demand is an input"]
    B2 --> BUS
    B1 --> CO2["CO2 Air n-ETS"]
```

In the code, activities and technologies are objects: [`Activity`](../code/entities.py#L18) and
[`Technology`](../code/entities.py#L68).

## Stock, use and capacity

| Term | Meaning | Unit |
|---|---|---|
| **Stock** | how much of a technology exists | unit of capacity (UoC): GW, thousand vehicles, Mt/year… |
| **Use** | how much it runs in a year | unit of activity (UoA): PJ, Mvkm, Mt… |
| **`cap2act`** | the most one unit of stock can supply in a year | UoA per UoC |

So `maximum yearly use = stock × cap2act`. For example:

- A thousand buses can drive 61 Mvkm a year: `cap2act = 61`.
- 1 GW running all year gives 31.536 PJ.
- For onshore wind `cap2act = 6.2`. It already includes the full-load hours, so 1 GW of wind gives 6.2 PJ, not 31.5.

## Kinds of activities

The *type* of an activity decides how the model treats it.

| Type | What it is | Demand comes from |
|---|---|---|
| **Driver** | final demand: transport, heat for houses, steel, … | the input data, per period |
| **Energy**, **Fix Energy** | energy carriers | the technologies that consume them |
| **Material conversion** | intermediate materials | the technologies that consume them |
| **Emission**, **EmissionReport** | CO₂ and other greenhouse gases, per accounting category | produced as a by-product |
| **Credits** | certificates between technologies | the technologies that need them |

The current data have 128 activities, of which 52 are drivers, and 401 technologies.

An activity also has a **resolution** that sets how precisely it is balanced:

| Resolution | Balanced per | Used for |
|---|---|---|
| yearly | year | most carriers and all drivers |
| hourly | hour, with a merit order | electricity (HV and LV) |
| daily | year, with storage sized on daily balances | gas and hydrogen networks (HD and LD) |

HV and LV are the high- and low-voltage grids. HD and LD are the high- and low-pressure pipe networks.

## Time

- **Periods.** The model solves a list of years from the database, for example 2022, 2025, 2030 … 2050.
  What happens in the years between them is not simulated.
- **Hours.** Within a period, electricity runs over 8760 hours. Other uses are spread over the hours by a fixed profile.
- **No looking ahead.** An investor in 2030 sees the prices of 2025 and assumes they stay. This is called *myopic*.
  The optional [foresight mode](08-advanced-modes.md#foresight) relaxes it.
- **Calibration years.** 2022 and 2025 are history. For those years the model gets extra constraints from
  the database so that it reproduces statistics. See [Dispatch](05-dispatch.md#calibration-years-2022-and-2025).

## Who decides: agents

Not everyone wants the same thing. Each activity belongs to an **agent profile**, which sets the return on
investment that investors expect. Within a profile, investors are split over four **agent types**.

| Profile | Expected return | Innovators | Early adopters | Majority | Laggards |
|---|---|---|---|---|---|
| Consumers | 5% | 5% | 10% | 60% | 25% |
| Farmers | 5% | 2% | 8% | 60% | 30% |
| Small companies | 8% | 5% | 15% | 55% | 25% |
| Medium companies | 10% | 5% | 25% | 50% | 20% |
| Large companies | 12% | 0% | 30% | 70% | 0% |

Each type gives its own weight to four criteria:

| Criterion | Innovators | Early adopters | Majority | Laggards |
|---|---|---|---|---|
| Social attitude | 1 | 0.5 | 0 | 0 |
| Emissions performance | 1 | 0.6 | 0.3 | 0 |
| Cost performance | 0.5 | 1 | 1 | 1 |
| Complexity (easy is good) | 0 | 0.5 | 1 | 1 |

(Current data. Both tables are inputs you can change.)

Each type picks the *single* technology that scores best for it. The mix in the results comes from the different
types picking different technologies. How this works step by step is in
[Investment decisions](04-investment.md#step-3-each-agent-type-chooses).

## Prices

Prices are results, not inputs, except for imported and extracted fuels, whose cost is an input.

- **Electricity**: each hour, the most expensive plant still needed sets the price.
- **Other carriers**: the average cost of the technologies that produced them.
- **Shortage of electricity**: the price jumps to the *value of lost load* (VOLL), 10,000 €/MWh in the current data.

Investors in one period use the prices of the period before. That is how the periods are linked. Details are in
[Prices and indicators](06-prices-and-indicators.md).

## Emissions and policies

Emissions are activities too, with separate categories. `CO2 Air ETS` falls under the European emissions trading
system and `CO2 Air n-ETS` does not. International transport and the end-of-life of feedstocks have their own categories.
The *reported* national total counts only the first two.

Four instruments influence decisions:

| Instrument | What it does |
|---|---|
| Emission price or tax | makes technologies that emit more expensive |
| Fuel tax | makes using a carrier more expensive |
| Feed-in subsidy | pays producers per unit of a carrier |
| Investment subsidy | pays a percentage of the investment |

**Emission targets do not steer the model.** They are drawn as a line in the emissions graph, so you can see whether
the scenario meets them. If it doesn't, strengthen the policies.

## What the model does not do

- It does not find the cheapest system. That is what IESA-Opt is for.
- It does not guarantee that every balance closes. When supply is short it prints a warning and goes on. Always check the
  [log](02-running-the-model.md#reading-the-log).
- Demand for drivers does not respond to prices.
- There is no spatial detail within the Netherlands, only voltage and pressure levels.
- Pipe and cable limits do not restrict the hourly flows. See [Infrastructure](05-dispatch.md#infrastructure).

## Units and signs

| Quantity | Unit | Note |
|---|---|---|
| Energy | PJ | 1 TWh = 3.6 PJ |
| Energy price | M€/PJ, the same as €/GJ | multiply by 3.6 for €/MWh |
| Emissions | Mt | CO₂-equivalent |
| Emission price | €/t, the same as M€/Mt | |
| Investment cost | M€ per UoC | one-off ("overnight") |
| Fixed cost (FOM) | M€ per UoC per year | paid whether it runs or not |
| Variable cost (VOM) | M€ per UoA | paid per unit of use, fuel not included |
| System costs in results | B€ per year | |

**Sign of emissions.** A technology that emits has a *positive* coefficient on the emission activity. One that captures
has a negative coefficient. This is also the IESA-Opt convention. Older workbooks used the opposite sign. Use
only those with "emissions sign flipped" in the name, or every emission result has the wrong sign.

## Glossary

| Term | Meaning |
|---|---|
| Activity | anything supplied and demanded: a service, a carrier, a material, an emission |
| Activity balance | the recipe of a technology: what it makes and needs per unit of its main activity |
| Annuity | the yearly payment that repays an investment, with interest, over its lifetime |
| Buffer | a storage technology sized by the gas dispatch. In the choice step: any technology with a buffer capacity in the data, which is then left out of the competition |
| Capture rate | the average price a plant earns divided by the average price of the year |
| CCUS | carbon capture, use and storage |
| Dispatch | deciding how installed technologies are used through the year |
| Driver | an activity whose demand is an input |
| ETS, n-ETS | inside or outside the EU emissions trading system |
| Gap | demand that existing capacity cannot meet |
| LCOP | levelised cost of production: all costs per unit of activity |
| Leg | a run that covers only part of the horizon and continues another run |
| Merged database | an input database built from both the IESA-Sim and the IESA-Opt data |
| Merit order | plants sorted from cheap to expensive |
| NUF | normalised utilisation factor: how much a plant ran compared with what it could have |
| Payback time (SPBT) | investment divided by yearly cash flow |
| Primary | technologies that bring energy into the system: extraction and import |
| Retrofit | turning one technology into another, for example insulating a house |
| Shedding | using less at expensive hours and not catching up later |
| UoA, UoC | unit of activity, unit of capacity |
| Undispatched | placeholder "plants" that stand for unmet electricity demand |
| VOLL | value of lost load: the price when electricity demand cannot be met |

Next: [2. Running the model](02-running-the-model.md)
