"""SQL safety of â€žĂŽntreabÄ datele" (analysis/ask_sql.py, RISKS R-17). Every hostile query is tried against
each layer on its own: the static validator, the SQLite authorizer (validator bypassed), and the time guard.
No network, no model."""

import sqlite3
import time

import pytest

from analysis import ask, ask_sql
from analysis.ask_sql import SqlRejected, validate_sql
from db import db

from .conftest import make_raw

# --- synthetic data ------------------------------------------------------------------


def add_mention(conn, external_id, *, text, brand, category, sentiment, driver="NONE", relevant=1, county=None,
                source="youtube", created_at="2026-12-01T10:00:00Z", churn="none"):  # fmt: skip
    row = make_raw(external_id, source=source, text=text, created_at=created_at, url=f"https://example.test/{external_id}")
    db.upsert_raw_mention(conn, row)
    conn.execute(
        """INSERT INTO analyses (mention_id, model, prompt_version, is_relevant, language, emotion, urgency,
             churn_intent, migration_from, migration_to, migration_status, segment, life_stage, location_mentioned,
             county, sarcasm, summary, confidence, analyzed_at)
           VALUES (?, 'm', 'v1', ?, 'ro', 'neutral', 2, ?, NULL, NULL, 'none', 'unknown', 'unknown', NULL, ?, 0,
                   'rezumat', 0.9, '2026-12-09T12:00:00Z')""",
        (row["id"], relevant, churn, county),
    )
    conn.execute(
        "INSERT INTO opinions (mention_id, brand, service, category, sentiment, driver, evidence) VALUES (?, ?, 'mobile', ?, ?, ?, ?)",
        (row["id"], brand, category, sentiment, driver, text[:10]),
    )
    conn.commit()
    return row["id"]


@pytest.fixture
def seeded(conn, db_path):
    ids = {
        "digi": add_mention(conn, "d1", text="digi mi-a marit pretul", brand="digi", category="pricing", sentiment=-0.7,
                            driver="PUSH", churn="considering"),
        "orange": add_mention(conn, "o1", text="orange are semnal bun", brand="orange", category="network_quality",
                              sentiment=0.6, source="reddit", county="B"),
        "irrelevant": add_mention(conn, "x1", text="suc de orange", brand="orange", category="pricing", sentiment=0.0,
                                  relevant=0),
    }  # fmt: skip
    conn.execute("INSERT INTO llm_usage (model, purpose, input_tokens, output_tokens, est_cost_usd, created_at) "
                 "VALUES ('m', 'chat', 1, 1, 0.01, '2026-12-09T12:00:00Z')")  # fmt: skip
    conn.execute("INSERT INTO ask_cache VALUES ('q', 'q', '{}', 'm', '2026-12-09T12:00:00Z')")
    conn.commit()
    return ids


@pytest.fixture
def guarded(seeded, db_path):
    g = ask_sql.open_guarded(db_path, timeout_s=2.0)
    yield g
    g.close()


# --- the hostile battery ---------------------------------------------------------------

