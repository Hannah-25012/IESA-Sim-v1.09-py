# 3. Input data

- [Where data comes from](#where-data-comes-from)
- [The input database](#the-input-database)
- [The technologies table](#the-technologies-table)
- [Rules applied while loading](#rules-applied-while-loading)
- [The workbook](#the-workbook)
- [Model parameters](#model-parameters)
- [Check your data](#check-your-data)

## Where data comes from

The model always runs on a DuckDB database. That database is made in one of two ways:

```mermaid
flowchart LR
    X["Workbook<br/>input/*.xlsx"] -->|"read_input = true"| N["Native database"]
    X2["IESA-Sim data"] --> U["Merge tool<br/>(dbcompare-backend, another repository)"]
    O["IESA-Opt data"] --> U
    U --> M["Merged database"]
    N --> L["load_from_duckdb"]
    M --> L
```

| | Native database | Merged database |
|---|---|---|
| Example | `simmodel.duckdb` | `merged_2026-12-16_v76_steel.duckdb` (current) |
| Made by | [`mod0_read_data_save_duck`](../code/read/mod0_read_data_save_duck.py#L80) | the merge tool, outside this repository |
| Periods | 2020, 2025, … 2050 | 2022, 2025, 2030, … 2050 |
| Technologies | 550 | 401 |
| Driver volumes | columns `volumes_<year>` in `activities` | table `activity_volumes` |
| Hours are numbered | 0 to 8759 | 1 to 8760 ([this causes a problem](10-known-issues.md#the-first-hour-is-empty)) |
| Extra tables that the model uses | none | `use_min`/`use_max`, infrastructure limits, efficiency improvement, emission targets, `flex_capacity`, `feedstock_use` |

[`load_from_duckdb`](../code/read/mod0_load_duckdb.py#L679) recognises both layouts and opens the database read-only.

## The input database

| Table | Contents |
|---|---|
| `periods` | the years to solve |
| `activities`, `activity_volumes` | activities with type, resolution, energy label and agent profile; demand per period |
| `technologies` | one row per technology with everything that doesn't change over time ([below](#the-technologies-table)) |
| `technology_costs` | investment, fixed and variable cost per technology and period |
| `technology_stocks` | per technology and period: planned retirement (`dec_planned`), smallest and largest stock (`min`, `max`), and smallest and largest yearly use (`use_min`, `use_max`) |
| `energy_balance` | the recipes: technology, activity, coefficient |
| `activity_efficiency_improvement` | per period, the fraction by which a coefficient shrinks (merged only) |
| `retrofittings` | which technology can become which, and at what cost |
| `infrastructure`, `infrastructure_costs`, `infrastructure_stocks` | networks: capacity, cost, limits |
| `hourly_profiles` | shape of the year for each profile. The values of a profile add up to 1 |
| `price_profiles`, `interconnectors` | hourly foreign prices. Loaded, but not used in dispatch |
| `policy_taxes`, `policy_feedins`, `policy_subsidies` | policies per activity and period |
| `agent_profiles`, `agent_types`, `population`, `agent_criteria`, `criteria_weights` | who invests and what they value |
| `energy_types` | energy labels and their starting prices |
| `parameters` | [general settings](#model-parameters) |
| `node_emission_targets` | emission targets, only for the graph (merged only) |

A merged database has many more tables. They belong to IESA-Opt and are ignored here.

## The technologies table

| Column | Meaning |
|---|---|
| `id`, `name`, `unit` | for example `TRB01_04`, "ICE Vehicle Natural Gas - Bus", `[kvehicles]` |
| `category` | sets the role in the model ([below](#categories-that-change-behaviour)) |
| `sector`, `subsector` | used for grouping results. Some subsectors also change behaviour |
| `activity` | main activity |
| `cap2act` | largest yearly activity per unit of stock |
| `lifetime` | economic lifetime in years: for the annuity and for retirement |
| `wacc` | discount rate, used only if the activity has no agent profile |
| `stock_initial` | stock at the start |
| `stock_deploy`, `change_max` | largest new stock per period. `change_max` wins if the column has any values |
| `dispatch_type` | how it is operated ([Dispatch](05-dispatch.md)) |
| `hourly_profile` | shape over the year |
| `social_perception` | Negative, Neutral or Positive |
| `perceived_complexity` | High, Med or Low |
| `subsidy_subject`, `feedin_subject` | can it receive the investment subsidy / feed-in? |
| `shedding_capacity`, `shedding_limits`, `shedding_guarantee` | how much load can be dropped, and the share of the year's production that must be delivered |
| `flexibility_*` | batteries and load shifting: form, power, volume, range in days, losses, share that can't move |
| `buffer_*` | storage on gas networks |

### Categories that change behaviour

| `category` or `subsector` | Effect |
|---|---|
| `Primary` | extraction and import. Always available up to the maximum stock. Its variable cost counts as *fuel cost* |
| `XC Trade`, subsector `Transformer` | links between electricity grids or countries. Always available |
| `Exports` | exports. Primary technologies with "export" in their name are moved here while loading, by [`_reclassify_opt_export_technologies`](../code/read/mod0_load_duckdb.py#L269) |
| `Emission` | allowances, storage and reduction measures. Its variable cost counts as *emission cost* |
| subsector `Generation` | power plants in the merit order. Investment follows the [power rules](04-investment.md#power-plants) |
| subsector `Inland generation` | also in the merit order, but always available |
| subsector `Undispatched` | stands for unmet electricity demand, at the VOLL price |

## Rules applied while loading

Databases have gaps. How a gap is filled depends on the column. This matters: a blank cell is not always zero.

| Data | If a period is missing | Function |
|---|---|---|
| costs, maximum stock, driver volumes (merged) | copied from the nearest known period | [`_pivot_carry`](../code/read/mod0_load_duckdb.py#L31) |
| `use_min`, `use_max` | no limit | [`_pivot_nan`](../code/read/mod0_load_duckdb.py#L23) |
| minimum stock | no minimum | [`_load_technologies`](../code/read/mod0_load_duckdb.py#L370) |
| planned retirement, profiles, policies, recipes, agent tables | zero | [`_pivot`](../code/read/mod0_load_duckdb.py#L13) |

Because of the last row, taxes and subsidies are **zero in 2022**: the policy tables start with 2020 and 2025.

Further rules:

- In 2022 and 2025 the minimum stock is raised so that `use_min` can be reached.
- `energy_balance` may repeat a row for each period but the values must be equal. Otherwise loading stops with an error. Use
  `activity_efficiency_improvement` for coefficients that change over time. In period *p* the model uses
  `coefficient × (1 − improvement in p)`; see [`balances_for_period`](../code/period_balances.py#L27).
- The flexible power of batteries comes from `flex_capacity` if that table exists
  ([`_apply_opt_flex_shed_tables`](../code/read/mod0_load_duckdb.py#L316)).

## The workbook

Only these sheets are read:

| Sheet | Contents | Notes |
|---|---|---|
| Activities | activities and demand | |
| Technologies | all technology data | the blocks for planned retirement, minimum and maximum stock are found by position, right after "Current Installed Capacity" |
| EnergyBalance | recipes | technologies in rows, activities in columns |
| Retrofitting | allowed retrofits and cost | only rows where "Enabled" is 1 |
| Infrastructure | networks | |
| HourlyProfiles, PriceProfiles | shapes and foreign prices | |
| Agents, Policies, Parameters, Types | as in the tables above | Policies holds three blocks below each other, each found by the word "Units" in column B |

Other sheets, such as *IESA-Opt database*, *Data Sources* or *Feedstocks*, are ignored. Column headers must match the
names in [`Constants/Parameters.py`](../Constants/Parameters.py). If you rename a header in Excel, change it there too.

### Row limits

The readers stop after a fixed number of rows. Rows below the limit are lost **without a message**.

| Sheet | Rows read |
|---|---|
| Technologies | 793 |
| EnergyBalance | 550 |
| Retrofitting | 496 |
| Infrastructure | 15 |

The numbers are `nrows=` arguments in [`mod0_read_data_save_duck.py`](../code/read/mod0_read_data_save_duck.py).

## Model parameters

| Name in `parameters` | Current value | Used for |
|---|---|---|
| `SPBT_benchmark`, `SPBT_min` | 3 and 10 years | payback time that gets the full score, and the longest accepted |
| `CR_threshold`, `CR_min` | 1.1 and 0.7 | capture rate: good, and just acceptable |
| `NUF_threshold`, `NUF_min` | 0.7 and 0.05 | utilisation: good, and just acceptable |
| `voll` | 2777.78 €/GJ = 10,000 €/MWh | electricity price in a shortage |
| `min_spread` | 4.17 €/GJ = 15 €/MWh | smallest price difference for which a battery runs |
| `gas_premium` | 0.25 | how far gas prices swing between low and high demand |
| `penalization` | 0 | scarcity surcharge. At 0 it does nothing |
| `gov_dr` | 0.05 | interest rate for reporting investment subsidies |
| `exports_value` | 1.5 | value of exports as a multiple of the crude oil price. 0 = use the model's own prices |

In the workbook, `voll` and `min_spread` are given in €/MWh. The reader divides them by 3.6.

## Check your data

To see whether a file has the layout that the model needs:

```powershell
python -c "import sys; sys.path[:0]=['code/read','.']; from compat_check import check_sim_compatibility as c; print(c('merged_2026-12-16_v76_steel.duckdb'))"
```

This is [`check_sim_compatibility`](../code/read/compat_check.py#L222). It looks at tables and headers, not at values.

To look at everything the model knows about one technology:

```python
import duckdb

con = duckdb.connect("merged_2026-12-16_v76_steel.duckdb", read_only=True)
tech = "TRB01_04"
print(con.execute("SELECT * FROM technologies WHERE id = ?", [tech]).df().T)
print(con.execute("SELECT DISTINCT activity_name, value FROM energy_balance WHERE tech_id = ?", [tech]).df())
print(con.execute("SELECT * FROM technology_costs WHERE tech_id = ? ORDER BY period", [tech]).df())
print(con.execute("SELECT * FROM technology_stocks WHERE tech_id = ? ORDER BY period", [tech]).df())
```

Next: [4. Investment decisions](04-investment.md)
