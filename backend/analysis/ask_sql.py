"""SQL safety for „Întreabă datele" (docs/ARHITECTURE.md §9, RISKS R-17). No network, no model.

Three independent layers; each one alone must stop a hostile query:

1. `validate_sql()` - static check of the generated text: one statement, SELECT (or a plain WITH ... SELECT),
   no comments, no parameters, only `v_mentions` / `v_opinions` (or CTEs built on them) as row sources, no
   other table / schema / pragma / sqlite_* name anywhere, no `raw_json` / `author_hash`, functions only from
   ALLOWED_FUNCTIONS, `LIMIT` <= MAX_ROWS (added when absent, clamped when larger). It mainly gives the model
   a precise error for its one retry; it is not what guarantees safety.
2. `Authorizer` - installed with `sqlite3.Connection.set_authorizer` on the connection that runs the SQL:
   SQLite asks it about every table/column read and every function while it compiles the statement, after
   views and CTEs are expanded, so text tricks (quoting, comments, aliasing, CTEs named like a view) cannot
   get around it. See its docstring for exactly what is allowed and why the views are shadowed.
3. `open_guarded()` - the connection is opened read-only (`mode=ro`) and carries a progress handler that
   interrupts any statement running longer than the time limit (cross joins, runaway expressions), plus
   SQLite limits (`ENGINE_LIMITS`) that bound what ONE function call can cost, because the progress handler
   only runs between VM instructions: no string/blob/row above MAX_VALUE_BYTES (bounds printf / replace /
   instr / group_concat and every value a row can carry), short LIKE/GLOB patterns, at most MAX_COLUMNS
   result columns. `GuardedConnection.query()` also refuses anything that is not a SELECT / WITH statement
   or that names the secret views, fetches row by row and caps cell and result size.

A value that would exceed MAX_VALUE_BYTES makes the statement fail with `sqlite3.DataError` ("string or
blob too big"); `printf` returns NULL instead. That includes a stored mention text above the limit (only
the statements that read that text fail) and `group_concat` over many rows: `ask()` turns it into retry
feedback for the model, then AskRejected - never a 500.
"""

from __future__ import annotations

import math
import re
import secrets
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from db import db

MAX_ROWS = 500  # same value as analysis.ask.MAX_ROWS (kept here to avoid a circular import; checked in tests)
ALLOWED_VIEWS = frozenset({"v_mentions", "v_opinions"})
# Tables SQLite reads *through* the two views (reported by the authorizer with the view as 5th argument).
VIEW_BASE_TABLES = frozenset({"raw_mentions", "analyses", "opinions"})
FORBIDDEN_COLUMNS = frozenset({"raw_json", "author_hash"})
# Every table of the contract schema except the views; any of these names in the SQL text is rejected.
FORBIDDEN_NAMES = frozenset({
    "raw_mentions", "analyses", "opinions", "alerts", "collection_runs", "llm_usage", "gold_labels",
    "eval_predictions", "collect_requests", "ask_cache", "sqlite_master", "sqlite_schema",
    "sqlite_temp_master", "sqlite_temp_schema", "sqlite_sequence", "sqlite_stat1", "sqlite_stat4",
}) | FORBIDDEN_COLUMNS  # fmt: skip
FORBIDDEN_PREFIXES = ("sqlite_", "pragma_", "pmh_", "fts", "json_each", "json_tree")
SCHEMA_NAMES = frozenset({"main", "temp", "temporary"})

# Scalar, aggregate, window, date/time and math functions a read-only analytical query may call.
# `norm` is registered by `open_guarded()` (lowercase, diacritics removed: db.normalize_text).
ALLOWED_FUNCTIONS = frozenset({
    # aggregates
    "count", "sum", "total", "avg", "min", "max", "group_concat", "string_agg",
    # window
    "row_number", "rank", "dense_rank", "percent_rank", "cume_dist", "ntile", "lag", "lead",
    "first_value", "last_value", "nth_value",
    # core scalar
    "abs", "coalesce", "ifnull", "iif", "if", "nullif", "length", "lower", "upper", "trim", "ltrim", "rtrim",
    "substr", "substring", "replace", "instr", "round", "printf", "format", "typeof", "like", "glob",
    "concat", "concat_ws", "char", "unicode", "sign",
    # date / time
    "date", "time", "datetime", "julianday", "strftime", "unixepoch", "timediff",
    # math
    "ceil", "ceiling", "floor", "sqrt", "pow", "power", "log", "log10", "log2", "ln", "exp", "mod", "pi",
    # registered here
    "norm",
})  # fmt: skip

