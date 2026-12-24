# 6. Prices and indicators

After dispatch, [`mod4_postprocessing`](../code/postprocess/mod4_postprocessing.py#L6) works out what everything cost and how well power
plants did. **The next period uses these numbers for its investment decisions.** That makes this small step important.

- [Three sets of prices](#three-sets-of-prices)
- [How prices are made](#how-prices-are-made)
- [Indicators for power plants](#indicators-for-power-plants)
- [Primary energy](#primary-energy)

## Three sets of prices

When you look for "the price of gas in 2030", make sure you have the right one:

| Prices | Made by | Used for |
|---|---|---|
| **Starting prices** | [`initialize_prices`](../code/initialize/initialize_prices.py#L4), from input costs | start of each dispatch. For carriers with a yearly balance they stay in use there |
| **Dispatch prices**, per hour | power and gas dispatch | merit order, batteries, hourly price files |
| **Final prices**, yearly average | [`post_prices`](../code/postprocess/post_prices.py#L4) | investments in the next period, `energy_prices` in the results |

For electricity and the gas networks, the final prices are the averages of the dispatch prices.

## How prices are made

[`post_prices`](../code/postprocess/post_prices.py#L4) calculates the price of all other carriers and of emissions, from what their producers paid:

> cost of a producer = variable cost + fuel + emissions − feed-in + fuel tax

Each cost is per unit of the main product. A carrier's price is the average over its producers, weighted by how much they produced.
As the price of one carrier depends on the price of another, this is repeated five times.

Good to know:

- **Investments are not in these prices.** They only contain the cost of running. A carrier from a plant that is expensive to build but
  cheap to run gets a low price.
- **Scarcity.** If the [supply limit](05-dispatch.md#when-there-is-not-enough) has set a price, the final price is at least that high.
- **Surcharge.** Another scarcity surcharge exists, controlled by the parameter `penalization`. It is 0 in the current
  data, so it has no effect.
- **Emissions.** The price of an emission category is the cost of the technology that accounts for it, for example an ETS allowance.
  Emission *taxes* are not included. They are charged directly in the [LCOP](04-investment.md#step-2-what-does-each-technology-cost), to avoid counting them twice.
- **The price of ETS emissions is half of what the input says.** See [Known issues](10-known-issues.md#the-ets-price-is-halved).
- **CO₂ transport and storage** has a price of 0. It has a daily resolution, and no step calculates a price for daily emission activities.

**Price ranges.** For each carrier, the model also stores the average price of the cheapest 5%, 10%, 15% … 100% of the hours. Flexible technologies use
these to estimate what they will pay.

## Indicators for power plants

[`post_generator_indicators`](../code/postprocess/post_generator_indicators.py#L4) calculates three numbers per technology:

| Indicator | Meaning | Example |
|---|---|---|
| **Utilisation** (NUF) | actual use ÷ possible use, given the weather | 0.9: 10% was curtailed |
| **Capture rate** (CR) | average price the plant received ÷ average price of the year | below 1 for solar: it produces when power is cheap |
| **Cash flow** | income minus fuel and CO₂, in M€ per year | used for the payback time |

Undefined values (`NaN`, `NULL` in the database) appear if a plant didn't run. With the current data, NUF is also undefined for
*every* plant with a flat profile: see [Known issues](10-known-issues.md#power-investment-tests-that-always-pass).

The capture rate of batteries has no meaning and can be extremely large, because their yearly net use is about zero. The model doesn't use it.

## Primary energy

[`post_primary_energy`](../code/postprocess/post_primary_energy.py#L4) adds up the energy that enters the system, per energy label:

- extraction and import, minus export
- plus net import of electricity
- minus fuel for international aviation and shipping, which statistics don't count as national use
- surpluses are booked as export. Shortages of other carriers than electricity are added to primary energy

Next: [7. Results](07-results.md)
