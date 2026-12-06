import pytest

from chat.sql_guard import GuardError, check


@pytest.mark.parametrize("sql", [
    "DROP TABLE fact_budget",
    "INSERT INTO fact_budget SELECT * FROM fact_budget",
    "SELECT 1; SELECT 2",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM information_schema.tables",
    "COPY fact_budget TO 'out.csv'",
    "ATTACH 'other.db'",
    "PRAGMA database_list",
])
def test_blocks_anything_but_reading_fact_budget(sql):
    with pytest.raises(GuardError):
        check(sql)


def test_adds_a_limit_and_keeps_ctes():
    assert check("SELECT * FROM fact_budget").endswith("LIMIT 200")
    assert check("WITH t AS (SELECT * FROM fact_budget) SELECT COUNT(*) FROM t").startswith("WITH t AS")
    assert check("SELECT * FROM fact_budget LIMIT 5").endswith("LIMIT 5")
