# 2. Running the model

- [Install](#install)
- [Choose a scenario: the settings file](#choose-a-scenario-the-settings-file)
- [Run](#run)
- [Reading the log](#reading-the-log)
- [Common tasks](#common-tasks)
- [Troubleshooting](#troubleshooting)

## Install

The [quick start](../README.md#quick-start) has the commands. In addition:

- **Python version.** Python 3.11 with pandas 2.1.2, numpy 1.26.4 and duckdb 1.4.5 is known to work, and was used to check
  this documentation. The Docker image uses Python 3.9. Avoid pandas 3: the versions in `requirements.txt` predate it.
- **`PYTHONPATH`** must contain the root of the repository, because the model imports the `Constants` folder from there.
  VS Code can read it from a file called `.env` in the root with one line: `PYTHONPATH=<path to the repository>`. Git ignores
  that file, so a fresh clone doesn't have it. In a terminal, set it in every new session:

  ```powershell
  $env:PYTHONPATH = (Get-Location).Path
  ```

- **Disk space.** One run writes about 2.8 GB with the current data. Most of it is `simulation_state.duckdb`.

## Choose a scenario: the settings file

A run is controlled by [settings/IESA_settings_v1.10.json](../settings/IESA_settings_v1.10.json). The version number
in the name is fixed in [`run_IESA_sim.py`](../code/run_IESA_sim.py#L13).

| Setting | Meaning | Example |
|---|---|---|
| `scenario_name` | name of the output folder. A run **overwrites** earlier output with the same name | `"Policy + Agents"` |
| `db_path` | input database, relative to the root | `"merged_….duckdb"` |
| `read_input` | `true`: first rebuild `db_path` from the workbook. `false`: use `db_path` as it is | `false` |
| `file_name` | workbook in `input/`. Only used when `read_input` is `true` | `"… .xlsx"` |
| `year_end` | last period to solve. Lower it for a quick test | `2050` |
| `save_output` | also write the result databases and the pickle file. Graphs and Excel files are always written | `true` |
| `plot_price_duration` | also make the price duration graph | `false` |
| `nIp` | rounds of the hourly power dispatch. Rounded up to an odd number between 3 and 21, so `1` means 3 | `1` |
| `nIb` | rounds of the yearly balance | `10` |
| `nId` | rounds of the whole dispatch: balance, power, gas | `2` |

[`settings_read`](../code/settings_read.py#L5) passes only these settings to the model. **Any other key in the file is silently
ignored**, including `foresight`, which is in the current file but does nothing. To use such options, see
[Advanced modes](08-advanced-modes.md#how-to-switch-an-advanced-option-on).

### The `read_input` trap

With `read_input: true`, [`mod0_read_data_save_duck`](../code/read/mod0_read_data_save_duck.py#L80) **deletes the file at `db_path`**
and builds a new one from the workbook. A merged database is not made from a workbook by this model, so it can't be
recreated that way.

| You want to… | `read_input` | `db_path` | `file_name` |
|---|---|---|---|
| run on a merged database | `false` | the merged database | not used |
| run after changing a workbook | `true` | a name of its own, e.g. `my_workbook.duckdb` | the workbook |
| run again on that workbook, unchanged | `false` | the same name | not used |

Windows doesn't distinguish capitals in file names: `SIMmodel.duckdb` and `simmodel.duckdb` are the same file.

Choose a workbook with "(emissions sign flipped…" in its name. The newest one, ending in "opt shedding logic,hydrCeil)",
was tested and works. The plain `IESA-Opt_v4.4.5 Policy + Agents.xlsx` has the old emission sign, and
`11.14 SSP_Ref.xlsx` has an older layout that stops with an error while reading the Parameters sheet.

## Run

```powershell
python code/run_IESA_sim.py
```

A full run to 2050 on the current data takes about two minutes. Writing `simulation_state.duckdb` afterwards takes a few
minutes more. Reading a workbook adds under a minute.

The same settings and database give the same results every time: there is no randomness in the model.

## Reading the log

The model prints what it is doing. To keep a copy:

```powershell
python code/run_IESA_sim.py | Tee-Object run.log
```

These lines matter most. None of them stops the run.

| Line contains | Meaning | What to do |
|---|---|---|
| `Not enough capacity to satisfy the demand for …` | investment could not close the gap for this carrier | check the maximum stock and build rate of its producers |
| `SUPPLYPRICE <year> <carrier>: consumed …, max supply …` | consumers want more than can be made. Low-value users are cut and the price rises | normal in moderation |
| `SUPPLYPRICE UNMET <year> <activity>: x of y` | this balance does **not** close at the end of the period | treat results for this activity with care |
| `there is not enough installed dispatchable capacity to meet the residual demand of …` | a gas or hydrogen network is short | as above |
| `there is an excess production of …` | more is produced than used in a gas network | check must-run producers |
| `… would need to grow to …, above its database ceiling` | a grid or pipe is too small. Its capacity is capped, but the flow is not reduced | compare the need with the ceiling |
| `Energy price of … was increased from … to …` | scarcity surcharge. The two numbers are equal in current data because the parameter is 0 | none |
| `There is no main technology for activity: …` | nothing can compete to supply this activity | normal for some emission activities |

With the current data you will see several `SUPPLYPRICE UNMET` lines, for example for hydrogen and gas networks in 2030 and
2035. See [Known issues](10-known-issues.md#balances-that-do-not-close).

While power is dispatched, a table shows the average price and load per electricity grid for each round. The numbers should
settle in the later rounds. The `resid=` value on the `CONV` line is the relative change in demand since the round before.

## Common tasks

**Quick test.** Set `year_end` to the second or third period and use a separate `scenario_name`.

**Compare two scenarios.** Give each its own `scenario_name`, then compare the tables in the two
`simulation_excel.duckdb` files. [Results](07-results.md#query-results-with-sql) has a ready-made query.

**Change one input.** Work on a copy of the database, so you can always go back:

```python
import duckdb, shutil

shutil.copy("merged_2026-12-16_v76_steel.duckdb", "my_variant.duckdb")
con = duckdb.connect("my_variant.duckdb")
con.execute("""
    UPDATE technology_costs SET investment = investment * 0.8
    WHERE tech_id = 'TRB01_06' AND period >= 2030   -- battery bus, 20% cheaper
""")
con.close()
```

Then set `db_path` to `my_variant.duckdb` and keep `read_input` at `false`.

## Troubleshooting

| Symptom | Cause | Solution |
|---|---|---|
| `No module named 'Constants'` | `PYTHONPATH` not set | [set it](#install) |
| `No module named 'matplotlib'` | missing from `requirements.txt` | `pip install matplotlib` |
| `No such file or directory: 'settings/…json'` | the settings file for this version is missing | check `version_number` in `run_IESA_sim.py` |
| Error while reading `Parameters` from a workbook | older workbook layout | use one of the workbooks named above |
| An odd result after reading a workbook, but no error | most sheet readers catch errors and only print them | search the log for `error` and `warning: skipping` |
| Can't write an `.xlsx` file (`Permission denied`) | the file is open in Excel | close it and run again |
| Database is locked, or can't be opened | another program has it open for writing | close that program or notebook |
| The run waits at `Press Enter to continue...` | the model found a negative investment | press Enter to go on, then look for the cause: this should not happen |
| All emissions are negative | a workbook with the old emission sign | use a "sign flipped" workbook |
| Some new rows in the workbook have no effect | the readers have [fixed row limits](03-input-data.md#row-limits) | raise the limit in the reader |

Next: [3. Input data](03-input-data.md)
