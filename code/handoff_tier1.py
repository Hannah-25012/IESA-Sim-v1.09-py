"""
Tier-1 Sim<->Opt hand-off: seed one engine's input with the other's realized
stock at a hand-off year, so the receiving engine continues on top of the
fleet the other actually built/chose. See the "2030 Handoff" design note.

This is the single implementation shared by:
  - scratch/extract_tier1.py  (the standalone CLI, forward direction only)
  - app.py  POST /handoff/extract   (Sim -> Opt, the run-handoff.html screen)
  - app.py  POST /handoff/reverse   (Opt -> Sim, the chained run modes)

Pure-stdlib + duckdb; no IESA-Sim/IESA-Opt project imports, so it stays
importable from both the API process and a bare `python scratch/extract_tier1.py`.

Data path, forward direction (Sim -> Opt; all names live in the merged /
Sim-output schemas):
  SOURCE  Sim run output DuckDB
      technology_stock            (tech_id, period, stock)         # per-run excel DB
      technology_stock_evolution  (tech_id, period, stock)         # full-state DB
      infrastructure_stock_evolution (infra_id, period, stock)     # full-state DB only
      technology_decommissionings (tech_id, period, decommissioning)  # full-state DB only
  BRIDGE  merged/Opt input DB
      technologies.COALESCE(sim_id, id) -> technologies.id (== opt_id namespace)
      infrastructure.COALESCE(sim_id, id) -> infrastructure.id
      Sim's own result DB already uses the merged DB's own `id` for any
      technology it wasn't given a specific sim_id override for - it's
      reading that same merged DB as its input and doesn't rename anything
      it has no reason to. The curated `technology_aliases` list (sim_id)
      only needs to cover the genuine exceptions (Sim's NATIVE, non-merged
      catalog really does use a different id for that technology), not
      every technology - confirmed live: a gap of 138 "sim_only_ignored"
      technologies turned out to be 138/138 resolvable via a direct id
      match, with the curated list simply never populated for them.
  TARGET  a COPY of the merged/Opt input DB
      technologies.stock_initial   <- Sim stock @handoff       # Opt techStock_exist
      infrastructure.stock_initial  <- Sim infra stock @handoff
      technology_stocks.dec_planned <- Sim decommissioning, periods > handoff;
                                        NULLed for periods <= handoff (mirrors
                                        seed_from_opt's identical re-basing
                                        step - any event at/before handoff is
                                        already reflected in stock_initial, so
                                        leaving a stale value in place double-
                                        retires it and can exceed the now-
                                        current stock_initial outright)
      periods_solve.value           <- [handoff .. last period]

Data path, reverse direction (Opt -> Sim; see seed_from_opt):
  SOURCE  Opt results DuckDB (results.duckdb)
      techStock  (tech, period, value)   # dense, keyed by Opt's own tech id -
                                          # the SAME namespace as merged
                                          # technologies.id, so no sim_id
                                          # bridge or unit conversion needed.
                                          # julia-backend's ModelSets.technologies
                                          # is tech_balancers UNION tech_infra
                                          # (sets.jl:365-376) and infra techs
                                          # share the SAME techStock JuMP
                                          # variable (model/infrastructure.jl),
                                          # so this one table already carries
                                          # infrastructure rows too - under
                                          # infrastructure.id, not technologies.id.
  TARGET  a COPY of the merged/Sim input DB, sliced to a two-period leg
      technologies.stock_initial   <- Opt stock @start          # Sim iP==0 seed
      infrastructure.stock_initial <- Opt stock @start          # same techStock
                                        table, joined against infrastructure.id
                                        instead - see SOURCE note above
      technology_stocks.dec_planned <- NULL for periods <= start (already
                                        reflected in the seeded stock; avoids
                                        Opt's own first-period decom_plannedSel
                                        re-absorbing it on a later leg)
      periods                       <- [start, harvest] only, period_order
                                        renumbered so `start` becomes Sim's
                                        own iP==0 (see mod0_load_duckdb.py:139
                                        and main.py's period loop)
      energy_types."price init"    <- (optional, feed_prices=True) Opt's
                                        activity_prices @start, per energy
                                        label - the only lever that reaches
                                        Sim's next leg (see invest_tech_LCOPs.py,
                                        consumed only at iP==0)
"""
import os
import shutil

import duckdb


# ---------------------------------------------------------------------------
# Fleet vintage (cost continuity). The stock handed from one engine to the next arrives as a bare quantity (technologies.stock_initial), so the
# receiving Opt run used to treat it as free: it charges capital cost only for the investments it decides itself, which makes the cost of a
# receding-horizon round fall round after round (the fleet built in earlier rounds is never charged). `fleet_vintage` carries the investment history
# with the stock: one row per (technology, investment period) in stock units, in the table/column layout Opt's loader reads (key1 = tech id,
# key2 = period, value = investment; julia-backend/src/types.jl `fleet_vintage`). Opt charges every row whose period is BEFORE its first solved
# period for the rest of its economic life (objective.jl, writers.jl "capex_inherited"); it is a constant, so no decision changes.
# The table is built from the previous seeded DB (`prior_db`, which holds the history up to the previous hand-off) plus the sending engine's own
# investments up to this hand-off, summed per (technology, period) (a leg's first period holds the previous leg's investments plus its own).
# ---------------------------------------------------------------------------
VINTAGE_TABLE = "fleet_vintage"


