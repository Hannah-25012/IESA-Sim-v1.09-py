# 9. Code map

For anyone who wants to find or change something in the code.

- [Folders](#folders)
- [How the code runs](#how-the-code-runs)
- [Data structures](#data-structures)
- [File by file](#file-by-file)
- [How do I…](#how-do-i)
- [Things to know before you change code](#things-to-know-before-you-change-code)

## Folders

```
IESA-Sim/
├── app.py                 web API
├── code/
│   ├── run_IESA_sim.py    start here: reads settings, calls main
│   ├── main.py            the period loop
│   ├── read/              workbook → database → memory
│   ├── initialize/        dimensions, annuities, starting prices, empty arrays
│   ├── invest/            step 1: what gets built
│   ├── dispatch/          step 2: how it is used
│   ├── postprocess/       step 3: prices and indicators
│   └── write/             totals, graphs, Excel, databases
├── Constants/             header texts of the workbook
├── input/                 workbooks
├── settings/              settings files
└── output/                results
```

File names tell you which step they belong to: `invest_…`, `disp_…`, `post_…`, `results_…`, `graph_…`, `write_…`. The files `mod0` to `mod6` are the
steps themselves. They call the others.

## How the code runs

```mermaid
flowchart TD
    R["run_IESA_sim.py"] --> SR["settings_read"]
    R --> M["main"]
    M --> M0["mod0: read and load"]
    M --> M1["mod1_initialize, link_entities"]
    M --> L{"for each period"}
    L --> P["apply_period_balances"]
    P --> M2["mod2_invest"]
    M2 --> M3["mod3_dispatch"]
    M3 --> M4["mod4_postprocessing"]
    M4 --> L
    L -->|"done"| M5["mod5_results"]
    M5 --> M6["mod6: save databases"]
```

`main` adds the subfolders of `code/` to Python's search path. That is why every file imports others by name only, for example
`from mod2_invest import mod2_invest`.

## Data structures

[`run_pass`](../code/main.py#L126) passes a few large objects to every step. Most are a [`Struct`](../code/datastructures.py#L6): a simple container with named
fields.

| Object | Contains |
|---|---|
| `dimensions` | sizes: `nTb` technologies, `nA` activities, `nP` periods, `nH` hours, … |
| `parameters` | [general settings](03-input-data.md#model-parameters) |
| `activities` | names, types, demand (`volumes`), and prices |
| `technologies` | `balancers` (all normal technologies) and `infra` (networks) |
| `profiles` | hourly shapes and foreign prices |
| `agents`, `policies`, `types` | as in the input |
| `results` | totals per period |

The most used arrays. Almost all have technologies in rows and periods in columns:

| Array | Shape | Meaning |
|---|---|---|
| `technologies.balancers.activity_balances` | technology × activity | the recipes, valid for the period being solved |
| `….stocks.evolution` | technology × period | stock |
| `….stocks.min`, `.max` | technology × period | limits |
| `….investments`, `….decommissionings` | technology × period | new stock, and planned and actual retirement |
| `….use.yearly` | technology × period | use |
| `….use.hourly` | hour × technology × period | use per hour |
| `….costs.investments`, `.foms`, `.voms` | technology × period | costs |
| `….lcops.values`, `.matrix` | technology (× part) × period | LCOP |
| `….mca.matrix` | technology × criterion × period | scores |
| `….choices_agent` | technology × agent type × period | choices |
| `….generators.NUF`, `.CR`, `.CF` | technology × period | power plant indicators |
| `activities.prices.hourly` | hour × activity × period | dispatch prices |
| `activities.energies.prices.yearly` | energy activity × period | final prices |

Letters in index names: `iP` period, `iTb` technology, `iA` activity, `iAe` *energy* activity, `iAk` *electricity* grid, `iH` hour. An `iAe` is **not** an `iA`:
it counts only the energy activities. [`Activity`](../code/entities.py#L18) has the translation: `idx`, `energy_idx`, `elec_idx`, `emission_idx`.

**Objects.** Besides the arrays, `activities.entities` and `technologies.balancers.entities` are lists of objects that know each other, made by
[`link_entities`](../code/entities.py#L168). For example, `tech.activity` is the main activity of a technology and `activity.technologies` lists its suppliers. Their
data are *views* on the same arrays, so a change in one is a change in the other.

## File by file

### Read and initialise

| File | What it does |
|---|---|
| [`mod0_read_data_save_duck`](../code/read/mod0_read_data_save_duck.py#L80) | workbook → database |
| [`load_from_duckdb`](../code/read/mod0_load_duckdb.py#L679) | database → memory |
| [`check_sim_compatibility`](../code/read/compat_check.py#L222) | checks the layout of a workbook or database |
| [`combine_input.py`](../code/read/combine_input.py) | compares the sheets of two workbooks (`IESA_settings_v.combine.json`) |
| [`mod1_initialize`](../code/initialize/mod1_initialize.py#L6) | sizes, annuities, starting prices, empty arrays |
| [`initialize_prices`](../code/initialize/initialize_prices.py#L4) | starting prices for dispatch |
| [`apply_period_balances`](../code/period_balances.py#L34) | recipes that improve over time |

### Invest

| File | What it does |
|---|---|
| [`mod2_invest`](../code/invest/mod2_invest.py#L18) | runs the steps in order |
| [`invest_retrofit_potential`](../code/invest/invest_retrofit_potential.py#L4) | what can be retrofitted, and at what cost |
| [`invest_investment_potential`](../code/invest/invest_investment_potential.py#L16) | room to grow |
| [`invest_drivers_sufficiency`](../code/invest/invest_drivers_sufficiency.py#L3), [`invest_energy_sufficiency`](../code/invest/invest_energy_sufficiency.py#L4), [`invest_nerghg_sufficiency`](../code/invest/invest_nerghg_sufficiency.py#L4), [`invest_ccus_sufficiency`](../code/invest/invest_ccus_sufficiency.py#L4) | gaps |
| [`invest_tech_LCOPs`](../code/invest/invest_tech_LCOPs.py#L6) | cost per unit |
| [`invest_multicriteria_performance`](../code/invest/invest_multicriteria_performance.py#L5) | scores |
| [`invest_tech_choices_per_act`](../code/invest/invest_tech_choices_per_act.py#L4) | choice per agent type |
| [`invest_driver_technologies`](../code/invest/invest_driver_technologies.py#L4), [`invest_energy_technologies`](../code/invest/invest_energy_technologies.py#L48), [`invest_nerghg_technologies`](../code/invest/invest_nerghg_technologies.py#L9), [`invest_ccus_technologies`](../code/invest/invest_ccus_technologies.py#L5) | from choice to capacity |
| [`invest_power_technologies`](../code/invest/invest_power_technologies.py#L4) | power plants |
| [`invest_techstock_check`](../code/invest/invest_techstock_check.py#L6), [`invest_techstocks_def`](../code/invest/invest_techstocks_def.py#L4) | limits |
| [`invest_decommissioning`](../code/invest/invest_decommissioning.py#L4) | retirement plan |

### Dispatch

| File | What it does |
|---|---|
| [`mod3_dispatch`](../code/dispatch/mod3_dispatch.py#L9) | runs the rounds |
| [`disp_energy_balance`](../code/dispatch/disp_energy_balance.py#L8) | yearly balance |
| [`disp_supply_limit`](../code/dispatch/disp_supply_limit.py#L11) | cuts and scarcity prices |
| [`disp_energy_intrayearly`](../code/dispatch/disp_energy_intrayearly.py#L7) | calls power, then gas |
| [`disp_power`](../code/dispatch/disp_power.py#L27) | rounds of the power dispatch |
| [`disp_initialize_power`](../code/dispatch/disp_initialize_power.py#L29) | collects its input |
| [`disp_power_generators`](../code/dispatch/disp_power_generators.py#L4) | merit order and price |
| [`disp_power_shedding`](../code/dispatch/disp_power_shedding.py#L4), [`disp_power_loadshifting`](../code/dispatch/disp_power_loadshifting.py#L5), [`disp_power_batteries`](../code/dispatch/disp_power_batteries.py#L4), [`disp_power_interconnectors`](../code/dispatch/disp_power_interconnectors.py#L33) | flexibility |
| [`disp_gas`](../code/dispatch/disp_gas.py#L4) | gas and hydrogen networks |
| [`disp_infrastructure`](../code/dispatch/disp_infrastructure.py#L4) | size of networks |
| [`disp_energy_scarcity`](../code/dispatch/disp_energy_scarcity.py#L4) | records use of primary energy above capacity |

### Post-process and write

| File | What it does |
|---|---|
| [`mod4_postprocessing`](../code/postprocess/mod4_postprocessing.py#L6) | calls the three below |
| [`post_generator_indicators`](../code/postprocess/post_generator_indicators.py#L4), [`post_prices`](../code/postprocess/post_prices.py#L4), [`post_primary_energy`](../code/postprocess/post_primary_energy.py#L4) | indicators, prices, primary energy |
| [`mod5_results`](../code/write/mod5_results.py#L6) | calls the calculations, graphs and Excel files |
| [`results_process`](../code/write/results_process.py#L7) | calls [`results_system_costs`](../code/write/results_system_costs.py#L4), [`results_emissions`](../code/write/results_emissions.py#L4) and [`results_policy_cashflows`](../code/write/results_policy_cashflows.py#L4) |
| [`results_graph`](../code/write/results_graph.py#L11) | calls `graph_*.py`, one file per graph |
| [`results_write`](../code/write/results_write.py#L19) | calls `write_*.py`, one file per sheet |
| [`save_excel_duckdb`](../code/write/mod6_save_duckdb.py#L513), [`save_state_duckdb`](../code/write/mod6_save_duckdb.py#L118) | result databases |

### Coupling and web

| File | What it does |
|---|---|
| [`load_opt_price_reference`](../code/foresight_from_opt.py#L78) | future prices from IESA-Opt |
| [`seed_from_sim`](../code/handoff_tier1.py#L141) and others | database for the next leg |
| [`load_leg_carry`](../code/leg_carry.py#L31) | state of the previous leg |
| `app.py` | [web API](08-advanced-modes.md#web-api) |

### Not used by the model

`code/read/mod0_read_data.py` (the older reader), `code/dispatch/disp_energy_balance_round.py`, `code/data.pkl`. `code/model_discrepancies_notes.txt` has notes
from the translation from MATLAB.

## How do I…

### …add a technology

In a workbook:

1. *Technologies*: add a row. Fill in at least the ID, category, sector, sub-sector, main activity, name, unit, `cap2act`, lifetime, costs, hourly
   profile, dispatch type, social perception, complexity, and the current, minimum and maximum stock.
2. *EnergyBalance*: add a row with the same ID. Put 1 under the main activity, negative numbers for what it uses, and a positive number for what it emits.
3. *Retrofitting*: only if it can replace another technology without building new.
4. Check that you stay under the [row limits](03-input-data.md#row-limits).
5. Run with `read_input: true` and a `db_path` of its own.

In a database, add rows to `technologies`, `technology_costs`, `technology_stocks` and `energy_balance`.

The two most common mistakes are a maximum stock of 0, and a unit that doesn't fit the costs (M€ per *unit of stock*).

### …add a policy

Add a row for the activity to `policy_taxes`, `policy_feedins` or `policy_subsidies`, for every period. For subsidies and feed-ins, also set
`subsidy_subject` or `feedin_subject` for the technologies that qualify. No code is needed.

### …add a setting

1. Add it to the settings file.
2. Pass it on in [`settings_read`](../code/settings_read.py#L5).
3. Read it in [`main`](../code/main.py#L31) with `settings.get("name", default)`, so that old files keep working.
4. For the web API: add it to [`_DEFAULT_SETTINGS`](../app.py#L139) and [`_build_settings`](../app.py#L248).

### …add a result

1. Calculate it in a `results_*.py` file and store it in `results`. If it uses the recipes, let
   [`replay_per_period`](../code/period_balances.py#L41) call it, so that each period uses its own recipes. [`results_process`](../code/write/results_process.py#L7) has examples.
2. Save it as a table in [`save_excel_duckdb`](../code/write/mod6_save_duckdb.py#L513).
3. Optional: a sheet through [`results_write`](../code/write/results_write.py#L19) or a graph through [`results_graph`](../code/write/results_graph.py#L11).

### …change how agents choose

- Other weights or population shares: change the *Agents* sheet or the tables `criteria_weights` and `population`. No code is needed.
- Another rule: replace [`invest_tech_choices_per_act`](../code/invest/invest_tech_choices_per_act.py#L4). It must return `tech_choices`, the share per
  technology, adding up to 1 per activity. The rest of the model doesn't need to know how it was made.
  [HOUSEHOLD_INVESTMENT_MODULE.md](../HOUSEHOLD_INVESTMENT_MODULE.md) has a plan for such a module for households. It isn't implemented yet.

### …check that a change did only what I wanted

There are no automatic tests. Because the model has no randomness, a comparison works well:

1. Run the old code and the new code on the same database, with two different scenario names.
2. Compare all tables:

```python
import duckdb
import numpy as np

a, b = (duckdb.connect(f"output/{s}/simulation_excel.duckdb", read_only=True) for s in ("Before", "After"))
for (table,) in a.execute("SHOW TABLES").fetchall():
    x, y = (c.execute(f'SELECT * FROM "{table}" ORDER BY ALL').df() for c in (a, b))
    if x.shape != y.shape:
        print(f"{table}: different size {x.shape} {y.shape}")
        continue
    numbers = x.select_dtypes("number").columns
    biggest = np.nanmax(np.abs(x[numbers].fillna(0).to_numpy() - y[numbers].fillna(0).to_numpy()), initial=0)
    if biggest > 1e-9:
        print(f"{table}: largest difference {biggest:.4g}")
```

No output means that the results are the same.

## Things to know before you change code

- **The recipes change every period, in place.** After the loop, `activity_balances` holds the last period. Use [`balances_for_period`](../code/period_balances.py#L27) if
  you need a specific one.
- **Signs of emissions are turned around in some places.** Prices and the merit order expect the opposite sign from the data, so the code there first makes a
  copy with the sign flipped. Look for `coord_emission_act`.
- **IDs in the code.** A few technologies and activities are named in the code, for example `Gas01_01`, `Gas01_04`, `PNL01_01`, `PNL01_09`, `PNL01_12` and
  `Electricity NL - HV`. If you rename them in the data, the special rule silently stops working.
- **Shared arrays.** Functions often change their input. Make a copy before you modify something you only wanted to read.
- **Long comments** in the code explain *why* something was done, often with the numbers that led to it. Read them before you undo something.

Next: [10. Known issues](10-known-issues.md)