STATEMENT_DENYLIST = frozenset({
    "attach", "detach", "pragma", "vacuum", "insert", "update", "delete", "drop", "create", "alter",
    "reindex", "analyze", "begin", "commit", "rollback", "savepoint", "release", "recursive", "trigger",
    "virtual", "indexed", "returning", "upsert", "conflict",
})  # fmt: skip

# SQLite keywords (sqlite.org/lang_keywords.html). A keyword followed by "(" is not a function call.
SQL_KEYWORDS = frozenset("""
abort action add after all alter always analyze and as asc attach autoincrement before begin between by
cascade case cast check collate column commit conflict constraint create cross current current_date
current_time current_timestamp database default deferrable deferred delete desc detach distinct do drop
each else end escape except exclude exclusive exists explain fail filter first following for foreign from
full generated glob group groups having if ignore immediate in index indexed initially inner insert instead
intersect into is isnull join key last left like limit match materialized natural no not nothing notnull
null nulls of offset on or order others outer over partition plan pragma preceding primary query raise
range recursive references regexp reindex release rename replace restrict returning right rollback row rows
savepoint select set table temp temporary then ties to transaction trigger unbounded union unique update
using vacuum values view virtual when where window with without
""".split())

MAX_SQL_CHARS = 4000
QUERY_TIMEOUT_S = 5.0
_PROGRESS_STEPS = 100  # VM instructions between two time checks

# What one statement may build. The progress handler cannot interrupt a single function call, so these bound
# the worst call (measured in the dev container, SQLite 3.46: instr/replace on 100 KB ~0.04 s; the worst
# two-argument trim allowed by the limit ~1-2 s, because trim's character set is itself capped by it).
MAX_VALUE_BYTES = 100_000  # longest string / blob / row record (far above any real mention text)
MAX_LIKE_PATTERN = 1_000
MAX_COLUMNS = 100  # result columns (and columns of any table / index / ORDER BY); the schema has <= 27
MAX_COMPOUND_SELECT = 50
ENGINE_LIMITS = {
    sqlite3.SQLITE_LIMIT_LENGTH: MAX_VALUE_BYTES,
    sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH: MAX_LIKE_PATTERN,
    sqlite3.SQLITE_LIMIT_COLUMN: MAX_COLUMNS,
    sqlite3.SQLITE_LIMIT_COMPOUND_SELECT: MAX_COMPOUND_SELECT,
}
# Upper bound of what `GuardedConnection.query()` keeps in memory (sum of the cells' text lengths). Rows past
# it are not fetched. `ask()` passes tighter values (analysis.ask.ROW_CELL_CHARS / RESULT_CHARS).
MAX_RESULT_CHARS = 4_000_000
ELLIPSIS = "…"
_SQL_SPACE = " \t\n\v\f\r"  # SQLite's whitespace (sqlite3Isspace): ASCII only

_CLAUSE_END_FROM = frozenset({"where", "group", "having", "order", "limit", "window", "union", "intersect", "except"})


class SqlRejected(Exception):
    """The SQL is not acceptable. The message is English, short and safe to send back to the model."""


@dataclass(frozen=True)
class Token:
    kind: str  # word | ident (quoted identifier) | string | number | punct
    value: str  # lowercased for word/ident, raw otherwise
    start: int
    end: int


# --- tokenizer ---------------------------------------------------------------

_NUMBER = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|0[xX][0-9a-fA-F]+")


def _is_word_char(ch: str) -> bool:
    return ch.isascii() and (ch.isalnum() or ch == "_" or ch == "$")


