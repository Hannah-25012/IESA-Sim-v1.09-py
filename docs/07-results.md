# 7. Results

- [What a run writes](#what-a-run-writes)
- [Which file do I need?](#which-file-do-i-need)
- [Query results with SQL](#query-results-with-sql)
- [How indicators are defined](#how-indicators-are-defined)
- [Tables in `simulation_excel.duckdb`](#tables-in-simulation_excelduckdb)
- [Reading results with care](#reading-results-with-care)

## What a run writes

[`mod5_results`](../code/write/mod5_results.py#L6) calculates the totals and writes graphs and Excel files.
[`save_excel_duckdb`](../code/write/mod6_save_duckdb.py#L513) and [`save_state_duckdb`](../code/write/mod6_save_duckdb.py#L118) write the databases.

```
output/
├── <scenario>_general.xlsx               all yearly results, one sheet per topic
├── <scenario>_power_prices_hourly.xlsx   8760 electricity prices per grid and period
├── <scenario>_gas_prices_hourly.xlsx     the same for gas and hydrogen networks
└── <scenario>/
    ├── graphs/                           interactive graphs, open in a browser
    │   ├── system_costs.html
    │   ├── system_emissions.html
    │   ├── sectoral_emissions.html
    │   ├── primary_energy.html
    │   └── policy_cashflows.html
    ├── simulation_excel.duckdb           all yearly results as tables (about 60 MB)
    ├── simulation_results.pkl            everything in memory at the end of the run (about 290 MB)
    └── simulation_state.duckdb           everything per hour (about 2.4 GB)
```

A new run with the same `scenario_name` overwrites all of these.

## Which file do I need?

| I want… | Use |
|---|---|
| a quick look | the graphs |
| numbers for a table or report | `<scenario>_general.xlsx` |
| to compare scenarios or make my own graphs | `simulation_excel.duckdb` |
| hourly use per technology | `simulation_state.duckdb`, table `technology_use_hourly` |
| the full model state in Python | `simulation_results.pkl` |

The sheets of `_general.xlsx`:

| Sheet | Contents |
|---|---|
| System_costs, System_emissions, sectoral_emissions, Policy_cashflows | totals per period |
| Configuration_Stock, Configuration_Use, Investments_bal | stock, use and new stock per technology |
| Sectoral_balance | energy use and production per sector |
| energy_prices, Emission_prices | average prices, in €/GJ and €/t |
| Technology_LCOPs, Technology_MCAs, Agents_Choices | why technologies were chosen |

## Query results with SQL

These examples run in Python from the root of the repository. They also work in any DuckDB client.

```python
import duckdb
con = duckdb.connect("output/Policy + Agents/simulation_excel.duckdb", read_only=True)
```

**Development of one group of technologies**

```python
print(con.execute("""
    SELECT t.name, s.period, s.stock, t.unit
    FROM technology_stock s JOIN technologies t ON t.id = s.tech_id
    WHERE t.activity_name = 'Buses' AND s.stock > 0
    ORDER BY t.name, s.period
""").df())
```

### Why was this technology chosen

Cost per part, share and new stock of each competitor:

```python
print(con.execute("""
    WITH cost AS (
        SELECT tech_id, period, SUM(value) AS lcop
        FROM technology_lcops GROUP BY tech_id, period),
    share AS (
        SELECT tech_id, period, SUM(value) AS chosen_share
        FROM technology_agent_choices GROUP BY tech_id, period)
    SELECT t.id, t.name, c.lcop, h.chosen_share, i.investment AS new_stock
    FROM technologies t
    JOIN cost  c ON c.tech_id = t.id AND c.period = 2030
    LEFT JOIN share h ON h.tech_id = t.id AND h.period = 2030
    LEFT JOIN technology_investments i ON i.tech_id = t.id AND i.period = 2030
    WHERE t.activity_name = 'Buses'
    ORDER BY c.lcop
""").df())
```

**Compare two scenarios**

```python
a = "output/Policy + Agents/simulation_excel.duckdb"
b = "output/My variant/simulation_excel.duckdb"
con = duckdb.connect()
con.execute(f"ATTACH '{a}' AS a (READ_ONLY); ATTACH '{b}' AS b (READ_ONLY)")
print(con.execute("""
    SELECT period, a.emissions_mton AS base, b.emissions_mton AS variant,
           b.emissions_mton - a.emissions_mton AS difference
    FROM a.system_emissions a JOIN b.system_emissions b USING (period)
    ORDER BY period
""").df())
```

## How indicators are defined

### System costs (B€ per year)

[`results_system_costs`](../code/write/results_system_costs.py#L4) makes these categories:

| Category | Contents |
|---|---|
| capital | annuity × **whole stock** × the investment cost **of that period**, including networks |
| fixed operational | fixed cost × stock, including networks |
| variable | variable cost × use, for everything not listed below. Includes the cost of unmet electricity demand |
| fuels | cost of extraction and import (`Primary`) |
| emissions | cost of technologies in category `Emission`, such as CO₂ storage |
| exporting revenues | exports × 1.5 × the crude oil price (negative = income) |

Capital values the whole system as if it had been bought at today's price. If a technology gets cheaper, the reported capital cost of what
already stands also drops. For what is really paid for investments made *since the start of the run*, use the table `capital_new_investment`.

The cost of unmet electricity demand is also given separately, in `voll_cost`.

Taxes and subsidies are not costs of the system. They are transfers, in *policy cash flows*.

### Emissions (Mt per year)

[`results_emissions`](../code/write/results_emissions.py#L4) counts `CO2 Air ETS` + `CO2 Air n-ETS`, as in the national statistics
(CBS and RIVM). Not included: international aviation and shipping, and carbon that leaves in products. Sectors have separate positive and
negative totals, so you can see how much is captured.

### Policy cash flows (B€ per year)

[`results_policy_cashflows`](../code/write/results_policy_cashflows.py#L4) gives ETS payments, taxes, feed-in and investment subsidies.

- ETS payments and taxes are negative: the system pays. Subsidies are positive: the system receives.
- Investment subsidies are spread over the lifetime at 5% interest, assuming periods of five years. The step from 2022 to 2025 is three.

## Tables in `simulation_excel.duckdb`

| Table | Columns beside the keys | Unit |
|---|---|---|
| `technologies`, `activities`, `periods` | descriptions | |
| `technology_stock` | `stock` | UoC |
| `technology_use` | `use` | UoA per year |
| `technology_investments` | `investment` | UoC in this period |
| `decommissions_after` | `decommissioning`: the retirement plan for `period`, as known after `after_period` | UoC |
| `infrastructure_stock`, `infrastructure_investments` | stock and new stock of networks | UoC |
| `technology_lcops` | `value`, per cost part (names in `lcop_categories`) | M€ per UoA |
| `technology_mca` | `value`: score from 0 to 1 (names in `mca_categories`) | |
| `technology_agent_choices` | `value`: share per agent type (names in `agent_types`) | |
| `generator_indicators` | `nuf`, `capture_rate`, `cash_flow` | –, –, M€ |
| `energy_prices`, `emission_prices` | `price`: yearly average | €/GJ, €/t |
| `energy_price_ranges` | `price` of the cheapest hours | €/GJ |
| `hourly_power_prices`, `hourly_gas_prices` | `price_eur_mwh` | €/MWh |
| `system_costs`, `capital_new_investment`, `new_build_cost`, `voll_cost`, `voll_cost_at_ceiling` | costs | B€ |
| `system_emissions`, `sectoral_emissions` | `emissions_mton`; `positive`, `negative` | Mt |
| `primary_energy` | `primary_pj` | PJ |
| `final_energy` | `final_pj` per sector and carrier | PJ |
| `sectoral_balance` | `consumption`, `production` | PJ |
| `policy_cashflows` | `cashflow_beur` | B€ |

`final_energy` follows the definitions of the Dutch energy balance as closely as possible. The rules are in
[`_final_energy_df`](../code/write/mod6_save_duckdb.py#L449).

## Reading results with care

1. **Check the log first** for `SUPPLYPRICE UNMET` and "Not enough capacity".
2. **Look at `voll_cost`.** If it isn't zero, there was unmet electricity demand, and the average electricity price is pushed up by hours at
   10,000 €/MWh. In the current results the average price on the low-voltage grid is 1,075 €/MWh in 2022 and 553 €/MWh in 2040. That says
   something about shortage in the model, not about a realistic bill. Use the median, or leave out the VOLL hours.
3. **`technology_investments` can be negative.** That happens when the maximum stock drops below what exists. It is a forced removal.
4. **Read [Known issues](10-known-issues.md)** before you draw conclusions about ETS prices, power plant investments, non-CO₂ measures or
   direct air capture.

Next: [8. Advanced modes](08-advanced-modes.md)
