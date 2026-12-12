"""Tests for analysis.breakdown_facts. No database needed.

    pytest tests/test_analysis.py -v
"""

import pandas as pd

from bi_agent.analysis import breakdown_facts, is_breakdown, split_changes


def breakdown(rows):
    return pd.DataFrame(rows, columns=["dimension", "grp", "value_before", "value_after"])


# Total +20%. Channel splits +40% / 0% (uneven), Region +30% / +10%, Tier is flat.
REVENUE = breakdown([
    ("Total", "All", 100, 120),
    ("Region", "North", 50, 65), ("Region", "South", 50, 55),
    ("Channel", "Organic", 50, 70), ("Channel", "Referral", 50, 50),
    ("Tier", "Gold", 50, 60), ("Tier", "Silver", 50, 60.1),
])


def test_is_breakdown():
    assert is_breakdown(REVENUE)
    assert not is_breakdown(pd.DataFrame({"dimension": ["x"], "grp": ["y"]}))
    assert not is_breakdown(None)


def test_total_first_then_ranked_by_unevenness():
    facts, warnings = breakdown_facts(REVENUE)
    assert warnings == []
    assert facts[0] == "Total: 100 -> 120 (+20.0%)"
    assert [f.split(" ")[0].rstrip(":") for f in facts[1:]] == ["Channel", "Region", "Tier"]
    assert facts[1].startswith("Channel (unevenness 2.0x the overall change)")
    assert facts[2].startswith("Region (unevenness 1.0x the overall change)")


def test_flat_dimension_is_even():
    facts, _ = breakdown_facts(REVENUE)
    assert facts[3] == "Tier: even (all groups +20.0% to +20.2%), so it does not explain the change"


def test_few_groups_listed_once_highest_first():
    facts, _ = breakdown_facts(REVENUE)
    assert facts[1].endswith("from highest to lowest Organic +40.0%, Referral +0.0%")


def test_many_groups_show_both_ends_without_overlap():
    rows = [("Total", "All", 100, 110)] + [("Country", c, 100, 100 + d)
                                           for c, d in zip("ABCDEF", [30, 20, 10, 5, 0, -10])]
    facts, _ = breakdown_facts(breakdown(rows))
    assert facts[1].endswith("highest A +30.0%, B +20.0%; lowest F -10.0%, E +0.0%")


def test_missing_total_falls_back_to_median_with_warning():
    no_total = REVENUE[REVENUE["dimension"] != "Total"]
    facts, warnings = breakdown_facts(no_total)
    assert any("no usable Total row" in w for w in warnings)
    assert not facts[0].startswith("Total")
    assert facts[0].startswith("Channel")


def test_missing_columns_gives_warning_not_crash():
    facts, warnings = breakdown_facts(pd.DataFrame({"region": ["N"], "revenue": [1]}))
    assert facts == []
    assert "missing columns" in warnings[0]


def test_groups_without_positive_base_are_skipped():
    df = breakdown([("Total", "All", 10, 20), ("Reason", "New", 0, 5),
                    ("Reason", "Price", 5, 15), ("Reason", "Other", 5, 5)])
    _, groups = split_changes(df)
    assert list(groups["grp"]) == ["Price", "Other"]


def test_no_overall_change():
    facts, warnings = breakdown_facts(breakdown([("Total", "All", 10, 10), ("R", "A", 5, 6)]))
    assert facts == ["Total: 10.00 -> 10.00 (+0.0%)"]
    assert warnings == ["no overall change to compare the groups with"]
