# 10. Known issues

Behaviour that differs from what you would expect, or that limits what you can conclude from the results. Found while writing this documentation
(December 2026) by reading the code and running it with the current database. **None of this has been fixed.** The code is documented as it is.

*Checked in a run* means that the effect was seen in the output of a run with `merged_2026-12-16_v76_steel.duckdb`. *From the code* means that it follows
from reading the code but wasn't tested separately.

| # | Issue | Affects | Status |
|---|---|---|---|
| 1 | [The ETS price is halved](#the-ets-price-is-halved) | every investment with ETS emissions | checked in a run |
| 2 | [Taxes lower the cost in dispatch](#taxes-lower-the-cost-in-dispatch) | order of power plants, electricity price | checked in a run |
| 3 | [Power investment tests that always pass](#power-investment-tests-that-always-pass) | power plant capacity | checked in a run |
| 4 | [Balances that do not close](#balances-that-do-not-close) | houses, hydrogen, gas, electricity | checked in a run |
| 5 | [Some non-CO2 measures are skipped](#some-non-co2-measures-are-skipped) | methane, nitrous oxide, F-gases | checked in a run |
| 6 | [Direct air capture is never built](#direct-air-capture-is-never-built) | negative emissions | checked in a run |
| 7 | [The first hour is empty](#the-first-hour-is-empty) | hourly results, cause of part of 3 | checked in a run |
| 8 | [Settings that do nothing](#settings-that-do-nothing) | how you run the model | checked in a run |
| 9 | [Smaller points](#smaller-points) | various | see there |

## The ETS price is halved

**What happens.** Investors see an ETS price of exactly half the input value:

| €/t | 2022 | 2025 | 2030 to 2050 |
|---|---|---|---|
| Input: cost of an allowance (`Emi02_01`) | 41.75 | 87.90 | 152.10 |
| Price that the model uses (`emission_prices`) | 20.88 | 43.95 | 76.05 |

**Why.** In the merged database, the technologies that account for emissions (`Emi02_01` to `Emi02_04`) have a maximum stock of 0. So they
never "run". [`post_prices`](../code/postprocess/post_prices.py#L4) divides their use by the total use, and adds a tiny number to both to avoid dividing by zero.
With no use at all, that becomes tiny ÷ (2 × tiny) = ½, and the cost is multiplied by it: see [`share_prod`](../code/postprocess/post_prices.py#L88).
The same happens in a native database in periods where this maximum is 0.

**Also:** because allowances are never used, their cost isn't in the *emissions* category of the system costs (0.02 to 0.5 B€). The *policy
cash flows* do include it, at the full price (2 to 5.5 B€).

**Possible fix.** Give these technologies a large enough maximum stock for IESA-Sim, or leave out the tiny number when total use is zero.

## Taxes lower the cost in dispatch

**What happens.** [`initialize_prices`](../code/initialize/initialize_prices.py#L53) *subtracts* taxes from the starting prices. Everywhere
else in the code, a tax is *added*. Dispatch uses the starting prices for emissions and for fuels with a yearly balance, so there a tax makes emitting cheaper.

| Price in dispatch, 2030 | Without tax | Tax | Used now | With the tax added |
|---|---|---|---|---|
| CO₂ in the ETS (€/t) | 152.1 | 50 | **102.1** | 202.1 |
| CO₂ outside the ETS (€/t) | 0 | 120 | **−120** | 120 |

For a gas plant (`PNL01_03`), the CO₂ cost in 2030 is 36 €/MWh instead of 72 €/MWh. Fuels are affected from 2035, when fuel taxes start: oil products start at −11 €/GJ in 2040.
Gas and electricity prices are replaced by calculated ones after the first round, so for them the effect is mostly gone.

The CO₂ price and tax that investors see are calculated separately and don't have this error. They do notice it indirectly, through the electricity price.

**Possible fix.** Change `-=` to `+=`, after checking that no other part relies on the current sign.

## Power investment tests that always pass

[The rules for power plants](04-investment.md#power-plants) have a gate (capture rate and utilisation) and a payback test. With the current data, two of the three
indicators don't work.

**The payback time is always 0 or undefined.** [`invest_power_technologies`](../code/invest/invest_power_technologies.py#L19) uses the stock of the *current* period, which at that moment still is 0.
So every plant passes the 10-year limit, and every plant with a cash flow gets the full score for cost. With the existing stock instead, most plant types with a positive cash flow would fail the test in 2035:

| 2035 | Payback used | Payback with existing stock |
|---|---|---|
| Onshore wind (`PNL01_14`) | 0 years | 35 years |
| Gas plant, CCGT (`PNL01_03`) | 0 years | more than 3000 years |
| Nuclear, Borssele (`PNL01_09`) | 0 years | 20 years |

**Utilisation is undefined for plants with a flat profile**, so for all thermal plants, nuclear and batteries. [`post_generator_indicators`](../code/postprocess/post_generator_indicators.py#L40) divides by the first hours
of the first profile. Because [the first hour is empty](#the-first-hour-is-empty), that is a division by zero. An undefined value counts as passed. For these
plants, only a capture rate of at least 0.7 matters.

**Result.** Nearly every plant type that ran can grow in every period, from 1 GW up to its build rate, no matter whether it pays off.

**Possible fix.** Use the stock of the previous period in the payback time, reject plants with a negative cash flow (a negative payback time also counts as "below 10 years"), use the technology's own profile for the utilisation, and fix the hour numbers. Then calibrate again,
because power plant investments will drop a lot.

## Balances that do not close

Not every demand is met. The model reports this in the log (`SUPPLYPRICE UNMET`) but doesn't correct it. The largest ones in the current run:

| Shortage | 2030 | 2035 | 2040 | 2045 | 2050 |
|---|---|---|---|---|---|
| Flats (thousand, of about 3,100) | 233 | 269 | 283 | 280 | 266 |
| Terraced houses (thousand, of about 3,600) | 224 | 267 | 283 | 279 | 263 |
| Hydrogen HD (PJ) | 95 | 226 | 223 | 133 | 1 |
| Electricity HV (PJ) | 2 | 5 | 142 | 108 | 33 |
| Naphtha (PJ) | 92 | 103 | 96 | – | – |
| Natural gas HD (PJ) | 17 | 123 | 10 | 12 | 50 |
| Natural gas LD (PJ) | 102 | – | 83 | 4 | 4 |

(A dash means that it isn't in the log.) So costs, energy use and emissions are too low for the demand in the scenario.

**Houses.** The number of terraced houses and flats never changes. The gap is filled with retrofits to better labels, and after that
[`invest_decommissioning`](../code/invest/invest_decommissioning.py#L4) removes the same number of old houses. The gap stays. Demand for new houses can only be met by *new* construction,
but the model doesn't tell the two apart. The space of services probably has the same problem.

**Networks.** [`disp_energy_balance`](../code/dispatch/disp_energy_balance.py#L8) runs once more after the last power and gas dispatch. Changes in use at that point aren't
passed on to the power plants and gas producers. That can explain part of the difference in HV and gas. It wasn't investigated further.

## Some non-CO2 measures are skipped

**What happens.** In [`invest_nerghg_technologies`](../code/invest/invest_nerghg_technologies.py#L9), investments are saved only *inside* the block for a remaining gap
([`if remaining_gap > 0`](../code/invest/invest_nerghg_technologies.py#L58)). If the choices of the agents already fill the whole gap, nothing is saved and nothing is built. The easiest cases are
therefore left out.

In 2030 this happened for 5 of the 13 activities: CO₂ in homes, methane in services, CO₂ in agriculture, and methane and nitrous oxide in transport. Together they are 1.1 of 21.6 Mt.

In addition, the last resort in the same function gives the remaining gap directly as stock, without dividing by `cap2act`.

**Possible fix.** Move the line that saves the investments out of the `if` block.

## Direct air capture is never built

[`invest_ccus_sufficiency`](../code/invest/invest_ccus_sufficiency.py#L32) keeps only gaps *below* zero, but [`invest_ccus_technologies`](../code/invest/invest_ccus_technologies.py#L26) invests only if the gap is *above* zero. So nothing
is ever built. The two direct air capture technologies (`Emi01_02`, `Emi01_03`) may have 2.5 to 10 units of stock from 2035 on, but stay at 0. A comment in the code already questions this line.

If you fix the sign, test well: the loop below it has never run, and `iT` is a number there while the code treats it as a list (`len(iT)`). It will stop with an error.

## The first hour is empty

A merged database numbers the hours 1 to 8760, but [`_load_profiles`](../code/read/mod0_load_duckdb.py#L198) looks for 0 to 8759. So all profiles are zero in the model's first hour, the
real last hour is dropped, and everything moves up by one hour.

- For most yearly totals, the effect is small (about 0.01%).
- In the first hour, demand and supply are zero, and the electricity price has no meaning (−2982 €/MWh in 2022 and 2025).
- The utilisation indicator breaks ([see above](#power-investment-tests-that-always-pass)).

Leave the first hour out of hourly analyses. A native database counts from 0 and doesn't have this problem.

**Possible fix.** In the loader, subtract the lowest hour number in the table.

## Settings that do nothing

- **`foresight` in the settings file has no effect**, and neither has any other option that [`settings_read`](../code/settings_read.py#L5) doesn't know. There is no warning. Use
  [another way](08-advanced-modes.md#how-to-switch-an-advanced-option-on).
- **`read_input: true` deletes the database** in `db_path` before it reads the workbook. See [the trap](02-running-the-model.md#the-read_input-trap).
- **`penalization` is 0**, so the scarcity surcharge does nothing. The log still says "was increased from 47.71 to 47.71".
- The workbook named in the current settings file, `IESA-Opt_v4.4.5 Policy + Agents.xlsx`, has the old sign for emissions. It isn't used while `read_input` is `false`.
  Change it before you set that to `true`.

## Smaller points

**Checked in a run**

- **Reported investments can be negative** when the maximum stock drops below what exists, for example for coal plants in 2035.
- **Capture rates of batteries** are meaningless (up to 10¹⁷). The model ignores them.
- **CO₂ transport and storage has a price of 0**, although storage costs 20 €/t. Capture looks cheaper to investors than it is.
- **Policies are zero in 2022**, because the policy tables have no row for that year.
- **`simmodel.duckdb`** loads without an error, but has the old sign for emissions (noted in [HOUSEHOLD_INVESTMENT_MODULE.md](../HOUSEHOLD_INVESTMENT_MODULE.md), section 5.3).

**From the code**

- **Emission targets** don't influence anything. They are only drawn in the graph.
- **Limits on grids and pipes** don't restrict flows in the period itself.
- **Smart charging and vehicle-to-grid** are only labels. The vehicles follow a fixed profile.
- **Foreign electricity prices** (`price_profiles`) are loaded but not used.
- **Buffer technologies** can't be chosen by agents. In the merged data, 24 technologies have this label, including houses with low labels and residential solar PV. That looks unintended.
- **Scarcity of primary energy** is always 0: [`disp_energy_scarcity`](../code/dispatch/disp_energy_scarcity.py#L4) reads the yearly use before [`mod3_dispatch`](../code/dispatch/mod3_dispatch.py#L9) stores it.
- **Driver technologies with a shedding guarantee** would get too much capacity, because [`invest_driver_technologies`](../code/invest/invest_driver_technologies.py#L4) divides by the guarantee twice. No driver
  technology has one at the moment.
- **Investment subsidies in the cash flows** assume periods of five years. 2022 to 2025 is three.
- **Workbook readers** stop at a [fixed number of rows](03-input-data.md#row-limits) and catch most errors, so a mistake can pass unnoticed.
- **`matplotlib`** is imported but isn't in `requirements.txt`.
- There are **no automatic tests**. See [how to compare two versions](09-code-map.md#check-that-a-change-did-only-what-i-wanted).

---

Fixed something? Remove it here, and update the page that describes the behaviour.