def _vintage_prior(con, prior_db):
    """Create fleet_vintage in `con` (an open out_db connection) holding the rows of `prior_db`'s fleet_vintage (if it has one). Returns the row count."""
    con.execute(f"DROP TABLE IF EXISTS {VINTAGE_TABLE}")
    con.execute(f"CREATE TABLE {VINTAGE_TABLE} (key1 VARCHAR, key2 INTEGER, value DOUBLE)")
    if not prior_db or not os.path.isfile(prior_db):
        return 0
    con.execute(f"ATTACH '{prior_db}' AS prior_v (READ_ONLY)")
    try:
        if con.execute("select count(*) from information_schema.tables where table_catalog = 'prior_v' and table_name = ?",
                       [VINTAGE_TABLE]).fetchone()[0]:
            con.execute(f"INSERT INTO {VINTAGE_TABLE} SELECT key1, key2, value FROM prior_v.{VINTAGE_TABLE}")
    finally:
        con.execute("DETACH prior_v")
    return con.execute(f"select count(*) from {VINTAGE_TABLE}").fetchone()[0]


def _vintage_add(con, select_sql: str) -> int:
    """ADD the rows `select_sql` returns (key1, key2, value; only value > 0 kept) to the vintage table, summing where (tech, period) already exists:
    a Sim leg starts from the stock the previous leg built, then invests again in its own first period, so that period's history is the sum of the two.
    Returns the number of rows added."""
    con.execute(f"CREATE OR REPLACE TEMP TABLE _v_new AS SELECT * FROM ({select_sql}) WHERE value > 0")
    n = con.execute("select count(*) from _v_new").fetchone()[0]
    con.execute(f"CREATE OR REPLACE TEMP TABLE _v_all AS SELECT key1, key2, sum(value) AS value FROM "
                f"(SELECT key1, key2, value FROM {VINTAGE_TABLE} UNION ALL SELECT key1, key2, value FROM _v_new) GROUP BY 1, 2")
    con.execute(f"DELETE FROM {VINTAGE_TABLE}")
    con.execute(f"INSERT INTO {VINTAGE_TABLE} SELECT key1, key2, value FROM _v_all")
    con.execute("DROP TABLE _v_new"); con.execute("DROP TABLE _v_all")
    return n


def _vintage_report(con) -> dict:
    rows = con.execute(f"select key2, count(*), round(sum(value), 3) from {VINTAGE_TABLE} group by 1 order by 1").fetchall()
    return {"rows": sum(r[1] for r in rows), "by_period": {int(r[0]): {"techs": r[1], "investment": r[2]} for r in rows}}


def pick_stock_table(sim_tables: set) -> str:
    # per-run excel DB exposes `technology_stock`; full-state DB `technology_stock_evolution`.
    for name in ("technology_stock", "technology_stock_evolution"):
        if name in sim_tables:
            return name
    raise ValueError("Sim DB has neither technology_stock nor technology_stock_evolution.")