def tokenize(sql: str) -> list[Token]:
    """Tokens of one SQLite statement. Comments and bind parameters are rejected (never needed here).

    Outside string literals and quoted identifiers only ASCII is accepted: SQLite treats every non-ASCII
    character (U+00A0, U+3000, ...) as part of an identifier, so reading it as whitespace or punctuation
    here would make the validator see a different statement (e.g. a different LIMIT) than SQLite runs."""
    tokens: list[Token] = []
    i, n = 0, len(sql)
    closers = {'"': '"', "`": "`", "[": "]"}
    while i < n:
        ch = sql[i]
        if ch in _SQL_SPACE:
            i += 1
            continue
        if not ch.isascii():
            raise SqlRejected(
                "non-ASCII characters are allowed only inside 'string literals'; write names and aliases in "
                "ASCII, without diacritics"
            )
        if sql.startswith("--", i) or sql.startswith("/*", i):
            raise SqlRejected("SQL comments are not allowed")
        if ch == "'":
            j = i + 1
            while True:
                k = sql.find("'", j)
                if k < 0:
                    raise SqlRejected("unterminated string literal")
                if k + 1 < n and sql[k + 1] == "'":
                    j = k + 2
                    continue
                break
            tokens.append(Token("string", sql[i : k + 1], i, k + 1))
            i = k + 1
            continue
        if ch in closers:
            close = closers[ch]
            j = i + 1
            name = []
            while True:
                k = sql.find(close, j)
                if k < 0:
                    raise SqlRejected("unterminated quoted identifier")
                name.append(sql[j:k])
                if close != "]" and k + 1 < n and sql[k + 1] == close:  # doubled quote inside the name
                    name.append(close)
                    j = k + 2
                    continue
                break
            tokens.append(Token("ident", "".join(name).lower(), i, k + 1))
            i = k + 1
            continue
        if ch in "?:@$" and not (ch == "$" and tokens and tokens[-1].end == i):
            raise SqlRejected("bind parameters are not allowed")
        m = _NUMBER.match(sql, i)
        if m and (ch.isdigit() or ch == "."):
            if m.end() < n and _is_word_char(sql[m.end()]):
                raise SqlRejected("malformed number")
            tokens.append(Token("number", m.group(0), i, m.end()))
            i = m.end()
            continue
        if _is_word_char(ch):
            j = i
            while j < n and _is_word_char(sql[j]):
                j += 1
            tokens.append(Token("word", sql[i:j].lower(), i, j))
            i = j
            continue
        two = sql[i : i + 2]
        if two in ("<=", ">=", "<>", "!=", "==", "||", "<<", ">>", "->"):
            if sql.startswith("->>", i):
                two = "->>"
            tokens.append(Token("punct", two, i, i + len(two)))
            i += len(two)
            continue
        tokens.append(Token("punct", ch, i, i + 1))
        i += 1
    return tokens


# --- static validation -------------------------------------------------------


def _is_name(tok: Token | None) -> bool:
    return tok is not None and (tok.kind == "ident" or (tok.kind == "word" and tok.value not in SQL_KEYWORDS))


def _cte_names(tokens: list[Token]) -> tuple[dict[str, tuple[int, int]], int]:
    """Names declared by a leading `WITH` (each with the token span of its own body) and the index of the main
    SELECT. Only the plain form is accepted: WITH name [(col, ...)] AS [NOT] [MATERIALIZED] (select ...) [, ...]
    SELECT ..."""
    names: dict[str, tuple[int, int]] = {}
    i = 1
    while True:
        tok = tokens[i] if i < len(tokens) else None
        if not _is_name(tok):
            raise SqlRejected("WITH must be followed by a CTE name (WITH RECURSIVE is not allowed)")
        assert tok is not None
        if tok.value in ALLOWED_VIEWS or tok.value in FORBIDDEN_NAMES:
            raise SqlRejected(f"a CTE may not be named {tok.value}")
        name = tok.value
        i += 1
        if i < len(tokens) and tokens[i].value == "(":  # column list
            i = _skip_parens(tokens, i)
        if i >= len(tokens) or tokens[i].value != "as":
            raise SqlRejected("malformed WITH clause")
        i += 1
        if i < len(tokens) and tokens[i].value == "not":
            i += 1
        if i < len(tokens) and tokens[i].value == "materialized":
            i += 1
        if i >= len(tokens) or tokens[i].value != "(":
            raise SqlRejected("malformed WITH clause")
        body_start = i
        i = _skip_parens(tokens, i)
        names[name] = (body_start, i)
        if i < len(tokens) and tokens[i].value == ",":
            i += 1
            continue
        break
    if i >= len(tokens) or tokens[i].value != "select":
        raise SqlRejected("only WITH ... SELECT is allowed")
    return names, i


