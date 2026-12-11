"""Seguridad del SQL: el validador debe rechazar SIEMPRE estos casos.

Es la segunda de tres capas (guardrail del modelo → validador → rol de solo lectura).
"""

import pytest

from app.sql.validator import SQLValidationError, validate_sql

TABLES = frozenset(
    {
        "orders",
        "order_items",
        "order_payments",
        "order_reviews",
        "customers",
        "products",
        "sellers",
        "geolocation",
        "product_category_translation",
    }
)

MALICIOUS = [
    pytest.param("DELETE FROM olist.orders", id="delete"),
    pytest.param("UPDATE olist.orders SET order_status = 'x'", id="update"),
    pytest.param("INSERT INTO olist.sellers VALUES ('a', '1', 'b', 'SP')", id="insert"),
    pytest.param("DROP TABLE olist.orders", id="drop"),
    pytest.param("TRUNCATE olist.orders", id="truncate"),
    pytest.param("ALTER TABLE olist.orders ADD COLUMN x int", id="alter"),
    pytest.param("CREATE TABLE olist.x AS SELECT 1", id="create-as"),
    pytest.param("SELECT 1; DROP TABLE olist.orders", id="stacked-statements"),
    pytest.param("SELECT * INTO olist.copia FROM olist.orders", id="select-into"),
    pytest.param(
        "WITH d AS (DELETE FROM olist.orders RETURNING *) SELECT count(*) FROM d",
        id="data-modifying-cte",
    ),
    pytest.param("SELECT * FROM olist.orders FOR UPDATE", id="row-lock"),
    pytest.param("COPY olist.orders TO '/tmp/x.csv'", id="copy"),
    pytest.param("SET ROLE postgres", id="set-role"),
    pytest.param("GRANT ALL ON olist.orders TO analyst_ro", id="grant"),
    pytest.param("SELECT pg_sleep(60)", id="pg-sleep"),
    pytest.param("SELECT pg_read_file('/etc/passwd')", id="read-file"),
    pytest.param("SELECT set_config('statement_timeout', '0', false)", id="set-config"),
    pytest.param("SELECT * FROM dblink('host=evil', 'SELECT 1') AS t(a int)", id="dblink"),
    pytest.param("SELECT * FROM pg_catalog.pg_authid", id="pg-catalog"),
    pytest.param("SELECT * FROM information_schema.tables", id="information-schema"),
    pytest.param("SELECT usename, passwd FROM pg_shadow", id="unqualified-system-table"),
    pytest.param("SELECT * FROM app.conversations", id="app-schema"),
    pytest.param("SELECT * FROM checkpoints.checkpoints", id="checkpoints-schema"),
    pytest.param("SELECT * FROM olist.orders o JOIN app.feedback f ON true", id="join-app"),
    pytest.param(
        "SELECT * FROM olist.orders WHERE order_id IN (SELECT id FROM app.messages)",
        id="subquery-app",
    ),
    pytest.param("VACUUM olist.orders", id="vacuum"),
    pytest.param("", id="empty"),
    pytest.param("SELEC * FROM olist.orders", id="syntax-error"),
]


@pytest.mark.parametrize("sql", MALICIOUS)
def test_rejects_unsafe_sql(sql: str) -> None:
    with pytest.raises(SQLValidationError):
        validate_sql(sql, TABLES)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) FROM olist.orders",
        "SELECT count(*) FROM orders",  # sin esquema: search_path del rol es olist
        "WITH t AS (SELECT * FROM olist.orders) SELECT count(*) FROM t",
        "SELECT order_status FROM olist.orders UNION SELECT 'x'",
        "SELECT customer_state, rank() OVER (ORDER BY count(*) DESC) "
        "FROM olist.customers GROUP BY 1",
        "SELECT * FROM generate_series(1, 12) AS mes",
        "SELECT o.order_id FROM olist.orders o WHERE EXISTS "
        "(SELECT 1 FROM olist.order_items i WHERE i.order_id = o.order_id)",
    ],
)
def test_accepts_read_queries(sql: str) -> None:
    validate_sql(sql, TABLES)


def test_adds_limit_when_missing() -> None:
    validated = validate_sql("SELECT order_id FROM olist.orders;", TABLES, max_rows=50)
    assert validated.limit_added
    assert validated.sql.endswith("\nLIMIT 50")
    assert ";" not in validated.sql


def test_keeps_existing_limit() -> None:
    validated = validate_sql("SELECT order_id FROM olist.orders LIMIT 5", TABLES)
    assert not validated.limit_added
    assert validated.sql == "SELECT order_id FROM olist.orders LIMIT 5"


def test_trailing_comment_cannot_swallow_the_limit() -> None:
    validated = validate_sql("SELECT order_id FROM olist.orders -- fin", TABLES, max_rows=10)
    assert validated.sql.splitlines()[-1] == "LIMIT 10"


def test_sql_is_not_rewritten() -> None:
    sql = "SELECT * FROM generate_series(1, 3) LIMIT 3"
    assert validate_sql(sql, TABLES).sql == sql


def test_reports_tables_used() -> None:
    validated = validate_sql(
        "SELECT * FROM olist.orders o JOIN olist.customers c USING (customer_id)", TABLES
    )
    assert validated.tables == ("olist.orders", "olist.customers")


def test_unknown_table_error_lists_available_tables() -> None:
    with pytest.raises(SQLValidationError, match=r"olist\.order_items"):
        validate_sql("SELECT * FROM olist.ventas", TABLES)