def seed_from_sim(sim_db: str, merged_db: str, out_db: str, handoff: int, prior_db: str = None) -> dict:
    """Write `out_db` = `merged_db` seeded with Sim's stock at `handoff`.

    Never mutates `merged_db` (works on a copy). Returns a structured report;
    raises ValueError on a fatal precondition (missing/all-zero hand-off year).
    """
    for p in (sim_db, merged_db):
        if not os.path.isfile(p):
            raise ValueError(f"not found: {p}")

    os.makedirs(os.path.dirname(os.path.abspath(out_db)), exist_ok=True)
    shutil.copyfile(merged_db, out_db)
    con = duckdb.connect(out_db)                       # read-write target
    try:
        con.execute(f"ATTACH '{sim_db}' AS sim (READ_ONLY)")
        sim_tables = {r[0] for r in con.execute("show tables from sim").fetchall()}
        stock_tbl = pick_stock_table(sim_tables)
        H = int(handoff)

        # --- guards ---------------------------------------------------------
        sim_years = [r[0] for r in con.execute(
            f"select distinct period from sim.{stock_tbl} order by period").fetchall()]
        if H not in sim_years:
            raise ValueError(f"hand-off {H} not in Sim periods {sim_years}.")
        # Sim zero-fills stock for periods beyond its year_end; an all-zero
        # column at H means Sim never simulated that far -> seeding would wipe
        # Opt's fleet.
        handoff_total = con.execute(
            f"select coalesce(sum(abs(stock)), 0) from sim.{stock_tbl} where period = {H}").fetchone()[0]
        if handoff_total == 0:
            raise ValueError(
                f"Sim stock at {H} is all-zero - this run's year_end is before {H}. "
                f"Re-run Sim with year_end >= {H} before extracting.")

        # --- coverage / hazard report (computed before the writes) ----------
        # Sim's own result DB uses Sim's own internal tech ids - when the run
        # that PRODUCED it was itself solved against a merged database (the
        # normal case for every hand-off round), Sim echoes that merged DB's
        # own `technologies.id` straight back for any technology it has no
        # specific reason to rename. A plain COALESCE(sim_id, id) - sim_id
        # whenever curated, id otherwise - gets this backwards: confirmed
        # live on "Biomass wCCS - Power NL" (id=PNL01_13), whose curated
        # sim_id is "PNL01_09" (its name under Sim's own NATIVE, non-merged
        # catalog) - but this run's own Sim output reports stock under
        # "PNL01_13" (the merged DB's id, echoed back), not "PNL01_09". A
        # plain COALESCE forces the stale native-catalog alias to win even
        # though a direct, correct match was sitting right there, silently
        # dropping this exact technology (and everything else with an
        # ARCHIVED-but-now-wrong sim_id). _sim_id_expr instead checks THIS
        # run's own Sim output first - a direct id match always wins when
        # Sim actually reported one - falling back to the curated sim_id
        # alias only for a technology this run's Sim output never touched
        # under its own id at all (the genuine native-catalog-differs case
        # the alias column exists for).
        def _sim_id_expr(alias: str = "t") -> str:
            return f"""(CASE WHEN EXISTS (
                SELECT 1 FROM sim.{stock_tbl} s2 WHERE s2.tech_id = {alias}.id AND s2.period = {H}
            ) THEN {alias}.id ELSE {alias}.sim_id END)"""
        sim_id_expr = _sim_id_expr("t")

        matched = con.execute(f"""
            select count(*) from technologies t
            join sim.{stock_tbl} s on s.tech_id = {sim_id_expr} and s.period = {H}
        """).fetchone()[0]
        sim_only = con.execute(f"""
            select count(distinct s.tech_id) from sim.{stock_tbl} s
            where s.period = {H}
              and s.tech_id not in (select {sim_id_expr} from technologies t)
        """).fetchone()[0]
        dupes = con.execute("""
            select sim_id, count(*) c from technologies
            where sim_id is not null group by sim_id having count(*) > 1
        """).fetchall()
        unit_mismatch = con.execute(f"""
            select count(*) from technologies t
            join sim.technologies st on st.id = {sim_id_expr}
            where t.unit is not null and st.unit is not null and t.unit <> st.unit
              and {sim_id_expr} in (select tech_id from sim.{stock_tbl} where period = {H})
        """).fetchone()[0]

        # --- TIER 1 core: seed existing stock from Sim @handoff -------------
        con.execute(f"""
            update technologies t set stock_initial = s.stock
            from sim.{stock_tbl} s
            where s.tech_id = {sim_id_expr} and s.period = {H}
        """)

        # --- TIER 1 honesty: infra stock + retirement schedule (state DB) ---
        infra_seeded = 0
        if "infrastructure_stock_evolution" in sim_tables:
            infra_expr = f"""(CASE WHEN EXISTS (
                SELECT 1 FROM sim.infrastructure_stock_evolution s2 WHERE s2.infra_id = i.id AND s2.period = {H}
            ) THEN i.id ELSE i.sim_id END)"""
            con.execute(f"""
                update infrastructure i set stock_initial = s.stock
                from sim.infrastructure_stock_evolution s
                where s.infra_id = {infra_expr} and s.period = {H}
            """)
            infra_seeded = con.execute(f"""
                select count(*) from infrastructure i
                join sim.infrastructure_stock_evolution s
                  on s.infra_id = {infra_expr} and s.period = {H}
            """).fetchone()[0]

        decom_rows = 0
        if "technology_decommissionings" in sim_tables:
            # Same priority as sim_id_expr above, keyed off this table's own
            # ids rather than {stock_tbl}'s (a technology could in principle
            # appear in one but not the other).
            decom_id_expr = f"""(CASE WHEN EXISTS (
                SELECT 1 FROM sim.technology_decommissionings d2 WHERE d2.tech_id = t.id AND d2.period > {H}
            ) THEN t.id ELSE t.sim_id END)"""
            con.execute(f"""
                update technology_stocks ts set dec_planned = d.decommissioning
                from sim.technology_decommissionings d, technologies t
                where {decom_id_expr} = d.tech_id and ts.tech_id = t.id
                  and ts.period = d.period and d.period > {H}
            """)
            decom_rows = con.execute(
                f"select count(*) from sim.technology_decommissionings where period > {H}").fetchone()[0]

        # --- re-base planned decommissioning: any event at/before the
        # hand-off is already reflected in the seeded stock_initial above -
        # leaving it in place lets Opt's own first-solved-period
        # decom_plannedSel absorption retire it a SECOND time, on top of
        # whatever Sim already decided. Mirrors seed_from_opt's identical
        # "dec_planned = NULL where period <= S" step (see its own comment).
        # Confirmed live on a twice-chained config-5 round 3 extract: without
        # this, 20 technologies carried a stale dec_planned from the
        # ORIGINAL merged database's decommissioning schedule - computed
        # for a trajectory the chain had since diverged from after two
        # rounds of Sim's own independent decisions - that exceeded their
        # own (correctly seeded) stock_initial at the hand-off (e.g.
        # Gas01_01: stock_initial=0, dec_planned=200), an unsatisfiable
        # "decommission more than exists" constraint and the real cause of
        # that round's persistent infeasibility (previously misdiagnosed as
        # a numerical/solver-method issue).
        dec_planned_cleared = con.execute(
            f"select count(*) from technology_stocks where dec_planned is not null and dec_planned != 0 and period <= {H}"
        ).fetchone()[0]
        con.execute(f"update technology_stocks set dec_planned = NULL where period <= {H}")

        # --- fleet vintage: the investments behind this stock (see the VINTAGE comment above). prior history + Sim's own investments up to the
        # hand-off, mapped to Opt's tech ids like the stock is. Sim's first period of a leg can invest too, and the hand-off period is the
        # leg's first, so it is included (period <= H); periods before the leg's own window come from `prior_db`.
        vintage_prior = _vintage_prior(con, prior_db)
        vintage_added = 0
        if "technology_investments" in sim_tables:
            inv_id_expr = f"""(CASE WHEN EXISTS (
                SELECT 1 FROM sim.technology_investments i2 WHERE i2.tech_id = t.id
            ) THEN t.id ELSE t.sim_id END)"""
            vintage_added = _vintage_add(con, f"""
                select t.id as key1, i.period as key2, i.investment as value
                from sim.technology_investments i join technologies t on i.tech_id = {inv_id_expr}
                where i.period <= {H}""")
        if "infrastructure_investments" in sim_tables:   # pipes and cables: same history, keyed by infrastructure.id (sim_id when the DBs differ)
            inf_inv_id = f"""(CASE WHEN EXISTS (
                SELECT 1 FROM sim.infrastructure_investments i2 WHERE i2.infra_id = f.id
            ) THEN f.id ELSE f.sim_id END)"""
            vintage_added += _vintage_add(con, f"""
                select f.id as key1, i.period as key2, i.investment as value
                from sim.infrastructure_investments i join infrastructure f on i.infra_id = {inf_inv_id}
                where i.period <= {H}""")
        vintage = _vintage_report(con)

        # --- set Opt's solve window to start at the hand-off ---------------
        con.execute("delete from periods_solve")
        con.execute(
            f"insert into periods_solve (value) select period from periods where period >= {H} order by period")
        solve_window = [r[0] for r in con.execute("select value from periods_solve order by value").fetchall()]

        return {
            "handoff": H,
            "sim_stock_table": stock_tbl,
            "seeded_technologies": matched,
            "seeded_infrastructure": infra_seeded,
            "dec_planned_rows": decom_rows,
            "dec_planned_cleared": dec_planned_cleared,
            "solve_window": solve_window,
            "sim_only_ignored": sim_only,
            "unit_mismatches": unit_mismatch,
            "duplicate_sim_ids": [{"sim_id": r[0], "opt_rows": r[1]} for r in dupes],
            "full_state_source": "infrastructure_stock_evolution" in sim_tables,
            "fleet_vintage": {**vintage, "inherited_rows": vintage_prior, "added_rows": vintage_added,
                              "source": ("technology_investments" if "technology_investments" in sim_tables else "none (Sim DB has no technology_investments)")
                                        + (" + infrastructure_investments" if "infrastructure_investments" in sim_tables else " (no infrastructure_investments: pipes and cables stay free)")},
        }
    finally:
        con.close()


