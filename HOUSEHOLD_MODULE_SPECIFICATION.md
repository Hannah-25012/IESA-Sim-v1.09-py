# Household investment module: specification and steps

Branch `ioana-hh-decisions` · started 29 December 2026 · **status: specification confirmed, nothing implemented**

This file builds on the plan of 18 December ([HOUSEHOLD_INVESTMENT_MODULE.md](HOUSEHOLD_INVESTMENT_MODULE.md)). Where the two differ, this file counts.
Codes such as **H1** refer to [docs/12-household-issues.md](docs/12-household-issues.md).

**How we work**

- One step at a time. A step starts only after Hannah has confirmed the previous one.
- After a step is built, Hannah reviews it. Only then is its box ticked: `[x]`.
- Nothing is changed or decided without asking first. Proposals are marked **Proposal**, open points **O1**, **O2**, …
- Existing files change as little as possible, and with the original module selected, results must stay identical.

**Contents:** [Decisions](#decisions-so-far) · [Open questions](#open-questions) · [Part 1: overall model](#part-1-overall-model-and-code-changes) ·
[Part 2: technology decisions](#part-2-technology-decisions) · [Flagged](#inconsistencies-and-risks) · [Steps](#steps) · [Tentative steps](#tentative-steps-only-if-you-change-your-mind)

---

## Decisions so far

| # | Topic | Decision (Hannah, 29 December) |
|---|---|---|
| D1 | How many households invest | **The agents decide**, not the model's shortage. This replaces the 18 December plan and avoids H1 |
| D2 | Database | Start in 2022 with the calibrated data for 2022 and 2025, as in the merged database. Add or change data **only where this module needs it** |
| D3 | Starting ownership | The 100 agents are matched to the model's starting stock |
| D4 | Power plants | Keep the existing logic for now, see [tentative step T1](#tentative-steps-only-if-you-change-your-mind) |
| D5 | First decision year | Transitions start with 2025 → 2030. 2022 and 2025 follow the calibrated data |
| D6 | Time step | Simulate every year within a period, see T2 |
| D7 | Dwelling regressions (PV, heating, labels) | Estimated on **home owners only**. Rental homes need a separate rule |
| D8 | Fully electric heating in label C-G homes | Add an all-electric heat pump for C-G homes to the copied database |
| D9 | Limits | Keep the current model logic: the maximum stock in the database is binding. The build rate per period does **not** limit agents, because the regression already sets the speed |
| D10 | Technology within a group | Fixed shares (placeholders), see T3 |
| D11 | Neighbourhood effect, labels | Share of dwellings with a **better label than the agent's own**. For a GFE home: the share with DC or better |
| D12 | Neighbourhood effect, cars | Share of (H)EVs among all **cars** in the neighbourhood |
| D13 | Unit of the car regression | A household that owns a car. With several cars: the car with the most km in that year |
| D14 | Second cars | They follow the main car: the agents' shares apply to all cars in the model (assumption, see 2.4) |
| D15 | District heating | One fixed percentage of household heat, outside the agents. Placeholder: 6% |
| D16 | Newly built homes | Always in the A range: label A or A+ (split: see O12) |
| D17 | Start of "purely financial" for all other actors | From 2030. In 2022 and 2025 the original choice logic runs for everyone, in both options |

Kept from the 18 December plan: random draws with a seed that can be set; only *household* hydrogen technologies are excluded; "Consumers" are called "households" only inside
the new module; `TRC01_07` is the hybrid EV; 41% of homes are rented; 27% of households have no car; the neighbourhood effect is a continuous share from 0 to 1.

## Open questions

O1 to O5 were answered on 29 December and are now D9 and D14 to D17. Nothing is open that blocks Step 1.

**Needed later, before the step in brackets**

| # | Question | Proposal |
|---|---|---|
| O6 | Rental homes (Step 9): how does the landlord decide? | Heating and labels: cheapest option by LCOP at end of life, so a yearly chance of 1/12 and 1/40. PV: no change unless you want a rule. The cost data have flaws (H3, H4, H8, H11) |
| O7 | Which category is the **reference** of each variable, e.g. `Inc_low`? The agents file has a column for every category, but a regression leaves one out (Step 6) | From your regression output |
| O8 | **Payback rate** (Step 6): in years, or as a rate? Is a higher value better or worse for adoption? Which value should the placeholder have? | Years, one fixed value per transition |
| O9 | Neighbourhood effect for **heating** and **PV** (Step 5) | Heating: hybrid + fully electric. PV: owners. Both as share of all homes in the postcode type, rented ones included |
| O10 | Do agents stay the same until 2050? Age, income and household size would not change over 25 years (Step 5) | Yes, only ownership changes. Noted as a limitation |
| O11 | Test values for the **coefficients** (Step 6). With all coefficients at 0, every yes/no transition gets a probability of 50% per year | Intercepts of about −3.5 (3% per year), all others 0, clearly marked as placeholders |
| O12 | New homes (Step 9): how are they split between A and A+? | A fixed share as placeholder, 100% A+ until you have a figure |
| O13 | **Starting ages** (before Step 5): each agent's car and heating system needs an age, or a yearly chance of reaching end of life. The agents file has neither | A yearly chance of 1 ÷ lifetime, with the lifetime from the database. No ages are needed then |
| O14 | **Meaning of the regression probability** for cars and heating (before Step 5): the chance that a household switches in a given year, or the chance that it chooses e.g. an EV *when it replaces its car*? | From your regression. See the note below |

> **Note on O13 and O14: must be resolved before Step 5.** Heating and cars are only replaced at end of life (1.3), but 1.8 still lets every agent decide about them every year. These two don't fit together yet.
> If the regression gives a *yearly* chance, it already includes how often people replace their car or heating. An end-of-life rule on top would count that twice and make adoption much too slow.
> If it gives the chance *at replacement*, the end-of-life rule is needed, and 1.8 has to change.

---

## Part 1: Overall model and code changes

### 1.1 Choosing the module

New keys in the settings file:

```json
"investment_module": "original",
"hhs_option": 2,
"hhs_seed": 1
```

`investment_module` is `"original"` or `"households"`. If the key is missing, the original module runs. `hhs_option` is 1 or 2. If it is missing while `"households"` is selected, the
model shows both options and asks.

| | Option 1: financial | Option 2: households + financial |
|---|---|---|
| Companies and farmers | lowest LCOP | lowest LCOP |
| Households: cars, heating, labels, residential PV | lowest LCOP (PV: see D4) | **regression per agent** |
| Households: motorcycles, electricity demand | lowest LCOP | lowest LCOP |
| Power plants, except residential PV | existing logic (D4) | existing logic (D4) |

This table applies **from 2030**. In 2022 and 2025, the original logic runs in both options (D17), so that all runs share the same calibrated start.

> **Note on D4.** "Purely financial" therefore covers everything *except electricity generation*. Those rules also use social attitude, emissions and complexity,
> and their payback test does nothing (H10). Mention this in your methods.

### 1.2 "Lowest LCOP"

Each activity's gap goes to the cheapest technology, then to the next one if the first is full. **Proposal:** leave out technologies that are not allowed in that year (maximum stock 0). Otherwise they can win
the choice without being built (H7). Technologies with exactly equal costs share the gap.

### 1.3 How agents steer the model

The current choice module only returns *shares* of a shortage. To let agents decide the number, the new module also sets the smallest and largest stock of the household technologies to the value that follows from the agents.
This happens in memory, per period. The existing code then builds or removes exactly that amount.

**Tested** in a throwaway prototype (merged database, investment step only, 2022 to 2035, invented transitions): all 23 targets for cars, labels and PV were met exactly in each period, and the number of homes and
car kilometres matched demand. Not yet tested: heating, and a full run with dispatch.

- **PV needs no change** in `mod2_invest.py` or `invest_power_technologies.py`, unlike in the 18 December plan.
- **Labels need one extra action:** the module empties the list of retrofit sources for homes in memory. Otherwise the old home is removed twice. In the prototype, this was the difference between 7 or 8 missed targets
  per period and none. It also avoids the wrong origin label of H3.
- Technologies can be replaced before the end of their life, which the current model can't do. Note: Heating and cars should be replaced at end of life only.

### 1.4 When the maximum stock is reached (D9)

Adopters are handled in random order. Once the maximum is reached, the remaining ones keep their old technology and can try again the next year. The number of blocked adoptions is printed and saved, so that you can see
whether a result comes from your regression or from the database.

**This matters mostly for PV.** Residential PV may grow from 9.05 GW (2025) to at most 12 GW in 2030 and 30 GW in 2050. So the number of owners can rise by at most a third up to 2030.
For cars and heating, the maximum is high enough in most years.

### 1.5 Hydrogen

`TRC01_11` (car) and `LTR01_06` (home boiler) get a maximum stock of 0 in memory, in both options. The database does not change. The model prints a note. Hydrogen for vans, trucks, buses and industry stays.
In 2022 and 2025 both already have a maximum of 0 in the database.

### 1.6 Database

A **copy** of `merged_2026-12-16_v76_steel.duckdb` under a new name. The original is not touched. A small script makes the copy and applies the changes, so that every change is documented and can be repeated.

| Change | Why it is needed | Issue |
|---|---|---|
| Add the plug-in hybrid `TRC01_07` | two car transitions need it. Source: the newest workbook, which has costs, fuel use and limits | |
| Add the missing cars at the start | only 2.7 of 9.25 million cars exist, so agents can't be matched to the stock | H5 |
| Correct the planned retirement of cars and gas boilers | more retires than exists, which gives negative stocks | H6 |
| Correct the homes at the start | 1.26 million homes are missing and are filled with label GFE | H13 |
| Add an all-electric heat pump for C-G homes | D8. You choose the efficiency | |

Every value is shown to you before it is used. To be fair, a comparison between the original and the new module must use the **same** database.

### 1.7 Agents

- **100 agents** in a new sheet of `Hannah_dummy_agents.xlsx`. Your original sheet stays as it is. The code does not assume exactly 100.
- One `pc_type` (1 to 4) per agent replaces the four `Pc_type_…` columns. The starting shares are **calculated** from the agents in each type.
- New columns: `Label A+`, gas heating, ICEV, `has_car`, `pc_type`. Each agent then has exactly one label, one heating type and one car status.
- Matched to the model in 2025 (D3). Targets **from the 17 December run**, to be recalculated after the changes in 1.6:

| | Model, 2025 | Your 10 agents (weighted) |
|---|---|---|
| Flats / terraced / other dwellings | 36 / 42 / 22% | 20 / 45 / 35% |
| Electric cars (share of cars) | 6% | 35% |
| Home owners | 59% | 50% |

One agent is 1%, so rare technologies can't be matched precisely. Hybrid EVs need a real figure for 2025, because the database has none.

### 1.8 Year by year (D6)

```
start: ownership matched to 2025
for each period from 2030:
    for each year in the period:
        neighbourhood shares per postcode type, from current ownership
        for each agent: PV, heating, label and car transitions, all based on the start of the year
        update ownership
    ownership → stock targets → existing model code builds and removes
```

- Yes/no transitions: `P = 1 / (1 + exp(−V))`. Several outcomes: `P_j = exp(V_j) / (1 + Σ exp(V))`, where the base outcome is "no change".
- `V` = intercept + Σ coefficient × characteristic, including payback rate and neighbourhood share.
- One random number per agent and transition decides. The same seed gives the same result.
- With 100 agents, chance is large: at P = 2% per year, 2 ± 1.4 agents adopt. Use several seeds.
- Prices, and so the payback rate, stay the same within a period.

> **Note on D6.** The alternative is one draw per period with `P5 = 1 − (1 − P)^5`. See T2.

### 1.9 Files

| File | Change |
|---|---|
| `code/invest/invest_tech_choices_hhs.py` | **new**, the module |
| script for the database copy, new sheets for agents and coefficients | **new** |
| `code/settings_read.py` | pass the three keys on (unknown keys are dropped now) |
| `code/main.py` | pass them to `mod2_invest` |
| `code/invest/mod2_invest.py` | choose between the two modules |
| `settings/IESA_settings_v1.10.json` | the new keys, and the name of the copied database |

---

## Part 2: Technology decisions

Predictors in **all** analyses: income, household size, age, payback rate, neighbourhood share, dwelling type, urbanity, living area.
PV, heating and labels also use the construction year. Cars also use home ownership.

### 2.1 Residential PV

| | |
|---|---|
| Transition | no PV → PV (binomial) |
| Technology | `PNL01_16` |
| Who | home owners |
| Neighbourhood | share of homes with PV (O9) |
| From agents to GW | PV stock in 2025 × (weight of PV owners now ÷ weight of PV owners in 2025) |
| Now decided by | ***Medium companies***, with the power plant rules |
| Related issues | H9 and H10 no longer apply in Option 2. They still do in Option 1 |

### 2.2 Heating

| | |
|---|---|
| Transitions | gas → hybrid, gas → fully electric (multinomial); hybrid → fully electric (binomial) |
| Who | home owners. District heating stays at a fixed 6% (placeholder, D15); the agents represent the other homes |
| Neighbourhood | share with a hybrid or fully electric heat pump (O9) |
| Now decided by | Consumers |

| Group | Label C-G homes | Label A+, A, B homes |
|---|---|---|
| Gas | `LTR01_01`, `LTR01_02` | through `LTR02_01` (dummy), `LTR02_02` |
| Hybrid | `LTR01_04` | through `LTR02_01` (dummy) |
| Fully electric | **new heat pump** (D8), `LTR01_05` | `LTR02_03`, `LTR02_04`, `LTR02_05` |
| Fixed share | `LTR01_03` | through `LTR02_01` (dummy) |

**Proposal for A+, A, B homes with gas or a hybrid heat pump.** The model has no gas boiler (without solar heat) or hybrid for them. The "dummy" passes their heat demand on to the C-G market. If the shares in the C-G market are
calculated over *all* homes that get their heat there, these homes are represented correctly. This replaces the 18 December proposal to treat such hybrids as full heat pumps.

A label improvement can move a home from the C-G to the A+, A, B market. Its heating type stays the same, and labels are therefore handled before heating.
Related issues: H7, H8 and H11 no longer affect owners' choices. H4 still affects the payback rate.

### 2.3 Energy labels

| | |
|---|---|
| Transitions | GFE → DC or B; DC → B or A (both multinomial); B → A; A → A+ (both binomial) |
| Who | home owners |
| Neighbourhood | share of homes with a better label than the agent's own (D11) |
| New homes | label A or A+ (D16), added without an agent decision. Model shares therefore become slightly better than agent shares |
| Technologies | flats `Res02`, terraced `Res03`, other `Res04`; `_01` GFE, `_02` DC, `_03` B, `_04` A, `_05` A+ |
| Dwelling types | apartment → flats; corner + terraced → terraced; detached + semi-detached → other |
| Now decided by | Consumers, but the number follows from a shortage (H1) |
| Related issues | H1, H2 and H3 are avoided in Option 2. H13 is solved in the database. **H14 stays:** reported renovation costs are too high |

### 2.4 Passenger cars

| | |
|---|---|
| Transitions | ICEV → HEV or EV (multinomial); HEV → EV (binomial) |
| Who | all agents with a car, owners and tenants |
| Neighbourhood | (H)EVs as share of all cars (D12) |
| Second cars | follow the main car (D14). The regression covers only the main car, so second and company cars may electrify too fast |
| Conventional | `TRC01_02`, `TRC01_03`, `TRC01_04` |
| Hybrid EV | `TRC01_07` (to be added) |
| EV | `TRC01_08`, `TRC01_09` (FLEX), `TRC01_10` (V2G) |
| Now decided by | Consumers |
| Related issues | H5 and H6 are solved in the database. H15 no longer applies. H12 stays: smart charging has no effect in the model |

### 2.5 Fixed shares within a group (D10)

A table gives the share of each technology in its group. Placeholder: the shares in 2025, to be replaced by you.

> **Note on D10.** Fixed shares are transparent and not affected by H8 and H12. But the mix within a group never changes, e.g. from synthetic diesel to petrol. See T3 for alternatives.

---

## Inconsistencies and risks

1. **Residential PV isn't a household decision now.** It belongs to *Medium companies*. Option 2 moves it to households. All your other activities already belong to Consumers.
2. **Motorcycles have only one technology** in the merged database: electric. So "lowest LCOP" has nothing to choose there. Petrol motorcycles exist only in the workbook.
3. **"Hybrid EV" is not in the merged database** (1.6).
4. **Agents and consumption don't match.** Agents 1, 6 and 10 have a full heat pump, but use 900 to 1900 m³ gas. This matters once the payback rate is calculated.
5. **Other gaps in the 10 agents.** Agents 1 and 7 have no label (now read as A+). `Urb_medium` is empty. Agent 9 has a *new* home with label GFE. Agent 7 has a hybrid heat pump in an A+ home.
6. **No way back.** There is no transition from EV to ICEV or from heat pump to gas, so the shares can only grow.
7. **Decisions are independent.** An agent who gets a heat pump isn't more likely to insulate in the same year.
8. **Electricity prices are extreme in some years** (H4: 553 €/MWh in 2040 against 6 in 2035). They will enter through the payback rate and through Option 1.
9. **Company cars** are in the car stock, but aren't chosen by households.
10. **The settings `foresight` and `frozen_mix`** don't fit agent decisions. **Proposal:** stop with a clear message if they are combined with this module.

---

## Steps

### Part 1: overall model

- [x] **Step 0. Specification.** O1 to O5 are answered. Confirmed by Hannah on 1 January 2027.
- [ ] **Step 1. Module switch.** Settings keys, choice of option, new file that still calls the original logic.
  *Check:* results with `original` and with the empty new module are identical to those of today.
- [ ] **Step 2. Option 1.** Lowest LCOP from 2030 for all activities in the choice module (1.2), hydrogen excluded with a note (1.5).
  *Check:* for a few activities, compare the choice with the LCOPs by hand; 2022 and 2025 are identical to the original.
- [ ] **Step 3. Database copy.** Script with the changes of 1.6. You approve every value.
  *Check:* demand for cars and homes is met in 2022; no negative stocks; 2022 and 2025 stay close to the calibration.
- [ ] **Step 4. 100 agents.** New sheet, matched to the model in 2025, four postcode types.
  *Check:* table with agents against model, and the starting shares per postcode type.
- [ ] **Step 5. Ownership and neighbourhoods.** Load agents, track ownership per year, calculate the shares. **Starts only after O13 and O14 are resolved.**
  *Check:* shares for one postcode type by hand.
- [ ] **Step 6. Coefficients and formulas.** Sheet with placeholders for all transitions and predictors; binomial and multinomial formulas; random draws; payback placeholder.
  *Check:* probabilities for two agents by hand.
- [ ] **Step 7. Technology groups and stock targets.** Groups, fixed shares, maximum stock and blocked adoptions (1.3, 1.4).
  *Check:* repeat the prototype test, now including heating.

### Part 2: technology decisions

- [ ] **Step 8. Passenger cars** (2.4). First, because it is the simplest: no tenants' rule and no link with other decisions.
- [ ] **Step 9. Energy labels** (2.3), with the rules for rental homes (O6) and new homes (D16, O12).
- [ ] **Step 10. Heating** (2.2), after labels because the label decides the market. With the fixed share of district heating.
- [ ] **Step 11. Residential PV** (2.1).

  *Check for 8 to 11:* agent shares equal the model's shares in every period (for labels: apart from new homes); demand is met.

### Results

- [ ] **Step 12. Output.** Ownership, neighbourhood shares, transitions and blocked adoptions per year, in a separate file in the output folder.
- [ ] **Step 13. Test runs to 2050.** Original, Option 1 and Option 2 on the same database, Option 2 with several seeds.
- [ ] **Step 14. Documentation.** Update docs 2, 9, 11 and 12.

## Tentative steps (only if you change your mind)

- [ ] **T1. Power plants financial as well** (changes D4). *A:* use only the cost weight. No existing file changes, but because of H10 every plant that passes the market test is built at its maximum rate.
  *B:* calculate a correct payback time in the new module. Truly financial, but it needs a new calibration of the power sector.
- [ ] **T2. One draw per period** (changes D6). Replace the yearly rounds by `P5 = 1 − (1 − P)^5`. Simpler, but only one step per period, no neighbourhood growth within a period, and less exact for the multinomial transitions.
- [ ] **T3. Another choice within groups** (changes D10). *A:* one fixed technology per group, e.g. EV = `TRC01_08`, fully electric = `LTR02_04`. *B:* lowest LCOP within the group. Repair H8 and H12 first, otherwise
  ground-source heat pumps always win and normal and FLEX cars split 50/50.
- [ ] **T4. Agents calibrated on data** (changes D3). Calibrate the starting ownership of the agents on data, instead of matching it to the model's starting stock. Data source: CBS Microdata.