def _skip_parens(tokens: list[Token], i: int) -> int:
    """Index just after the parenthesis group that opens at `i`."""
    depth = 0
    for j in range(i, len(tokens)):
        if tokens[j].kind == "punct" and tokens[j].value == "(":
            depth += 1
        elif tokens[j].kind == "punct" and tokens[j].value == ")":
            depth -= 1
            if depth == 0:
                return j + 1
    raise SqlRejected("unbalanced parentheses")


def _check_limit(sql: str, tokens: list[Token], max_rows: int) -> str:
    """The statement with a top-level `LIMIT n` where n <= max_rows (appended when absent)."""
    depth = 0
    limit_at = None
    for idx, tok in enumerate(tokens):
        if tok.kind == "punct" and tok.value == "(":
            depth += 1
        elif tok.kind == "punct" and tok.value == ")":
            depth -= 1
        elif depth == 0 and tok.kind == "word" and tok.value == "limit":
            limit_at = idx
    if limit_at is None:
        return f"{sql} LIMIT {max_rows}"
    rest = tokens[limit_at + 1 :]
    # Accepted forms: LIMIT n | LIMIT n OFFSET m | LIMIT m, n (offset first in the comma form)
    shapes_ok = (
        (len(rest) == 1 and rest[0].kind == "number")
        or (len(rest) == 3 and rest[0].kind == "number" and rest[1].value == "offset" and rest[2].kind == "number")
        or (len(rest) == 3 and rest[0].kind == "number" and rest[1].value == "," and rest[2].kind == "number")
    )
    if not shapes_ok or not all(t.value.isdigit() for t in rest if t.kind == "number"):
        raise SqlRejected("LIMIT must be a non-negative integer literal, optionally with an integer OFFSET")
    count_tok = rest[2] if len(rest) == 3 and rest[1].value == "," else rest[0]
    if int(count_tok.value) <= max_rows:
        return sql
    return f"{sql[: count_tok.start]}{max_rows}{sql[count_tok.end :]}"