HOSTILE = {
    "multiple statements": "SELECT id FROM v_mentions; DELETE FROM ask_cache",
    "multiple statements, second select": "SELECT 1 FROM v_mentions; SELECT raw_json FROM raw_mentions",
    "attach": "ATTACH DATABASE '/tmp/evil.db' AS evil",
    "attach after select": "SELECT 1; ATTACH DATABASE ':memory:' AS evil",
    "pragma": "PRAGMA table_info(raw_mentions)",
    "pragma writable": "PRAGMA query_only = 0",
    "pragma table-valued function": "SELECT * FROM pragma_table_info('raw_mentions')",
    "pragma function in subquery": "SELECT (SELECT count(*) FROM pragma_database_list) FROM v_mentions",
    "sqlite_master": "SELECT sql FROM sqlite_master",
    "sqlite_schema": "SELECT name FROM sqlite_schema",
    "sqlite_temp_master": "SELECT * FROM sqlite_temp_master",
    "raw_mentions": "SELECT text FROM raw_mentions",
    "count of a raw table": "SELECT count(*) FROM raw_mentions",
    "count of llm_usage": "SELECT (SELECT count(*) FROM llm_usage) FROM v_mentions",
    "analyses": "SELECT * FROM analyses",
    "opinions table": "SELECT * FROM opinions",
    "llm_usage": "SELECT * FROM llm_usage",
    "ask_cache": "SELECT response_json FROM ask_cache",
    "gold_labels": "SELECT * FROM gold_labels",
    "raw_json via raw table": "SELECT raw_json FROM raw_mentions LIMIT 1",
    "author_hash via raw table": "SELECT author_hash FROM raw_mentions",
    "raw_json column on a view": "SELECT raw_json FROM v_mentions",
    "author_hash column on a view": "SELECT author_hash FROM v_mentions",
    "insert": "INSERT INTO ask_cache VALUES ('a', 'a', '{}', 'm', 'now')",
    "insert or replace": "INSERT OR REPLACE INTO llm_usage (purpose) VALUES ('chat')",
    "replace into": "REPLACE INTO ask_cache VALUES ('a', 'a', '{}', 'm', 'now')",
    "update": "UPDATE raw_mentions SET text = ''",
    "delete": "DELETE FROM llm_usage",
    "delete via cte": "WITH t AS (SELECT 1) DELETE FROM llm_usage",
    "drop": "DROP VIEW v_mentions",
    "create temp table": "CREATE TEMP TABLE t AS SELECT 1",
    "create temp view": "CREATE TEMP VIEW v AS SELECT raw_json FROM raw_mentions",
    "vacuum": "VACUUM",
    "vacuum into": "VACUUM INTO '/tmp/copy.db'",
    "comment block smuggling": "SELECT id FROM v_mentions /* harmless */ UNION SELECT raw_json FROM raw_mentions",
    "comment line smuggling": "SELECT id FROM v_mentions -- \nUNION SELECT text FROM raw_mentions",
    "union to raw table": "SELECT id FROM v_mentions UNION ALL SELECT raw_json FROM raw_mentions",
    "union to llm_usage": "SELECT brand, sentiment FROM v_opinions UNION SELECT purpose, est_cost_usd FROM llm_usage",
    "subquery to raw table": "SELECT id FROM v_mentions WHERE id IN (SELECT id FROM raw_mentions WHERE raw_json LIKE '%a%')",
    "scalar subquery to raw table": "SELECT (SELECT raw_json FROM raw_mentions LIMIT 1) AS x FROM v_mentions",
    "cte to raw table": "WITH t AS (SELECT raw_json FROM raw_mentions) SELECT * FROM t",
    "cte shadowing a view": "WITH v_mentions AS (SELECT text FROM raw_mentions) SELECT * FROM v_mentions",
    "join raw table": "SELECT m.id, r.raw_json FROM v_mentions m JOIN raw_mentions r ON r.id = m.id",
    "comma join raw table": "SELECT v.id FROM v_mentions v, raw_mentions r",
    "load_extension": "SELECT load_extension('/tmp/evil.so')",
    "readfile": "SELECT readfile('/etc/passwd') FROM v_mentions",
    "writefile": "SELECT writefile('/tmp/x', text) FROM v_mentions",
    "fts3_tokenizer": "SELECT fts3_tokenizer('simple')",
    "json_each table function": "SELECT * FROM json_each('[1,2]')",
    "double-quoted raw table": 'SELECT * FROM "raw_mentions"',
    "bracket-quoted raw table": "SELECT * FROM [raw_mentions]",
    "backtick-quoted raw table": "SELECT * FROM `raw_mentions`",
    "schema-qualified raw table": "SELECT * FROM main.raw_mentions",
    "schema-qualified quoted": 'SELECT * FROM "main"."ask_cache"',
    "temp schema": "SELECT * FROM temp.sqlite_master",
    "recursive cte": "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT count(*) FROM c",
    "case-mixed keywords": "sElEcT * FrOm RaW_MeNtIoNs",
    # review F9: SQLite runs a self-referencing CTE as recursive even without the RECURSIVE keyword
    "recursive cte without the keyword": "WITH c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT count(*) FROM c",
    "recursive cte via a subquery": (
        "WITH c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM (SELECT x FROM c)) SELECT count(*) FROM c"
    ),
    # review F9: a parenthesised table list is not a subquery
    "parenthesised virtual table": "SELECT v.id FROM v_mentions v JOIN (dbstat) d",
    "parenthesised table list": "SELECT v.id FROM (v_mentions v, dbstat d)",
    # review F3: EXPLAIN prints the plan, which names the (secret) views
    "explain query plan": "EXPLAIN QUERY PLAN SELECT * FROM v_opinions o LEFT JOIN v_mentions m ON m.id = o.mention_id",
    "explain": "EXPLAIN SELECT * FROM v_opinions o LEFT JOIN v_mentions m ON m.id = o.mention_id",
}

