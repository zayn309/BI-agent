"""Tests for viz.charts: which chart a result gets, and its axis formats. No database needed.

    pytest tests/test_charts.py -v
"""

import pandas as pd

from bi_agent.viz.charts import MAX_SERIES, make_chart


def types(fig):
    return {t.type for t in fig.data}


def test_no_chart_for_tiny_or_odd_results():
    assert make_chart(None) is None
    assert make_chart(pd.DataFrame({"total_revenue": [5.0]})) is None          # one row
    assert make_chart(pd.DataFrame({"a": ["x", "y"], "b": ["p", "q"]})) is None  # nothing to plot
    assert make_chart(pd.DataFrame([[1, 2], [3, 4]], columns=["n", "n"])) is None


def test_years_make_a_line_with_whole_year_ticks():
    fig = make_chart(pd.DataFrame({"year": [2024, 2025, 2026], "total_revenue": [1.0, 2.0, 3.0]}))
    assert types(fig) == {"scatter"}
    assert fig.layout.xaxis.dtick == 1 and fig.layout.xaxis.tickformat == "d"


def test_dates_make_a_line_per_group():
    df = pd.DataFrame({"month": ["2025-01-01", "2025-02-01"] * 2, "region": ["N", "N", "S", "S"],
                       "total_revenue": [1.0, 2.0, 3.0, 4.0]})
    fig = make_chart(df)
    assert types(fig) == {"scatter"} and [t.name for t in fig.data] == ["N", "S"]


def test_categories_make_horizontal_bars_with_money_format():
    fig = make_chart(pd.DataFrame({"region": ["N", "S"], "total_revenue": [10.0, 20.0]}))
    assert types(fig) == {"bar"} and fig.data[0].orientation == "h"
    assert fig.layout.xaxis.tickformat == "$,.0f"


def test_counts_get_no_dollar_sign():
    fig = make_chart(pd.DataFrame({"region": ["N", "S"], "sales_count": [10, 20]}))
    assert fig.layout.xaxis.tickformat == ","


def test_percent_columns_get_percent_suffix():
    fig = make_chart(pd.DataFrame({"plan": ["A", "B"], "churn_rate_pct": [10.5, 20.1]}))
    assert fig.layout.xaxis.ticksuffix == "%"


def test_difference_column_is_plotted_over_totals():
    df = pd.DataFrame({"dept": ["Ops", "IT"], "allocated_budget": [10.0, 20.0],
                       "actual_spend": [12.0, 18.0], "budget_variance": [2.0, -2.0]})
    assert list(make_chart(df).data[0].x) == [2.0, -2.0]


def test_two_categories_make_grouped_bars():
    df = pd.DataFrame({"department": ["Ops", "Ops", "IT", "IT", "HR", "HR"], "quarter": ["Q1", "Q2"] * 3,
                       "actual_spend": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]})
    fig = make_chart(df)   # coloured by the column with fewer values
    assert types(fig) == {"bar"} and [t.name for t in fig.data] == ["Q1", "Q2"]


def test_too_many_series_gives_no_chart():
    n = MAX_SERIES + 1
    df = pd.DataFrame({"month": ["2025-01-01"] * n, "region": [f"R{i}" for i in range(n)],
                       "total_revenue": [1.0] * n})
    assert make_chart(df) is None


def test_breakdown_gets_change_bars_most_uneven_first():
    df = pd.DataFrame({"dimension": ["Total", "Tier", "Tier", "Channel", "Channel"],
                       "grp": ["All", "Gold", "Silver", "Organic", "Referral"],
                       "value_before": [100, 50, 50, 50, 50], "value_after": [120, 60, 60, 70, 50]})
    fig = make_chart(df, kind="breakdown")
    assert types(fig) == {"bar"}
    assert list(fig.data[0].y) == ["Organic", "Referral"]   # Channel panel first
    assert [round(x, 6) for x in fig.data[0].x] == [40.0, 0.0]