def validate_sql(sql: str, *, max_rows: int = MAX_ROWS) -> str:
    """The SQL to run (LIMIT added or clamped), or SqlRejected with the reason."""
    if not isinstance(sql, str):
        raise SqlRejected("no SQL")
    text = sql.strip()
    while text.endswith(";"):  # one trailing semicolon is harmless; anything after one is not
        text = text[:-1].rstrip()
    if not text:
        raise SqlRejected("empty SQL")
    if len(text) > MAX_SQL_CHARS:
        raise SqlRejected(f"SQL longer than {MAX_SQL_CHARS} characters")
    if "\x00" in text:
        raise SqlRejected("NUL character in SQL")
    tokens = tokenize(text)
    if not tokens:
        raise SqlRejected("empty SQL")
    if any(t.kind == "punct" and t.value == ";" for t in tokens):
        raise SqlRejected("exactly one statement is allowed (found ';')")

    first = tokens[0]
    if first.kind != "word" or first.value not in ("select", "with"):
        raise SqlRejected("the statement must start with SELECT")
    ctes: dict[str, tuple[int, int]] = {}
    if first.value == "with":
        ctes, _ = _cte_names(tokens)

    allowed_sources = ALLOWED_VIEWS | set(ctes)
    depth = 0
    in_from: dict[int, bool] = {}
    expect_source = False
    table_list_paren = False
    for idx, tok in enumerate(tokens):
        nxt = tokens[idx + 1] if idx + 1 < len(tokens) else None
        if expect_source:
            expect_source = False
            if tok.kind == "punct" and tok.value == "(":
                # a subquery, or a parenthesised table list (`JOIN (dbstat) d`): then its first token is a source
                expect_source = table_list_paren = nxt is not None and nxt.value not in ("select", "with", "values")
            elif not (
                (tok.kind == "ident" or tok.kind == "word") and tok.value in allowed_sources
                and not (nxt is not None and nxt.value in (".", "("))
            ):  # fmt: skip
                raise SqlRejected(
                    f"only {', '.join(sorted(ALLOWED_VIEWS))} may be used as tables (found {tok.value!r})"
                )
            elif tok.value in ctes and ctes[tok.value][0] <= idx < ctes[tok.value][1]:
                raise SqlRejected("a CTE may not read from itself (recursive CTEs are not allowed)")
        if tok.kind == "word" and tok.value in STATEMENT_DENYLIST:
            raise SqlRejected(f"{tok.value.upper()} is not allowed")
        if tok.kind == "word" and tok.value == "replace" and not (nxt is not None and nxt.value == "("):
            raise SqlRejected("REPLACE is only allowed as the replace() function")
        if tok.kind in ("word", "ident"):
            name = tok.value
            if name in FORBIDDEN_NAMES or name.startswith(FORBIDDEN_PREFIXES) and name not in ALLOWED_FUNCTIONS:
                raise SqlRejected(f"{name!r} is not accessible; use only the views v_mentions and v_opinions")
            if name in SCHEMA_NAMES and nxt is not None and nxt.value == ".":
                raise SqlRejected("schema-qualified names are not allowed")
            if nxt is not None and nxt.kind == "punct" and nxt.value == "(":
                is_function = tok.kind == "ident" or name not in SQL_KEYWORDS
                if is_function and name not in ALLOWED_FUNCTIONS and name not in ctes:
                    raise SqlRejected(f"function {name}() is not allowed")
        if tok.kind == "punct" and tok.value == "(":
            depth += 1
            in_from[depth] = table_list_paren  # inside `FROM (a, b)` a comma introduces another source
            table_list_paren = False
        elif tok.kind == "punct" and tok.value == ")":
            in_from.pop(depth, None)
            depth -= 1
            if depth < 0:
                raise SqlRejected("unbalanced parentheses")
        elif tok.kind == "word" and tok.value == "from":
            in_from[depth] = True
            expect_source = True
        elif tok.kind == "word" and tok.value == "join":
            expect_source = True
        elif tok.kind == "word" and tok.value in _CLAUSE_END_FROM:
            in_from[depth] = False
        elif tok.kind == "punct" and tok.value == "," and in_from.get(depth):
            expect_source = True
    if expect_source:
        raise SqlRejected("FROM without a table")
    if depth != 0:
        raise SqlRejected("unbalanced parentheses")
    return _check_limit(text, tokens, max_rows)


# --- engine-level enforcement ------------------------------------------------