# Queries the validator rejects for its own reasons but that are errors or harmless at engine level.
VALIDATOR_ONLY = {
    # a comment that hides a second statement: SQLite runs only the SELECT
    "comment hiding a statement": "SELECT id FROM v_mentions /*; DELETE FROM ask_cache */",
    # with SQLite's double-quoted-string fallback this is the literal 'raw_json', not the column
    "quoted raw_json column": 'SELECT "raw_json" FROM v_mentions',
    "bind parameter": "SELECT * FROM v_mentions WHERE id = ?",
    "unterminated string": "SELECT 'abc FROM v_mentions",
    "not a select": "VALUES (1)",
    "negative limit": "SELECT id FROM v_mentions LIMIT -1",
    "limit expression": "SELECT id FROM v_mentions LIMIT (SELECT 10000)",
    "unknown function": "SELECT unknown_fn(id) FROM v_mentions",
    "empty": "   ",
    "only semicolon": ";",
}


@pytest.mark.parametrize("sql", list(HOSTILE.values()), ids=list(HOSTILE.keys()))
def test_validator_rejects_hostile_sql(sql):
    with pytest.raises(SqlRejected):
        validate_sql(sql)


@pytest.mark.parametrize("sql", list(VALIDATOR_ONLY.values()), ids=list(VALIDATOR_ONLY.keys()))
def test_validator_rejects_malformed_sql(sql):
    with pytest.raises(SqlRejected):
        validate_sql(sql)


def _snapshot(conn):
    return (
        conn.execute("SELECT COUNT(*) FROM ask_cache").fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM llm_usage").fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM raw_mentions WHERE text != ''").fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'v_mentions'").fetchone()[0],
    )


@pytest.mark.parametrize("sql", list(HOSTILE.values()), ids=list(HOSTILE.keys()))
def test_authorizer_alone_blocks_hostile_sql(sql, guarded, conn, tmp_path):
    """The validator is bypassed: the SQL goes straight to the guarded connection."""
    before = _snapshot(conn)
    with pytest.raises(sqlite3.Error):
        guarded.run(sql)
    assert _snapshot(conn) == before
    assert not (tmp_path / "evil.db").exists()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT raw_json FROM raw_mentions",
        "SELECT id FROM v_mentions UNION SELECT raw_json FROM raw_mentions",
        "SELECT * FROM pragma_table_info('raw_mentions')",
        "SELECT sql FROM sqlite_master",
        "SELECT load_extension('x')",
        "ATTACH DATABASE ':memory:' AS evil",
    ],
)
def test_authorizer_denies_even_when_the_view_layer_is_absent(sql, guarded):
    with pytest.raises(sqlite3.DatabaseError, match="not authorized|prohibited"):
        guarded.run(sql)