def seed_from_opt(opt_results_db: str, merged_db: str, out_db: str, start: int, harvest: int,
                   feed_prices: bool = False, prior_db: str = None) -> dict:
    """Write `out_db` = `merged_db` seeded with Opt's realized stock at
    `start`, sliced to the two-period leg [start, harvest] IESA-Sim needs to
    warm-start from `start` and build real power capacity by `harvest` (a
    one-period leg builds none - see mod2_invest.py's `if iP > 0:` gate on
    power-generation investment).

    Never mutates `merged_db` (works on a copy). Returns a structured report;
    raises ValueError on a fatal precondition (missing/all-zero start year,
    start/harvest not both real periods of the merged DB).
    """
    for p in (opt_results_db, merged_db):
        if not os.path.isfile(p):
            raise ValueError(f"not found: {p}")
    S, H = int(start), int(harvest)
    if S >= H:
        raise ValueError(f"start ({S}) must be before harvest ({H}).")

    os.makedirs(os.path.dirname(os.path.abspath(out_db)), exist_ok=True)
    shutil.copyfile(merged_db, out_db)
    con = duckdb.connect(out_db)                       # read-write target
    try:
        con.execute(f"ATTACH '{opt_results_db}' AS opt_res (READ_ONLY)")
        opt_tables = {r[0] for r in con.execute("show tables from opt_res").fetchall()}
        if "techStock" not in opt_tables:
            raise ValueError("Opt results DB has no techStock table.")

        # --- guards ---------------------------------------------------------
        opt_periods = [r[0] for r in con.execute(
            "select distinct period from opt_res.techStock order by period").fetchall()]
        if S not in opt_periods:
            raise ValueError(f"start {S} not in Opt's solved periods {opt_periods}.")
        start_total = con.execute(
            f"select coalesce(sum(abs(value)), 0) from opt_res.techStock where period = {S}").fetchone()[0]
        if start_total == 0:
            raise ValueError(f"Opt stock at {S} is all-zero - Opt did not solve that period "
                             f"(or every technology is genuinely at zero capacity there).")
        db_periods = [r[0] for r in con.execute("select period from periods order by period").fetchall()]
        missing = [y for y in (S, H) if y not in db_periods]
        if missing:
            raise ValueError(f"period(s) {missing} not in the merged DB's own periods {db_periods}.")

        # --- coverage report (computed before the writes) --------------------
        # Opt's tech id IS the merged DB's technologies.id (both Opt-anchored -
        # see the module docstring), so this join needs no sim_id bridge and
        # no unit check, unlike the forward direction. Opt's techStock also
        # carries infrastructure.id rows in the same table (see module
        # docstring) - a second join against infrastructure covers those.
        matched = con.execute(f"""
            select count(*) from technologies t
            join opt_res.techStock s on s.tech = t.id and s.period = {S}
        """).fetchone()[0]
        infra_matched = con.execute(f"""
            select count(*) from infrastructure i
            join opt_res.techStock s on s.tech = i.id and s.period = {S}
        """).fetchone()[0]
        opt_only = con.execute(f"""
            select count(distinct s.tech) from opt_res.techStock s
            where s.period = {S}
              and s.tech not in (select id from technologies)
              and s.tech not in (select id from infrastructure)
        """).fetchone()[0]

        # --- TIER 1 core: seed existing stock from Opt @start ----------------
        con.execute(f"""
            update technologies t set stock_initial = s.value
            from opt_res.techStock s
            where s.tech = t.id and s.period = {S}
        """)
        con.execute(f"""
            update infrastructure i set stock_initial = s.value
            from opt_res.techStock s
            where s.tech = i.id and s.period = {S}
        """)

        # --- fleet vintage (see the VINTAGE comment above): prior history + Opt's own investments up to `start` (its cap_investments table,
        # written by julia-backend since the fleet-continuity change). The Sim leg ignores the table; it is carried so the next Opt seed can
        # inherit it through `prior_db`.
        vintage_prior = _vintage_prior(con, prior_db)
        vintage_added = 0
        if "cap_investments" in opt_tables:
            vintage_added = _vintage_add(con, f"select tech as key1, period as key2, value from opt_res.cap_investments where period <= {S}")
        vintage = _vintage_report(con)

        # --- re-base planned decommissioning: any event at/before `start` is
        # already reflected in the seeded stock (mirrors seed_from_sim's own
        # "period > H" convention above, going the other way) - leaving it in
        # would have Opt's own first-solved-period decom_plannedSel absorption
        # (parameters.jl's lower_excl = typemin(Int)) re-retire it a second
        # time on a later leg. Sim itself doesn't read this column (only Opt
        # does), so clearing it here is harmless to the upcoming Sim leg and
        # only matters for whatever Opt leg reads this DB next. ---
        decom_cleared = con.execute(
            f"select count(*) from technology_stocks where dec_planned is not null and period <= {S}"
        ).fetchone()[0]
        con.execute(f"update technology_stocks set dec_planned = NULL where period <= {S}")

        # --- slice the period grid to this leg: IESA-Sim takes its period
        # vector straight from this table (mod0_load_duckdb.py:139), ordered
        # by period_order, and reindexes every per-period array against it -
        # so restricting to [S, H] and renumbering makes S become iP==0. ---
        con.execute(f"delete from periods where period < {S} or period > {H}")
        con.execute("""
            update periods set period_order = sub.new_order
            from (select period, row_number() over (order by period) - 1 as new_order
                  from periods) sub
            where periods.period = sub.period
        """)
        period_grid = [r[0] for r in con.execute(
            "select period from periods order by period_order").fetchall()]

        # --- optional price feedback (bidirectional chained mode): Sim has no
        # input table for realized per-period prices, only a per-energy-label
        # initial-price scalar consumed exclusively at iP==0
        # (energy_types."price init" -> mod0_load_duckdb.py:101-102 ->
        # invest_tech_LCOPs.py's iP==0 branch) - the one lever that actually
        # reaches Sim's next leg. ---
        prices_fed = 0
        if feed_prices and "activity_prices" in opt_tables:
            has_energy_types = con.execute(
                "select count(*) from information_schema.tables where table_name = 'energy_types'"
            ).fetchone()[0] > 0
            if has_energy_types:
                con.execute(f"""
                    update energy_types et set "price init" = p.price
                    from opt_res.activity_prices p
                    join activities a on a."Name" = p.activity
                    where a.energy_label = et.labels and p.period = {S}
                """)
                prices_fed = con.execute(f"""
                    select count(distinct et.labels) from energy_types et
                    join activities a on a.energy_label = et.labels
                    join opt_res.activity_prices p on p.activity = a."Name" and p.period = {S}
                """).fetchone()[0]

        return {
            "start": S,
            "harvest": H,
            "seeded_technologies": matched,
            "seeded_infrastructure": infra_matched,
            "opt_only_ignored": opt_only,
            "dec_planned_cleared": decom_cleared,
            "period_grid": period_grid,
            "prices_fed": prices_fed,
            "infrastructure_carried": infra_matched > 0,
            "fleet_vintage": {**vintage, "inherited_rows": vintage_prior, "added_rows": vintage_added,
                              "source": "cap_investments" if "cap_investments" in opt_tables else "none (Opt results have no cap_investments)"},
        }
    finally:
        con.close()