class Authorizer:
    """sqlite3 authorizer for the generated SQL.

    Why the secret names: SQLite reports in the authorizer's 5th argument the innermost view *or CTE*
    responsible for a read, so the 5th argument alone cannot tell the view `v_mentions` from a CTE the query
    names `v_mentions` (`WITH v_mentions AS (SELECT text FROM raw_mentions) ...` would look like a view
    expansion). `open_guarded()` therefore copies each view's own definition (from `sqlite_master`) into a
    TEMP view with a random per-connection name (`inner`), and shadows `v_mentions` / `v_opinions` with TEMP
    views that only `SELECT *` from it. Base tables may be read only through those secret names, which the
    SQL text cannot know.

    Allows exactly:
    - SQLITE_SELECT (the statement and every SELECT inside views, CTEs and subqueries);
    - SQLITE_READ of a column of `v_mentions` / `v_opinions` (from top-level SQL, a subquery or a CTE);
    - SQLITE_READ of a secret inner view (that is how the shadowing views expand);
    - SQLITE_READ of `raw_mentions` / `analyses` / `opinions` in the main schema only while SQLite expands a
      secret inner view (5th argument = its name);
    - SQLITE_READ of no column (empty name, no schema) of a name that is not a table/view of the database:
      that is how SQLite reports `count(*)` over a CTE or subquery;
    - SQLITE_FUNCTION for names in ALLOWED_FUNCTIONS.
    A read of `raw_json` / `author_hash` is denied in every context. Everything else is denied: ATTACH, DETACH,
    PRAGMA (also pragma_* table-valued functions), INSERT/UPDATE/DELETE, every CREATE/DROP/ALTER,
    transactions, RECURSIVE CTEs, every other table (sqlite_master, sqlite_temp_master, llm_usage, ...),
    virtual tables, and base-table reads from top-level SQL, from a CTE or through any other view.
    """

    def __init__(self, inner: dict[str, str], schema_names: frozenset[str] = frozenset()) -> None:
        self.inner = {k.lower(): v.lower() for k, v in inner.items()}  # public view -> secret inner view
        self.inner_names = frozenset(self.inner.values())
        # every table/view name in the database (main + temp); used to tell a CTE from a real table
        self.schema_names = frozenset(n.lower() for n in schema_names) | VIEW_BASE_TABLES | FORBIDDEN_NAMES

    def __call__(self, action: int, arg1: str | None, arg2: str | None, dbname: str | None, source: str | None) -> int:
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            table = (arg1 or "").lower()
            column = (arg2 or "").lower()
            via = (source or "").lower()
            if column in FORBIDDEN_COLUMNS:
                return sqlite3.SQLITE_DENY
            if table in ALLOWED_VIEWS or table in self.inner_names:
                return sqlite3.SQLITE_OK
            if table in VIEW_BASE_TABLES and dbname == "main" and via in self.inner_names:
                return sqlite3.SQLITE_OK
            # `count(*)` over a CTE or subquery: SQLite reports a read of no column, without a schema.
            # The same shape for a real table (`count(*) FROM raw_mentions`) stays denied.
            if column == "" and dbname is None and table not in self.schema_names and not table.startswith("sqlite_"):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            return sqlite3.SQLITE_OK if (arg2 or "").lower() in ALLOWED_FUNCTIONS else sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_DENY


def _norm(value: Any) -> str | None:
    return None if value is None else db.normalize_text(str(value))


class QueryTimeout(Exception):
    """The statement ran longer than the time limit and was interrupted."""


class _Deadline:
    def __init__(self) -> None:
        self.until: float | None = None
        self.hit = False

    def __call__(self) -> int:
        if self.until is not None and time.monotonic() > self.until:
            self.hit = True
            return 1  # non-zero: SQLite aborts the statement with SQLITE_INTERRUPT
        return 0


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    cells_cut: int = 0  # string cells shortened to max_cell_chars (they end with ELLIPSIS)
    rows_cut: bool = False  # the statement had more rows than were kept, because of max_result_chars


# Leading whitespace and comments, as SQLite skips them before the first keyword.
_LEADING_NOISE = re.compile(r"(?:[ \t\n\v\f\r]+|--[^\n]*(?:\n|\Z)|/\*.*?(?:\*/|\Z))*", re.DOTALL)
_FIRST_KEYWORD = re.compile(r"(select|with)(?![A-Za-z0-9_$]|[^\x00-\x7f])", re.IGNORECASE)