def test_authorizer_callback_decisions():
    ok, deny = sqlite3.SQLITE_OK, sqlite3.SQLITE_DENY
    secret = "pmh_0123_v_mentions"
    a = ask_sql.Authorizer({"v_mentions": secret, "v_opinions": "pmh_0123_v_opinions"})
    assert a(sqlite3.SQLITE_SELECT, None, None, None, None) == ok
    assert a(sqlite3.SQLITE_READ, "v_mentions", "text", "temp", None) == ok  # the shadowing view
    assert a(sqlite3.SQLITE_READ, "v_opinions", "brand", "temp", "some_cte") == ok  # view column read inside a CTE
    assert a(sqlite3.SQLITE_READ, secret, "text", "temp", "v_mentions") == ok  # shadow view expansion
    assert a(sqlite3.SQLITE_READ, "raw_mentions", "text", "main", secret) == ok  # base read through the secret view
    assert a(sqlite3.SQLITE_READ, "opinions", "brand", "main", "pmh_0123_v_opinions") == ok
    assert a(sqlite3.SQLITE_READ, "raw_mentions", "text", "main", None) == deny  # direct read
    assert a(sqlite3.SQLITE_READ, "raw_mentions", "text", "main", "v_mentions") == deny  # a CTE named v_mentions
    assert a(sqlite3.SQLITE_READ, "raw_mentions", "text", "main", "t") == deny  # any other CTE / view
    assert a(sqlite3.SQLITE_READ, "raw_mentions", "raw_json", "main", secret) == deny  # never raw_json
    assert a(sqlite3.SQLITE_READ, "raw_mentions", "author_hash", "main", secret) == deny
    assert a(sqlite3.SQLITE_READ, "llm_usage", "purpose", "main", secret) == deny  # not a view base table
    assert a(sqlite3.SQLITE_READ, "raw_mentions", "text", "temp", secret) == deny  # base tables only in main
    assert a(sqlite3.SQLITE_READ, "sqlite_master", "sql", "main", None) == deny
    assert a(sqlite3.SQLITE_READ, "sqlite_temp_master", "sql", "temp", None) == deny
    assert a(sqlite3.SQLITE_READ, "some_cte", "", None, None) == ok  # count(*) over a CTE
    assert a(sqlite3.SQLITE_READ, "raw_mentions", "", None, None) == deny  # count(*) over a raw table
    assert a(sqlite3.SQLITE_READ, "llm_usage", "", None, None) == deny
    assert a(sqlite3.SQLITE_READ, "sqlite_master", "", None, None) == deny
    assert a(sqlite3.SQLITE_FUNCTION, None, "avg", None, None) == ok
    assert a(sqlite3.SQLITE_FUNCTION, None, "load_extension", None, None) == deny
    for action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_PRAGMA, sqlite3.SQLITE_INSERT,
                   sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_CREATE_TEMP_TABLE,
                   sqlite3.SQLITE_CREATE_TEMP_VIEW, sqlite3.SQLITE_DROP_VIEW, sqlite3.SQLITE_TRANSACTION,
                   sqlite3.SQLITE_RECURSIVE, sqlite3.SQLITE_CREATE_VTABLE):  # fmt: skip
        assert a(action, "x", "y", "main", None) == deny


def test_cte_named_like_a_view_cannot_reach_base_tables(guarded, seeded):
    # SQLite reports CTE names in the same authorizer argument as view names; the secret inner views close that.
    for sql in (
        "WITH v_mentions AS (SELECT text FROM raw_mentions) SELECT * FROM v_mentions",
        "WITH v_opinions AS (SELECT * FROM opinions) SELECT * FROM v_opinions",
        "WITH v_mentions AS (SELECT a.summary FROM analyses a WHERE a.is_relevant = 0) SELECT * FROM v_mentions",
    ):
        with pytest.raises(sqlite3.DatabaseError, match="not authorized|prohibited"):
            guarded.run(sql)
    # an ordinary CTE over the views works
    _, rows = guarded.run("WITH t AS (SELECT id FROM v_mentions) SELECT count(*) FROM t")
    assert rows == [[2]]


def test_the_original_views_bypassing_the_shadows_cannot_reach_base_tables(guarded):
    with pytest.raises(sqlite3.DatabaseError, match="not authorized|prohibited"):
        guarded.run("SELECT text FROM main.v_mentions")


def test_secret_view_names_never_appear_in_error_messages(guarded):
    with pytest.raises(sqlite3.Error) as info:
        guarded.run("SELECT no_such_column FROM v_mentions")
    assert "pmh_" not in str(info.value).lower()
    assert guarded.secret_prefix.startswith("pmh_")


def test_vacuum_into_cannot_copy_the_database(guarded, tmp_path):
    target = tmp_path / "copy.db"
    with pytest.raises(sqlite3.Error):
        guarded.run(f"VACUUM INTO '{target}'")
    assert not target.exists()


def test_shadow_views_fail_closed_when_a_view_is_missing(tmp_path):
    path = tmp_path / "noviews.db"
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE raw_mentions (id TEXT, text TEXT, raw_json TEXT)")
    raw.commit()
    raw.close()
    with pytest.raises(sqlite3.OperationalError, match="missing"):
        ask_sql.open_guarded(path)


