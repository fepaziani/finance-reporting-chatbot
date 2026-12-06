import pytest

from data import generate_sources
from etl import pipeline


@pytest.fixture(scope="session", autouse=True)
def warehouse():
    """Build the DuckDB warehouse once, so the tests do not depend on order or on a previous run."""
    if not (pipeline.OUT / "finance.duckdb").exists():
        generate_sources.main()
        pipeline.run()