def seed_sim_from_sim(sim_db: str, merged_db: str, out_db: str, start: int, harvest: int, prior_db: str = None,
                      prev: int = None, anchor_is_leg: bool = False) -> dict:
    """Write `out_db` = `merged_db` seeded with a PREVIOUS Sim run's own
    realized stock at `start`, sliced to the leg [start, harvest].

    The receding-horizon Sim legs used to be warm-started from Opt's stock
    (seed_from_opt). That made Sim operate a fleet it never chose (and booked
    the seeded stock as new investment in its first period). Here Opt supplies
    only the price trajectory (foresight_source='opt'), and the stock each leg
    continues from is Sim's own - the fleet its previous round actually built.

    Same target edits as seed_from_opt (stock_initial for technologies and
    infrastructure, dec_planned cleared up to `start`, period grid sliced so
    `start` becomes iP==0). Source ids: Sim's result DB already uses the
    merged DB's own `id` for every technology without a sim_id override, so
    the join is COALESCE(sim_id, id) = tech_id, same bridge seed_from_sim
    uses in the other direction. Infrastructure stock comes from the
    `infrastructure_stock` table of the per-run DB (written by
    save_excel_duckdb); a run saved before that table existed leaves
    infrastructure at the merged DB's own initial values and the report says so.

    prev (leg mode): seed the stock of the period BEFORE `start` and let `start` be a real decision period, as it is in one continuous run.
    Without it the leg is seeded with the stock AT `start`, which already contains `start`'s own investments, and then decides `start` a
    second time (measured on the r2 -> r3 hand-off: 505 units dropped and 702 added in the leg's first period). With prev:
      - stock_initial / infrastructure stock = the stock at prev, and dec_planned is cleared only up to prev;
      - dec_planned for the leg's periods becomes the decommissioning matrix exactly as the continuous run had it at the end of prev (saved
        by every Sim run in decommissions_after): planned retirements, the expiry of every earlier investment, the primary technologies'
        retirements written forward, and the retrofit corrections - none of which a seeded leg could rebuild from the database;
      - the previous period's prices, price-duration ranges and generator indicators are carried in leg_carry_* tables for settings leg_mode
        (leg_carry.py), so the first leg period can invest in power and price its LCOPs from realized prices like any later period.
    anchor_is_leg: the Sim run being continued is itself a leg, so its first period is a real period and its investments count in the
    fleet history (for the original full run the first period is the calibrated initial year and stays out, as before).

    Never mutates `merged_db`. Raises ValueError on a fatal precondition.
    """
    for p in (sim_db, merged_db):
        if not os.path.isfile(p):
            raise ValueError(f"not found: {p}")
    S, H = int(start), int(harvest)
    P = None if prev is None else int(prev)
    SP = S if P is None else P          # the period whose stock seeds the leg
    if S >= H:
        raise ValueError(f"start ({S}) must be before harvest ({H}).")
    if P is not None and P >= S:
        raise ValueError(f"prev ({P}) must be before start ({S}).")

    os.makedirs(os.path.dirname(os.path.abspath(out_db)), exist_ok=True)
    shutil.copyfile(merged_db, out_db)
    con = duckdb.connect(out_db)
    try:
        con.execute(f"ATTACH '{sim_db}' AS sim_res (READ_ONLY)")
        sim_tables = {r[0] for r in con.execute("show tables from sim_res").fetchall()}
        stock_tbl = pick_stock_table(sim_tables)

        sim_periods = [r[0] for r in con.execute(
            f"select distinct period from sim_res.{stock_tbl} order by period").fetchall()]
        if SP not in sim_periods:
            raise ValueError(f"{'prev' if P is not None else 'start'} {SP} not in the Sim run's periods {sim_periods}.")
        start_total = con.execute(
            f"select coalesce(sum(abs(stock)), 0) from sim_res.{stock_tbl} where period = {SP}").fetchone()[0]
        if start_total == 0:
            raise ValueError(f"Sim stock at {SP} is all-zero - that period was not simulated.")
        db_periods = [r[0] for r in con.execute("select period from periods order by period").fetchall()]
        missing = [y for y in (S, H) + (() if P is None else (P,)) if y not in db_periods]
        if missing:
            raise ValueError(f"period(s) {missing} not in the merged DB's own periods {db_periods}.")

        tech_cols = {r[0] for r in con.execute(
            "select column_name from information_schema.columns where table_name = 'technologies'").fetchall()}
        # Sim reads the merged DB and keys its own results by technologies.id
        # (sim_id is only the bridge to NATIVE Sim ids, not what a merged-DB run
        # writes) - joining on coalesce(sim_id, id) silently skipped every aliased
        # technology (51 of 401 on the current merged DB).
        tech_key = "t.id"
        matched = con.execute(f"""
            select count(*) from technologies t
            join sim_res.{stock_tbl} s on s.tech_id = {tech_key} and s.period = {SP}
        """).fetchone()[0]
        con.execute(f"""
            update technologies t set stock_initial = s.stock
            from sim_res.{stock_tbl} s
            where s.tech_id = {tech_key} and s.period = {SP}
        """)

        infra_matched = 0
        if "infrastructure_stock" in sim_tables:
            infra_cols = {r[0] for r in con.execute(
                "select column_name from information_schema.columns where table_name = 'infrastructure'").fetchall()}
            infra_key = "i.id"
            infra_matched = con.execute(f"""
                select count(*) from infrastructure i
                join sim_res.infrastructure_stock s on s.infra_id = {infra_key} and s.period = {SP}
            """).fetchone()[0]
            con.execute(f"""
                update infrastructure i set stock_initial = s.stock
                from sim_res.infrastructure_stock s
                where s.infra_id = {infra_key} and s.period = {SP}
            """)

        decom_cleared = con.execute(
            f"select count(*) from technology_stocks where dec_planned is not null and period <= {SP}"
        ).fetchone()[0]
        con.execute(f"update technology_stocks set dec_planned = NULL where period <= {SP}")

        # --- fleet vintage (see the VINTAGE comment above): the fleet this leg continues from was built by the previous leg, so its history is the
        # prior vintage (up to that leg's own first period, already added at the extract that seeded Opt) plus the previous leg's investments in the
        # periods after its first period up to `start`. The leg's first period itself is added later, by the extract that follows this leg.
        vintage_prior = _vintage_prior(con, prior_db)
        vintage_added = 0
        # Which of the run's investments are not yet in the inherited history. Classic mode: everything after the run's first period (the
        # calibrated initial year), up to `start`. Leg mode: the history already holds everything up to its latest period (the extract that
        # seeded Opt for this same hand-off added it), so only what lies beyond that, up to prev; a run that is itself a leg counts its first
        # period (a real decision period), the full original run still leaves its first period out.
        prior_max = con.execute(f"select max(key2) from {VINTAGE_TABLE}").fetchone()[0]
        def _lower(table):
            if P is not None and prior_max is not None:
                return str(int(prior_max))
            if anchor_is_leg:
                return "-1"
            return f"(select min(period) from sim_res.{table})"
        if "technology_investments" in sim_tables:
            vintage_added = _vintage_add(con, f"""
                select t.id as key1, i.period as key2, i.investment as value
                from sim_res.technology_investments i join technologies t on i.tech_id = t.id
                where i.period <= {SP}
                  and i.period > {_lower('technology_investments')}""")
        if "infrastructure_investments" in sim_tables:   # pipes and cables, same window
            vintage_added += _vintage_add(con, f"""
                select f.id as key1, i.period as key2, i.investment as value
                from sim_res.infrastructure_investments i join infrastructure f on i.infra_id = f.id
                where i.period <= {SP}
                  and i.period > {_lower('infrastructure_investments')}""")
        vintage = _vintage_report(con)

        # --- base vintage (Sim legs only; Opt never reads it). fleet_vintage leaves out the original run's first period (the calibrated initial
        # year: for Opt the stock handed over is sunk), but a continuous Sim run's capital_new_investment charges it, so a leg that wants its
        # like-for-like capital to match the continuous run needs those rows too. They are kept apart in leg_base_vintage: the rows the anchor
        # run itself carried (its saved base_vintage table, written by results_system_costs/mod6 when it was a leg) plus, when the anchor is the
        # original run (no such table) or in classic mode where its first period was left out above, the anchor's own first-period investments.
        con.execute("DROP TABLE IF EXISTS leg_base_vintage")
        con.execute("CREATE TABLE leg_base_vintage (key1 VARCHAR, key2 INTEGER, value DOUBLE)")
        if "base_vintage" in sim_tables:
            con.execute("INSERT INTO leg_base_vintage SELECT key1, key2, value FROM sim_res.base_vintage WHERE value > 0")
        if "technology_investments" in sim_tables and ("base_vintage" not in sim_tables or (P is None and not anchor_is_leg)):
            con.execute("""INSERT INTO leg_base_vintage
                select t.id, i.period, i.investment from sim_res.technology_investments i join technologies t on i.tech_id = t.id
                where i.period = (select min(period) from sim_res.technology_investments) and i.investment > 0""")
            if "infrastructure_investments" in sim_tables:
                con.execute("""INSERT INTO leg_base_vintage
                    select f.id, i.period, i.investment from sim_res.infrastructure_investments i join infrastructure f on i.infra_id = f.id
                    where i.period = (select min(period) from sim_res.infrastructure_investments) and i.investment > 0""")

        # --- leg mode: the expiry schedule and the carried previous-period state (see the docstring) ---
        leg = None
        if P is not None:
            if "decommissions_after" not in sim_tables:
                raise ValueError("the Sim run lacks decommissions_after: it was run before leg mode existed; re-run it with the current Sim code to continue it as a leg.")
            # The decommissioning matrix exactly as the continuous run had it at the end of period prev, for the leg's own periods. dec_planned
            # IS that matrix in the database form Sim reads, so this replaces it (cleared first: the merged DB's own planned retirements are
            # already inside the saved matrix, together with every expiry, the primary technologies' forward retirements and the retrofit
            # corrections that the database cannot reproduce).
            con.execute(f"update technology_stocks set dec_planned = NULL where period >= {S}")
            con.execute(f"""
                update technology_stocks set dec_planned = a.decommissioning
                from sim_res.decommissions_after a
                where a.tech_id = technology_stocks.tech_id and a.period = technology_stocks.period
                  and a.after_period = {P} and a.period >= {S} and a.period <= {H}
            """)
            matrix_rows = con.execute(f"select count(*) from technology_stocks where dec_planned is not null and period >= {S}").fetchone()[0]
            # Sim reads these tables with "carry the nearest earlier value forward into a missing period" (mod0_load_duckdb._pivot_carry): a
            # merged database leaves most (technology, period) limits and costs empty and relies on that carry. A leg's period grid starts at
            # `start`, so the carry has nothing before it and the limits set in earlier periods (a stock ceiling set for 2022, say)
            # would silently vanish. Write the carried value into the leg's own periods here, before the earlier periods are cut off.
            carried_fill = {}
            # Technology minimums are NOT carried: the loader reads a blank minimum as no floor.
            for table, key, cols in (("technology_stocks", "tech_id", ("max",)),
                                     ("technology_costs", "tech_id", ("investment", "fom", "vom")),
                                     ("infrastructure_stocks", "infra_id", ("min", "max")),
                                     ("infrastructure_costs", "infra_id", ("investment", "fom")),
                                     ("activity_volumes", "activity_name", ("value",))):
                if not con.execute("select count(*) from information_schema.tables where table_name = ?", [table]).fetchone()[0]:
                    continue
                for col in cols:
                    before = con.execute(f'select count(*) from {table} where period >= {S} and "{col}" is null').fetchone()[0]
                    con.execute(f"""
                        update {table} set "{col}" = (
                            select p."{col}" from {table} p
                            where p.{key} = {table}.{key} and p.period < {table}.period and p."{col}" is not null
                            order by p.period desc limit 1)
                        where period >= {S} and "{col}" is null
                    """)
                    after = con.execute(f'select count(*) from {table} where period >= {S} and "{col}" is null').fetchone()[0]
                    if before != after:
                        carried_fill[f"{table}.{col}"] = before - after
            carry_src = {"leg_carry_energy_prices": ("energy_prices", "activity_name, price", "activity_name, price"),
                         "leg_carry_emission_prices": ("emission_prices", "activity_name, price", "activity_name, price"),
                         "leg_carry_energy_ranges": ("energy_price_ranges", "activity_name, price_range_idx, price", "activity_name, price_range_idx, price"),
                         "leg_carry_generators": ("generator_indicators", "tech_id, nuf, capture_rate, cash_flow", "tech_id, nuf, capture_rate, cash_flow")}
            absent = [src for _, (src, _, _) in carry_src.items() if src not in sim_tables]
            if absent:
                raise ValueError(f"the Sim run lacks {absent}: it was run before leg mode existed; re-run it with the current Sim code to continue it as a leg.")
            for dst, (src, cols, _) in carry_src.items():
                con.execute(f"drop table if exists {dst}")
                con.execute(f"create table {dst} as select {cols} from sim_res.{src} where period = {P}")
            leg = {"prev": P, "decommissioning_matrix_rows": matrix_rows, "carried_forward_into_leg": carried_fill,
                   "carried": {dst: con.execute(f"select count(*) from {dst}").fetchone()[0] for dst in carry_src}}

        con.execute(f"delete from periods where period < {S} or period > {H}")
        con.execute("""
            update periods set period_order = sub.new_order
            from (select period, row_number() over (order by period) - 1 as new_order
                  from periods) sub
            where periods.period = sub.period
        """)
        period_grid = [r[0] for r in con.execute(
            "select period from periods order by period_order").fetchall()]

        return {
            "start": S,
            "harvest": H,
            "seeded_technologies": matched,
            "seeded_infrastructure": infra_matched,
            "dec_planned_cleared": decom_cleared,
            "period_grid": period_grid,
            "infrastructure_carried": infra_matched > 0,
            "source": "sim",
            "leg": leg,
            "fleet_vintage": {**vintage, "inherited_rows": vintage_prior, "added_rows": vintage_added,
                              "source": ("technology_investments" if "technology_investments" in sim_tables else "none (Sim DB has no technology_investments)")
                                        + (" + infrastructure_investments" if "infrastructure_investments" in sim_tables else " (no infrastructure_investments: pipes and cables stay free)")},
        }
    finally:
        con.close()