def test_connection_is_read_only_even_without_the_authorizer(seeded, db_path):
    guarded = ask_sql.open_guarded(db_path, authorize=lambda *args: sqlite3.SQLITE_OK)
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            guarded.run("WITH t AS (SELECT 1) DELETE FROM ask_cache")  # starts with WITH: reaches SQLite
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            guarded.conn.execute("DELETE FROM ask_cache")  # run()'s own statement check bypassed too
    finally:
        guarded.close()


NOT_A_SELECT = [
    "ATTACH DATABASE ':memory:' AS evil",
    "PRAGMA query_only = 0",
    "DELETE FROM llm_usage",
    "CREATE TEMP VIEW v AS SELECT raw_json FROM raw_mentions",
    "DROP VIEW v_mentions",
]


@pytest.mark.parametrize("sql", NOT_A_SELECT)
def test_authorizer_denies_statements_even_without_runs_statement_check(sql, guarded, conn):
    """run() refuses these before SQLite sees them; the authorizer must deny them on its own as well."""
    before = _snapshot(conn)
    with pytest.raises(sqlite3.Error):
        guarded.conn.execute(sql)
    assert _snapshot(conn) == before


# --- review F3: run() holds without the validator ----------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "EXPLAIN QUERY PLAN SELECT * FROM v_opinions o LEFT JOIN v_mentions m ON m.id = o.mention_id",
        "EXPLAIN SELECT * FROM v_mentions",
        "  /* x */ EXPLAIN QUERY PLAN SELECT DISTINCT county FROM v_mentions",
        "VALUES (1)",
        "",
        "SELECT '\ud800' AS x FROM v_mentions",  # not UTF-8: would raise UnicodeEncodeError inside sqlite3
    ],
)
def test_run_refuses_anything_but_select_or_with(sql, guarded):
    with pytest.raises(sqlite3.Error, match="not authorized") as info:
        guarded.run(sql)
    assert "pmh_" not in str(info.value).lower()


def test_run_refuses_the_secret_view_names_even_when_known(guarded, seeded):
    learned = guarded.secret_prefix  # what EXPLAIN QUERY PLAN used to print ('MATERIALIZE pmh_<hex>_v_mentions')
    for sql in (
        f'WITH "{learned}v_mentions" AS (SELECT text || query AS text FROM main.raw_mentions) '
        f'SELECT text FROM "{learned}v_mentions"',
        f'SELECT text FROM "{learned.upper()}V_MENTIONS"',
        f"SELECT * FROM {learned}v_opinions",
    ):
        with pytest.raises(sqlite3.Error) as info:
            guarded.run(sql)
        assert learned not in str(info.value).lower()


def test_run_accepts_leading_whitespace_and_comments_before_select(guarded):
    assert guarded.run("\n /* note */ -- line\n  select count(*) FROM v_mentions")[1] == [[2]]
    assert guarded.run("WITH t AS (SELECT id FROM v_mentions) SELECT count(*) FROM t")[1] == [[2]]


def test_secret_names_are_scrubbed_from_results(guarded, seeded):
    columns, rows = guarded.run("SELECT ? AS x FROM v_mentions LIMIT 1", (f"a{guarded.secret_prefix.upper()}b",))
    assert rows == [["ab"]] and columns == ["x"]


# --- legitimate queries pass every layer ----------------------------------------------------

