# IESA-Sim

IESA-Sim simulates how the Dutch energy system develops from today to 2050. You give it the demand for
goods and services (homes to heat, kilometres to drive, steel to make), a catalogue of technologies, prices and
policies. It then works out, period by period, **which technologies get built, how they are used, and what
that means for costs, energy flows, prices and emissions**.

It is a *simulation*, not an optimisation. Decisions are made one period at a time by groups of investors
who weigh cost, emissions, complexity and social attitude. The result shows how the system could plausibly
develop under those behaviours, not the cheapest possible system. Its sister model, IESA-Opt, does the
cost optimisation. The two can share a database and hand results to each other.

## Quick start

You need Python 3.11 and an input database (`.duckdb`) or an input workbook (`.xlsx`, in `input/`). Run these
in PowerShell, from the root of the repository.

1. Create an environment (once). `matplotlib` is needed but not listed in `requirements.txt`.

   ```powershell
   conda create -n iesa-sim python=3.11
   ```
   ```powershell
   conda activate iesa-sim
   ```
   ```powershell
   pip install -r requirements.txt matplotlib
   ```

2. Tell Python where the repository is. Without this the run stops with `No module named 'Constants'`.

   ```powershell
   $env:PYTHONPATH = (Get-Location).Path
   ```

3. Check [settings/IESA_settings_v1.10.json](settings/IESA_settings_v1.10.json), then run:

   ```powershell
   python code/run_IESA_sim.py
   ```

The results appear in `output/<scenario_name>/` and in three Excel files next to that folder. Open
`output/<scenario_name>/graphs/system_emissions.html` for a first look.

> **Before you set `read_input` to `true`:** the model then *deletes* the file named in `db_path` and
> rebuilds it from the workbook. If `db_path` points to a merged database, that database is lost.
> See [Running the model](docs/02-running-the-model.md#the-read_input-trap).

## Where to read what

| I want to… | Read |
|---|---|
| understand the ideas and vocabulary | [1. Concepts](docs/01-concepts.md) |
| run a scenario or fix a failed run | [2. Running the model](docs/02-running-the-model.md) |
| change or understand input data | [3. Input data](docs/03-input-data.md) |
| know why a technology was (not) built | [4. Investment decisions](docs/04-investment.md) |
| know how supply meets demand in a year | [5. Dispatch](docs/05-dispatch.md) |
| know where prices come from | [6. Prices and indicators](docs/06-prices-and-indicators.md) |
| read, query or interpret outputs | [7. Results](docs/07-results.md) |
| use foresight, a frozen mix, IESA-Opt or the web API | [8. Advanced modes](docs/08-advanced-modes.md) |
| find or change something in the code | [9. Code map](docs/09-code-map.md) |
| know what to be careful with | [10. Known issues](docs/10-known-issues.md) |

New here? Read 1, then run the model with 2, then read the worked example in
[4](docs/04-investment.md#worked-example-buses-in-2030). **Before you publish or compare results, read 10.**

## The model in one picture

```mermaid
flowchart TD
    A["Input workbook (.xlsx)"] -->|"read_input = true"| B["Input database (.duckdb)"]
    M["Merged database<br/>(shared with IESA-Opt)"] --> C
    B --> C["Load and initialise"]
    C --> D["1. Invest<br/>which technologies are built or retired?"]
    D --> E["2. Dispatch<br/>how is everything used, hour by hour?"]
    E --> F["3. Prices and indicators<br/>what did each energy carrier cost?"]
    F -->|"next period uses these prices"| D
    F -->|"after the last period"| G["Results: costs, emissions, graphs, Excel, DuckDB"]
```

The loop lives in [`main`](code/main.py#L31) (`code/main.py`). Each step has one module that calls the
rest: [`mod2_invest`](code/invest/mod2_invest.py#L18), [`mod3_dispatch`](code/dispatch/mod3_dispatch.py#L9),
[`mod4_postprocessing`](code/postprocess/mod4_postprocessing.py#L6) and [`mod5_results`](code/write/mod5_results.py#L6).

## About these pages

- They describe branch `ioana`, as of December 2026. Numbers quoted as "current data" come from
  `merged_2026-12-16_v76_steel.duckdb`, the database in the current settings file.
- Code links go to a line number and name the function. If the code has moved, search for the name.
- When you change how the model behaves, change the page that describes it in the same commit.
