"""The analyses behind the tools and the dashboard."""
import pytest

from analysis import anomalies, forecast, load, variance
from data.generate_sources import PLANTED


@pytest.fixture(scope="module")
def fact():
    return load()


def test_drivers_add_up_to_the_total_variance(fact):
    every = variance.drivers(fact, by="directorate", top=99)
    assert every["variance_brl"].sum() == pytest.approx((fact["actual_brl"] - fact["budget_brl"]).sum(), abs=1)
    assert every["share_of_net_variance_pct"].sum() == pytest.approx(100, abs=0.01)


def test_drivers_find_the_cloud_bill_first(fact):
    assert variance.drivers(fact, by="supplier", top=1).iloc[0]["supplier"] == "Amazon Web Services"


def test_bridge_walks_from_budget_to_actual(fact):
    b = variance.bridge(fact, top=4)
    steps = b[b["kind"] == "relative"]["value_brl"].sum()
    assert b.iloc[0]["value_brl"] + steps == pytest.approx(b.iloc[-1]["value_brl"], abs=1)


def test_filters_reject_unknown_values(fact):
    with pytest.raises(ValueError, match="directorate"):
        variance.drivers(fact, directorate="Marketing")
    with pytest.raises(ValueError, match="months"):
        variance.drivers(fact, month_from=10, month_to=3)


def test_forecast_reconciles(fact):
    f = forecast.year_end(fact, as_of=9, by="nature")
    assert f["full_year_budget_brl"].sum() == pytest.approx(fact["budget_brl"].sum(), abs=1)
    sept = fact[fact["month"].dt.month <= 9]["actual_brl"].sum()
    assert f["ytd_actual_brl"].sum() == pytest.approx(sept, abs=1)


def test_run_rate_beats_plan_once_the_changes_show(fact):
    bt = forecast.backtest(fact).set_index("closed_through_month")
    # The cloud jump starts in July: from September the run-rate method should be the better forecast.
    assert (bt.loc[9:, "run_rate_wape_pct"] < bt.loc[9:, "plan_wape_pct"]).all()


def test_anomaly_detector_finds_the_planted_stories(fact):
    score = anomalies.score_against(anomalies.detect(fact), PLANTED)
    assert score["stories_found"] == score["stories_planted"]
    assert score["false_alarms"] == 0