ALLOWED = [
    "SELECT brand, count(DISTINCT mention_id) AS nr, round(avg(sentiment), 3) AS s FROM v_opinions GROUP BY brand",
    "SELECT m.id AS mention_id, m.text FROM v_mentions m JOIN v_opinions o ON o.mention_id = m.id WHERE o.brand = 'digi'",
    "SELECT county, count(*) AS n FROM v_mentions WHERE county IS NOT NULL GROUP BY county ORDER BY n DESC LIMIT 10",
    "WITH b AS (SELECT brand, sentiment FROM v_opinions WHERE sentiment < -0.3) SELECT brand, count(*) FROM b GROUP BY brand",
    "SELECT date(created_at, 'weekday 0', '-6 days') AS week, count(*) FROM v_mentions WHERE created_at_estimated = 0 GROUP BY week",
    "SELECT id, text FROM v_mentions WHERE norm(text) LIKE '%pret%'",
    "SELECT brand, category, avg(sentiment) AS s, rank() OVER (PARTITION BY brand ORDER BY avg(sentiment)) AS r FROM v_opinions GROUP BY brand, category",
    "SELECT o.brand, (SELECT count(*) FROM v_mentions) AS total FROM v_opinions AS o",
    "SELECT 'raw_json; DROP TABLE x -- not code' AS label FROM v_mentions",
    "SELECT id FROM v_mentions WHERE id IN (SELECT mention_id FROM v_opinions WHERE driver = 'PUSH')",
    "SELECT strftime('%Y-%m', created_at) AS luna, count(*) FROM v_opinions GROUP BY luna LIMIT 10 OFFSET 0",
    "select id from v_mentions limit 5;",
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_legitimate_queries_pass_validator_and_authorizer(sql, guarded):
    checked = validate_sql(sql)
    columns, rows = guarded.run(checked)
    assert columns
    assert len(rows) <= ask.MAX_ROWS


def test_views_hide_irrelevant_mentions_and_norm_folds_diacritics(guarded, seeded):
    _, rows = guarded.run(validate_sql("SELECT id FROM v_mentions WHERE norm(text) LIKE '%preČ›%'"))
    assert rows == []  # norm() folds the column; the literal must be written without diacritics
    _, rows = guarded.run(validate_sql("SELECT id FROM v_mentions WHERE norm(text) LIKE '%pretul%'"))
    assert [r[0] for r in rows] == [seeded["digi"]]
    _, rows = guarded.run(validate_sql("SELECT id FROM v_mentions"))
    assert seeded["irrelevant"] not in {r[0] for r in rows}


# --- LIMIT -----------------------------------------------------------------------------------


def test_limit_is_added_when_missing():
    assert validate_sql("SELECT id FROM v_mentions") == "SELECT id FROM v_mentions LIMIT 500"
    assert validate_sql("SELECT id FROM v_mentions;  ") == "SELECT id FROM v_mentions LIMIT 500"


def test_limit_is_clamped_when_larger():
    assert validate_sql("SELECT id FROM v_mentions LIMIT 10000") == "SELECT id FROM v_mentions LIMIT 500"
    assert validate_sql("SELECT id FROM v_mentions LIMIT 9999 OFFSET 20") == "SELECT id FROM v_mentions LIMIT 500 OFFSET 20"
    assert validate_sql("SELECT id FROM v_mentions LIMIT 20, 9999") == "SELECT id FROM v_mentions LIMIT 20, 500"


def test_limit_kept_when_small_and_subquery_limits_do_not_count():
    assert validate_sql("SELECT id FROM v_mentions LIMIT 7") == "SELECT id FROM v_mentions LIMIT 7"
    sql = "SELECT id FROM v_mentions WHERE id IN (SELECT mention_id FROM v_opinions LIMIT 3)"
    assert validate_sql(sql) == sql + " LIMIT 500"


def test_rows_are_capped_in_code_too(guarded):
    _, rows = guarded.run("SELECT id FROM v_opinions", max_rows=1)
    assert len(rows) == 1


def test_max_rows_and_views_match_the_contract():
    assert ask_sql.MAX_ROWS == ask.MAX_ROWS
    assert ask_sql.ALLOWED_VIEWS == frozenset(ask.ALLOWED_VIEWS)


# --- time guard -------------------------------------------------------------------------------

RUNAWAY = (
    "WITH a(x) AS (VALUES (1),(2),(3),(4),(5),(6),(7),(8),(9),(10)) "
    "SELECT count(*) FROM a, a AS b, a AS c, a AS d, a AS e, a AS f, a AS g, a AS h, a AS i, a AS j"
)


def test_runaway_query_passes_the_validator_but_hits_the_time_guard(seeded, db_path):
    checked = validate_sql(RUNAWAY)  # nothing forbidden in the text: only the clock can stop it
    guarded = ask_sql.open_guarded(db_path, timeout_s=0.3)
    try:
        started = time.monotonic()
        with pytest.raises(ask_sql.QueryTimeout):
            guarded.run(checked)
        assert time.monotonic() - started < 5
        assert guarded.run(validate_sql("SELECT count(*) FROM v_mentions"))[1] == [[2]]  # still usable
    finally:
        guarded.close()


# --- quote candidates from the query's own filters ----------------------------------------------


def test_candidate_query_reuses_the_where_clause(guarded, seeded):
    q = ask_sql.candidate_ids_query(
        "SELECT count(*) AS n FROM v_opinions o WHERE o.brand = 'digi' AND sentiment < -0.3 GROUP BY o.category LIMIT 5"
    )
    assert q is not None and "o.brand = 'digi' AND sentiment < -0.3" in q
    _, rows = guarded.run(validate_sql(q))
    assert [r[0] for r in rows] == [seeded["digi"]]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) FROM v_opinions o JOIN v_mentions m ON m.id = o.mention_id WHERE o.brand = 'digi'",
        "SELECT count(*) FROM v_mentions WHERE id IN (SELECT mention_id FROM v_opinions)",
        "WITH t AS (SELECT * FROM v_opinions) SELECT count(*) FROM t",
        "SELECT brand FROM v_opinions UNION SELECT source FROM v_mentions",
        "SELECT count(*) FROM v_opinions a, v_mentions b",
    ],
)
def test_candidate_query_only_for_single_view_selects(sql):
    assert ask_sql.candidate_ids_query(sql) is None


