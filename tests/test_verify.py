"""Tests for safety.verify. No database needed.

    pytest tests/test_verify.py -v
"""

import pandas as pd

from bi_agent.safety.verify import check_result


def test_clean_result_has_no_warnings():
    df = pd.DataFrame({"region": ["North", "South"], "total_revenue": [100.0, 200.0]})
    assert check_result(df) == []


def test_empty_and_none():
    assert check_result(None) == ["result is empty: no rows matched"]
    assert check_result(pd.DataFrame({"a": []})) == ["result is empty: no rows matched"]


def test_truncated():
    df = pd.DataFrame({"x": range(5)})
    assert any("cut at 5 rows" in w for w in check_result(df, truncated=True))


def test_all_null_vs_some_null_columns():
    all_null = pd.DataFrame({"a": [None], "b": [None]})
    assert check_result(all_null) == ["every value is NULL: probably no rows matched the filters"]
    one_null = pd.DataFrame({"region": ["North"], "total_revenue": [None]})
    assert check_result(one_null) == ["columns with only NULL values: total_revenue"]


def test_negative_money_and_counts_flagged():
    df = pd.DataFrame({"region": ["N", "S"], "total_revenue": [10.0, -5.0], "order_count": [3, -1]})
    warnings = check_result(df)
    assert any("total_revenue has negative" in w for w in warnings)
    assert any("order_count has negative" in w for w in warnings)


def test_negative_differences_are_normal():
    df = pd.DataFrame({"dept": ["Ops", "IT"], "budget_variance": [-10.0, 5.0],
                       "revenue_change": [-3.0, 2.0], "spend_diff": [-1.0, 1.0]})
    assert check_result(df) == []


def test_duplicate_column_names():
    df = pd.DataFrame([[1, 2]], columns=["total", "total"])
    assert "result has duplicate column names" in check_result(df)
