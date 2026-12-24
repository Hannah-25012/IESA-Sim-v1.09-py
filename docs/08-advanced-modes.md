# 8. Advanced modes

- [How to switch an advanced option on](#how-to-switch-an-advanced-option-on)
- [Foresight](#foresight)
- [Frozen mix](#frozen-mix)
- [Without subsidies](#without-subsidies)
- [Debug dump](#debug-dump)
- [Working together with IESA-Opt](#working-together-with-iesa-opt)
- [Leg mode](#leg-mode)
- [Web API](#web-api)

## How to switch an advanced option on

The options on this page **don't work from the settings file**, because [`settings_read`](../code/settings_read.py#L5) doesn't pass them on.
There are two ways to use them: the [web API](#web-api), or a small script. Save this as, for example,
`run_advanced.py` in the root of the repository:

```python
import os, sys

root = os.path.dirname(os.path.abspath(__file__))
os.chdir(root)
sys.path[:0] = [root, os.path.join(root, "code")]

from main import main

if __name__ == "__main__":
    main({
        # the usual settings
        "input": "input/not_used_when_read_input_is_False.xlsx",
        "db_path": "merged_2026-12-16_v76_steel.duckdb",
        "read_input": False,
        "scenario_name": "Foresight test",
        "year_end": 2050,
        "save_output": True,
        "plot_price_duration": False,
        "iterations": {"power": 1, "balancing": 10, "dispatch": 2},
        # the advanced options
        "foresight": True,
        "save_state_duckdb": False,   # skips the 2.4 GB hourly database
    })
```

```powershell
python run_advanced.py
```

| Option | Default | Meaning |
|---|---|---|
| `foresight` | `False` | investors look at future prices |
| `foresight_passes` | `2` | how many times the whole horizon is run |
| `foresight_source` | `"sim"` | where future prices come from: `"sim"` or `"opt"` |
| `foresight_opt_db` | `None` | result database of IESA-Opt, for `"opt"` |
| `frozen_mix` | `False` | keep today's technology mix |
| `frozen_from` | `None` | freeze only after this year |
| `apply_subsidies` | `True` | `False` sets feed-in and investment subsidies to zero |
| `leg_mode` | `False` | the run continues an earlier one |
| `debug_dump` | `False` | save intermediate results of the investment step |
| `save_state_duckdb` | `True` | write `simulation_state.duckdb`. The web API uses `False` |

Two switches are environment variables, meant for tests: `IESA_WAIT_RULE=0` turns off the
[value of waiting](#foresight), and `IESA_DEMAND_RELAXATION` (default 1) damps demand changes between rounds of the power dispatch.

## Foresight

Normally an investor assumes that today's prices last forever. With foresight, the model runs the whole horizon several times.
In each next run, investors use the prices that came out of the run before.

```mermaid
flowchart LR
    A["Run 1<br/>no foresight"] -->|"prices 2022…2050"| B["Run 2<br/>investors use these"]
    B -->|"if passes > 2"| C["Run 3 …"]
```

What changes in the [LCOP](04-investment.md#step-2-what-does-each-technology-cost):

- Fuel, emission, fixed and variable cost, taxes and feed-ins become a weighted average over the lifetime of the technology. Years further
  away count less, according to the discount rate.
- The emission score uses average future emissions, if recipes improve over time.
- **Value of waiting.** If a technology will be cheaper in the next period, the saving that is missed by building now is added to its cost.

The investment in power plants doesn't use foresight. Nor does the result of run 2 match its own predicted prices exactly.
More passes can get it closer, but this isn't guaranteed.

Two passes take twice as long as a normal run. In a test with the current data, foresight led to *higher* emissions between 2030 and 2045
(2035: 82 instead of 71 Mt) and nearly the same in 2050. See [`main.py`](../code/main.py#L265) for how prices are handed over.

**With prices from IESA-Opt** (`foresight_source: "opt"`), one run is enough: investors get the prices from an IESA-Opt solution.
[`load_opt_price_reference`](../code/foresight_from_opt.py#L78) translates them, and removes the discounting that IESA-Opt puts in its prices.

## Frozen mix

A reference scenario where nothing changes: new capacity is divided according to the *existing* stock instead of by agents. Old
technology is replaced by the same technology, and growth follows the same mix. If an activity has no stock yet, the normal choice applies.
With `frozen_from: 2030`, the model runs normally up to and including 2030 and freezes after it.

## Without subsidies

`apply_subsidies: False` sets the feed-in and investment subsidies to zero, both in decisions and in results. Taxes stay. Compare with a normal run to
see what subsidies do.

## Debug dump

With `debug_dump: True`, the investment step saves its intermediate results per period in
`output/<scenario>/debug_invest_<year>.npz`: gaps, room to grow, costs, scores, and investments per module.

```python
import numpy as np
d = np.load("output/Foresight test/debug_invest_2030.npz")
print(d.files)
```

Arrays follow the order of technologies in the database (column `seq`). See [`_dump_invest_state`](../code/invest/mod2_invest.py#L174).

## Working together with IESA-Opt

IESA-Sim and IESA-Opt can solve parts of the same horizon in turn, on one merged database. [`handoff_tier1.py`](../code/handoff_tier1.py) makes the
database for the next part. It copies the merged database and puts the stock that the other model built in as the starting stock.
The original database never changes.

| From → to | Function | What it does |
|---|---|---|
| Sim → Opt | [`seed_from_sim`](../code/handoff_tier1.py#L141) | stock and retirement plan of Sim become the start for Opt |
| Opt → Sim | [`seed_from_opt`](../code/handoff_tier1.py#L332) | stock of Opt becomes the start for a Sim run of two periods. Optionally also its prices |
| Sim → Sim | [`seed_sim_from_sim`](../code/handoff_tier1.py#L485) | Sim continues on its own stock |

```mermaid
sequenceDiagram
    participant S as IESA-Sim
    participant H as handoff_tier1
    participant O as IESA-Opt
    S->>H: results up to 2030
    H->>O: merged database with Sim's stock in 2030
    O->>H: results from 2030
    H->>S: merged database with Opt's stock, next two periods
```

The seeded database also remembers when older stock was built and at what cost (table `fleet_vintage`), so that `capital_new_investment` stays
correct over the whole chain.

## Leg mode

A run that covers only part of the horizon is called a *leg*. By default, its first period is treated as the true start of the model: with starting prices,
and without power plant investments. In `leg_mode`, [`load_leg_carry`](../code/leg_carry.py#L31) loads prices and power plant indicators of the period before
it, so the leg behaves like one continuous run. It needs a database made by `seed_sim_from_sim(..., prev=<year>)` and stops with
an error if the information is missing.

## Web API

`app.py` offers the model as a web service. It is used by the project's web interface and also gives access to all options above.

**Start it** from the root (needs `pip install fastapi uvicorn` once):

```powershell
uvicorn app:app --port 8000
```

or with Docker:

```powershell
docker build -t iesa-sim .
```
```powershell
docker run -p 8000:8000 iesa-sim
```

Interactive documentation is at `http://localhost:8000/docs` while it runs. There is **no login**. Don't make it reachable from outside your own computer or
network without protection: anyone who can reach it can start runs and delete results.

**Run a scenario:**

```python
import json, time, urllib.request

def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request("http://localhost:8000" + path, data=data,
                                     headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request))

job = call("/run", {"input": {
    "scenario_name": "API test",
    "db_path": "merged_2026-12-16_v76_steel.duckdb",
    "read_input": False,            # the default is True, which deletes db_path first!
    "year_end": 2030,
}})["job_id"]

while (status := call(f"/run/{job}"))["status"] in ("pending", "running"):
    time.sleep(5)
print(status["status"], status["error"])
```

| Endpoint | What it does |
|---|---|
| `GET /health` | is the service running? |
| `POST /input`, `POST /input_db` | upload a workbook or a database |
| `POST /checkFile` | does this file have the right layout? |
| `POST /convert`, `GET /convert/{id}`, `…/download` | turn a workbook into a database |
| `POST /run`, `GET /run/{id}` | start a run, follow its status and log |
| `GET /run/{id}/download`, `…/graph/{name}` | results of a run |
| `GET /outputs`, `/outputs/{scenario}/results`, `…/download`, `…/download_excel_duckdb`, `…/graph/{name}` | saved results |
| `DELETE /outputs/{scenario}` | **deletes** saved results, including the Excel files |
| `POST /handoff/extract`, `/handoff/reverse`, `/handoff/sim_continue` | Sim → Opt, Opt → Sim, Sim → Sim |
| `GET /handoff/periods`, `/handoff/{token}/download` | periods in a database, download a seeded database |

Settings go inside `"input"`. They have the names of the settings file, plus the options in the table above. An unknown name gives error 400.
Defaults are in [`_DEFAULT_SETTINGS`](../app.py#L139). The status of runs is kept in memory only and is lost on a restart. The results stay on disk.

Next: [9. Code map](09-code-map.md)