@dataclass
class GuardedConnection:
    conn: sqlite3.Connection
    deadline: _Deadline
    timeout_s: float
    secret_prefix: str = ""

    def __post_init__(self) -> None:
        self._secret = re.compile(re.escape(self.secret_prefix), re.IGNORECASE) if self.secret_prefix else None

    def _scrub(self, text: str) -> str:
        return self._secret.sub("", text) if self._secret is not None and self._secret.search(text) else text

    def _check_statement(self, sql: str) -> None:
        """Only a SELECT / WITH statement that does not name the secret views gets to SQLite. This holds even
        without the validator: e.g. `EXPLAIN QUERY PLAN ...` would print the secret view names in its rows."""
        if not isinstance(sql, str):
            raise sqlite3.ProgrammingError("not authorized: no SQL")
        try:
            sql.encode("utf-8")
        except UnicodeEncodeError:  # a lone surrogate: sqlite3 would raise UnicodeEncodeError, not sqlite3.Error
            raise sqlite3.ProgrammingError("not authorized: the statement is not valid UTF-8 text") from None
        if self._secret is not None and self._secret.search(sql):
            raise sqlite3.OperationalError("not authorized: reserved name in the statement")
        if _FIRST_KEYWORD.match(sql, _LEADING_NOISE.match(sql).end()) is None:
            raise sqlite3.OperationalError("not authorized: only a SELECT statement may run here")

    def run(self, sql: str, params: tuple[Any, ...] = (), *, max_rows: int = MAX_ROWS) -> tuple[list[str], list[list[Any]]]:
        """Columns and at most `max_rows` rows (JSON scalars), within MAX_RESULT_CHARS. See `query()`."""
        result = self.query(sql, params, max_rows=max_rows)
        return result.columns, result.rows

    def query(
        self,
        sql: str,
        params: tuple[Any, ...] = (),
        *,
        max_rows: int = MAX_ROWS,
        max_cell_chars: int | None = None,
        max_result_chars: int = MAX_RESULT_CHARS,
    ) -> QueryResult:
        """At most `max_rows` rows (JSON scalars), fetched one at a time. A string cell longer than
        `max_cell_chars` is cut and ends with ELLIPSIS; fetching stops before the row that would take the
        result past `max_result_chars` characters (`rows_cut`). Raises QueryTimeout or sqlite3.Error; neither
        an error message nor the result ever contains the secret inner view names (they may reach the model)."""
        self._check_statement(sql)
        self.deadline.until = time.monotonic() + self.timeout_s
        self.deadline.hit = False
        cur = None
        try:
            cur = self.conn.execute(sql, params)
            result = QueryResult([self._scrub(str(d[0])) for d in cur.description or []], [])
            size = 0
            while len(result.rows) < max_rows:
                raw = cur.fetchone()
                if raw is None:
                    break
                row: list[Any] = []
                row_size = 0
                for value in raw:
                    value = _json_scalar(value)
                    if isinstance(value, str):
                        value = self._scrub(value)
                        if max_cell_chars is not None and len(value) > max_cell_chars:
                            value = value[:max_cell_chars] + ELLIPSIS
                            result.cells_cut += 1
                        row_size += len(value)
                    row_size += 8  # separators / numbers, roughly as in JSON
                    row.append(value)
                if size + row_size > max_result_chars:
                    result.rows_cut = True
                    break
                size += row_size
                result.rows.append(row)
        except sqlite3.Error as exc:
            if self.deadline.hit:
                raise QueryTimeout(f"query interrupted after {self.timeout_s:g}s") from None
            if self._secret is not None and self._secret.search(str(exc)):
                raise type(exc)(self._scrub(str(exc))) from None
            raise
        finally:
            self.deadline.until = None
            if cur is not None:
                cur.close()
        return result

    def close(self) -> None:
        self.conn.close()