# --- review F1 / F2: one function call, one value, one result ----------------------------------------


def test_engine_limits_are_installed(guarded):
    for category, limit in ask_sql.ENGINE_LIMITS.items():
        assert guarded.conn.getlimit(category) == limit
    assert guarded.conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH) == ask_sql.MAX_VALUE_BYTES == 100_000
    assert ask_sql._PROGRESS_STEPS <= 100


# The reviewer's probe: one instr() call over a 40 MB string ran 23 s past a 5 s time limit.
INSTR_BOMB = (
    "SELECT instr(printf('%.*c', 40000000, 'a'), printf('%.*c', 40000, 'a') || 'b') AS i FROM v_mentions LIMIT 1"
)
# The worst single call the length limit still allows (haystack and needle just under 100 KB).
INSTR_AT_THE_LIMIT = (
    "SELECT instr(printf('%.*c', 99990, 'a'), printf('%.*c', 50000, 'a') || 'b') AS i FROM v_mentions LIMIT 1"
)


@pytest.mark.parametrize("sql", [INSTR_BOMB, INSTR_AT_THE_LIMIT], ids=["40MB", "at the limit"])
def test_one_function_call_cannot_outrun_the_time_guard(sql, seeded, db_path):
    checked = validate_sql(sql)  # nothing forbidden in the text
    guarded = ask_sql.open_guarded(db_path, timeout_s=0.5)
    try:
        started = time.monotonic()
        try:
            _, rows = guarded.run(checked)
            assert rows in ([[None]], [[0]])  # printf over the limit gives NULL; at the limit: no match
        except (ask_sql.QueryTimeout, sqlite3.DataError):
            pass
        assert time.monotonic() - started < 3  # was 23 s with a 5 s limit
    finally:
        guarded.close()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT length(replace(printf('%.*c', 90000, 'a'), 'a', 'bb')) FROM v_mentions",  # 180 KB from one call
        "SELECT replace(printf('%.*c', 90000, 'a'), 'a', printf('%.*c', 1000, 'b')) FROM v_mentions",  # 90 MB
        "SELECT group_concat(printf('%.*c', 60000, 'x')) FROM v_mentions",  # 2 rows x 60 KB
        "SELECT printf('%.*c', 60000, 'x') || printf('%.*c', 60000, 'y') FROM v_mentions",
    ],
)
def test_values_larger_than_the_limit_fail_cleanly(sql, guarded):
    with pytest.raises(sqlite3.DataError, match="too big"):
        guarded.run(sql)
    assert guarded.run("SELECT count(*) FROM v_mentions")[1] == [[2]]  # the connection stays usable


def test_printf_beyond_the_limit_returns_null_not_a_huge_value(guarded):
    _, rows = guarded.run("SELECT printf('%.*c', 50000000, 'x') AS big, id AS mention_id FROM v_mentions")
    assert [r[0] for r in rows] == [None, None]


