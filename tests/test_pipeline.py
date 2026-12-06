import pandas as pd

from data import generate_sources
from etl import pipeline


def test_etl_reconciles_and_unifies_suppliers():
    generate_sources.main()
    fact = pipeline.run()
    assert len(fact) == 204
    assert fact["supplier"].nunique() == 15
    assert not fact["supplier"].str.startswith("UNMATCHED").any()
    assert set(fact["nature"]) == {"OPEX", "CAPEX", "PESSOAL"}
    assert fact["month"].nunique() == 12
    quality = (pipeline.OUT / "quality.md").read_text(encoding="utf-8")
    assert "DIFF" not in quality


def test_parse_brl():
    assert pipeline.parse_brl("R$ 1.234,56") == 1234.56
    assert pipeline.parse_brl("1234,5") == 1234.5
    assert pipeline.parse_brl(99.9) == 99.9
    assert pd.isna(pipeline.parse_brl(""))