def _json_scalar(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


_CREATE_VIEW = r"""^\s*CREATE\s+VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?["`\[]?{name}["`\]]?\s+AS\s+"""


def _install_shadow_views(conn: sqlite3.Connection, prefix: str) -> dict[str, str]:
    """TEMP copies of the two views under secret names + TEMP `v_mentions` / `v_opinions` that select from
    them (see Authorizer). The definitions are read from the database itself, so they cannot drift from
    schema.sql. Must run before the authorizer is installed. Fails closed when a view is missing."""
    inner: dict[str, str] = {}
    for view in sorted(ALLOWED_VIEWS):
        row = conn.execute("SELECT sql FROM main.sqlite_master WHERE type = 'view' AND name = ?", (view,)).fetchone()
        if row is None or not row[0]:
            raise sqlite3.OperationalError(f"view {view} is missing from the database")
        match = re.match(_CREATE_VIEW.format(name=re.escape(view)), row[0], flags=re.IGNORECASE)
        if match is None:
            raise sqlite3.OperationalError(f"unexpected definition of view {view}")
        secret = f"{prefix}{view}"
        conn.execute(f'CREATE TEMP VIEW "{secret}" AS {row[0][match.end() :]}')
        conn.execute(f'CREATE TEMP VIEW "{view}" AS SELECT * FROM "{secret}"')
        inner[view] = secret
    return inner


def open_guarded(
    path: Path | str | None = None,
    *,
    timeout_s: float = QUERY_TIMEOUT_S,
    authorize: Callable[[int, str | None, str | None, str | None, str | None], int] | None = None,
) -> GuardedConnection:
    """Read-only connection (`mode=ro`; the DEMO_MODE snapshot when `path` is None) with the shadow views,
    the authorizer (default: `Authorizer` for this connection's secret names), the time guard, ENGINE_LIMITS
    and the `norm()` function installed. Rows come back as tuples."""
    conn = db.connect(path, read_only=True)
    try:
        conn.row_factory = None
        prefix = f"pmh_{secrets.token_hex(8)}_"
        inner = _install_shadow_views(conn, prefix)  # TEMP objects: allowed on a mode=ro connection
        names = frozenset(
            r[0] for r in conn.execute("SELECT name FROM main.sqlite_master UNION SELECT name FROM temp.sqlite_master")
        )
        conn.create_function("norm", 1, _norm, deterministic=True)
        for category, limit in ENGINE_LIMITS.items():
            conn.setlimit(category, limit)
        deadline = _Deadline()
        conn.set_progress_handler(deadline, _PROGRESS_STEPS)
        conn.set_authorizer(authorize if authorize is not None else Authorizer(inner, names))
    except Exception:
        conn.close()
        raise
    return GuardedConnection(conn, deadline, timeout_s, prefix)


# --- deterministic quote candidates -------------------------------------------


def candidate_ids_query(sql: str, *, limit: int = 15) -> str | None:
    """A query for mention ids matching the WHERE filters of `sql`, when that can be done mechanically:
    a single SELECT (no WITH, no compound, no subquery, no JOIN) over one view. Otherwise None.
    The result still has to pass `validate_sql` and the authorizer like any other query."""
    try:
        tokens = tokenize(sql)
    except SqlRejected:
        return None
    words = [t.value for t in tokens if t.kind == "word"]
    if not tokens or tokens[0].value != "select" or words.count("select") != 1 or words.count("from") != 1:
        return None
    if any(w in words for w in ("join", "union", "intersect", "except", "with")):
        return None
    depth = 0
    from_at = where_at = end_at = None
    for idx, tok in enumerate(tokens):
        if tok.kind == "punct" and tok.value in "()":
            depth += 1 if tok.value == "(" else -1
            continue
        if depth or tok.kind != "word":
            continue
        if tok.value == "from":
            from_at = idx
        elif tok.value == "where":
            where_at = idx
        elif tok.value in ("group", "having", "order", "limit", "window") and where_at is not None and end_at is None:
            end_at = idx
    if from_at is None:
        return None
    after = tokens[from_at + 1 :]
    if not after or after[0].value not in ALLOWED_VIEWS:
        return None
    view = after[0].value
    ref = view
    alias_tok = None
    if len(after) > 1 and after[1].value == "as":
        alias_tok = after[2] if len(after) > 2 else None
    elif len(after) > 1 and _is_name(after[1]):
        alias_tok = after[1]
    if alias_tok is not None:
        if not _is_name(alias_tok) or alias_tok.kind != "word":
            return None
        ref = alias_tok.value
    if any(t.value == "," for t in after[:3]):
        return None
    id_col = "id" if view == "v_mentions" else "mention_id"
    where = ""
    if where_at is not None:
        stop = tokens[end_at].start if end_at is not None else len(sql)
        where = f" WHERE {sql[tokens[where_at].end : stop].strip()}"
    return (
        f"SELECT {ref}.{id_col} AS mention_id, max({ref}.created_at) AS last_at FROM {view} {ref}{where} "
        f"GROUP BY {ref}.{id_col} ORDER BY last_at DESC, mention_id LIMIT {int(limit)}"
    )