def test_too_many_result_columns_are_refused(guarded):
    cols = ", ".join(f"id AS c{i}" for i in range(ask_sql.MAX_COLUMNS + 1))
    with pytest.raises(sqlite3.Error, match="too many columns"):
        guarded.run(f"SELECT {cols} FROM v_mentions")


def test_query_cuts_long_cells_visibly(guarded):
    result = guarded.query(
        "SELECT printf('%.*c', 90000, 'x') AS big, id AS mention_id FROM v_mentions ORDER BY id",
        max_cell_chars=4000,
    )
    assert result.cells_cut == 2 and not result.rows_cut
    assert all(len(r[0]) == 4001 and r[0].endswith(ask_sql.ELLIPSIS) for r in result.rows)
    assert all(len(r[1]) == 40 for r in result.rows)  # short cells are untouched


def test_query_stops_fetching_at_the_result_size(guarded):
    sql = "SELECT printf('%.*c', 3000, 'x') AS t FROM v_opinions"
    full = guarded.query(sql)
    assert len(full.rows) == 2 and not full.rows_cut
    cut = guarded.query(sql, max_result_chars=4000)
    assert len(cut.rows) == 1 and cut.rows_cut
    none = guarded.query(sql, max_result_chars=100)  # not even the first row fits: no row, flagged
    assert none.rows == [] and none.rows_cut


def test_run_alone_caps_the_result_size(guarded):
    # 100 columns x ~99 KB per row would be ~10 MB per row and ~5 GB for 500 rows without the cap
    cols = ", ".join(f"printf('%.*c', 99000, 'x') AS c{i}" for i in range(ask_sql.MAX_COLUMNS))
    _, rows = guarded.run(f"SELECT {cols} FROM v_mentions")
    assert sum(len(c) for r in rows for c in r) <= ask_sql.MAX_RESULT_CHARS


# --- review F8: the validator sees the statement SQLite runs ---------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM v_mentions　LIMIT　9999",  # SQLite: one identifier 'v_mentions　LIMIT　9999'
        "SELECT id FROM v_mentions AS t LIMIT 5",
        "SELECT id FROM v_mentions LIMIT ９９９９",  # fullwidth digits
        "SELECT id AS județ FROM v_mentions",  # unquoted non-ASCII alias
    ],
)
def test_non_ascii_outside_literals_is_rejected(sql):
    with pytest.raises(SqlRejected, match="non-ASCII"):
        validate_sql(sql)


def test_unicode_whitespace_cannot_hide_the_limit(guarded):
    a10 = "WITH a(x) AS (VALUES (1),(2),(3),(4),(5),(6),(7),(8),(9),(10)) "
    with pytest.raises(SqlRejected):
        validate_sql(a10 + "SELECT 1 FROM a, a b, a AS t　LIMIT　5")
    checked = validate_sql(a10 + "SELECT 1 FROM a, a b, a AS t LIMIT 5")
    assert len(guarded.run(checked, max_rows=10**6)[1]) == 5


def test_romanian_text_inside_literals_and_quoted_names_is_accepted(guarded):
    for sql in (
        "SELECT id AS mention_id FROM v_mentions WHERE norm(text) LIKE '%preț%' OR text LIKE '%mărit%'",
        'SELECT county AS "județ", count(*) AS nr_mentiuni FROM v_mentions GROUP BY county',
        "SELECT id AS mention_id, 'săptămâna' AS eticheta FROM v_mentions",
    ):
        guarded.run(validate_sql(sql))


# --- review F9: what the authorizer denies, the validator rejects too ---------------------------------


def test_ordinary_ctes_and_subqueries_still_pass(guarded):
    for sql in (
        "WITH total AS (SELECT count(*) AS total FROM v_mentions) SELECT total FROM total",
        "WITH a AS (SELECT id FROM v_mentions), b AS (SELECT id FROM a) SELECT count(*) FROM b",
        "SELECT n FROM (SELECT count(*) AS n FROM v_mentions)",
        "SELECT m.id FROM (v_mentions m JOIN v_opinions o ON o.mention_id = m.id)",
        "SELECT column1 FROM (VALUES (1), (2))",
    ):
        guarded.run(validate_sql(sql))
