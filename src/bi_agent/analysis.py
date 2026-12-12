"""Deterministic analysis of breakdown results, so the LLM never has to judge numbers by eye.

A breakdown is the SQL agent's answer to "why" questions, in a fixed shape:

    dimension | grp   | value_before | value_after   (extra columns may follow)
    Total     | All   | 1101330      | 1316025       <- the whole population
    Region    | North | 355446       | 462997
    Region    | East  | 295616       | 326348

breakdown_facts(df) ranks the dimensions by how unevenly their groups changed
and names the standout groups:

    ["Total: 1,101,330 -> 1,316,025 (+19.5%)",
     "Region (unevenness 1.0x the overall change): highest North +30.3%; lowest East +10.4%",
     "Loyalty Tier: even (all groups +19.5% to +19.6%), so it does not explain the change"]

Unevenness = (highest group change - lowest group change) / overall change. It is
a ranking, not a verdict: small groups vary more by chance, so the top dimensions
are the ones worth reading, and only a near-flat dimension is called even.
"""

import pandas as pd

COLUMNS = ["dimension", "grp", "value_before", "value_after"]
EVEN_BELOW = 0.25    # unevenness under this -> "even"
SHOW = 2             # groups named at each end of a dimension


def is_breakdown(df: pd.DataFrame | None) -> bool:
    return df is not None and all(c in df.columns for c in COLUMNS)


def _change(before: float, after: float) -> float | None:
    """Percent change, or None when there is no positive base."""
    if pd.isna(before) or pd.isna(after) or before <= 0:
        return None
    return (after / before - 1) * 100


def _fmt(x: float) -> str:
    return f"{x:,.2f}" if abs(x) < 100 else f"{x:,.0f}"


def split_changes(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(total row, group rows), each with a 'change' column in percent."""
    data = df.copy()
    data["dimension"] = data["dimension"].astype(str)
    data["change"] = [_change(b, a) for b, a in zip(data["value_before"], data["value_after"])]
    is_total = data["dimension"].str.lower().isin(["total", "overall", "all"])
    return data[is_total], data[~is_total & data["change"].notna()]


def breakdown_facts(df: pd.DataFrame) -> tuple[list[str], list[str]]:
    """Return (facts, warnings) for a breakdown result."""
    if not is_breakdown(df):
        missing = [c for c in COLUMNS if df is None or c not in df.columns]
        return [], [f"breakdown result is missing columns {missing}; no computed facts"]

    total, groups = split_changes(df)

    facts, warnings = [], []
    if total.empty or total["change"].isna().all():
        warnings.append("breakdown has no usable Total row; unevenness is relative to the median change")
        overall = groups["change"].median() if not groups.empty else None
    else:
        row = total.iloc[0]
        overall = row["change"]
        facts.append(f"Total: {_fmt(row['value_before'])} -> {_fmt(row['value_after'])} ({overall:+.1f}%)")
    if overall is None or overall == 0 or groups.empty:
        return facts, warnings + ["no overall change to compare the groups with"]

    ranked = []
    for dim, part in groups.groupby("dimension", sort=False):
        part = part.sort_values("change", ascending=False)
        lo, hi = part["change"].min(), part["change"].max()
        ranked.append(((hi - lo) / abs(overall), dim, part, lo, hi))
    ranked.sort(key=lambda r: r[0], reverse=True)

    for unevenness, dim, part, lo, hi in ranked:
        if unevenness < EVEN_BELOW or len(part) < 2:
            facts.append(f"{dim}: even (all groups {lo:+.1f}% to {hi:+.1f}%), so it does not explain the change")
            continue
        named = [f"{g} {c:+.1f}%" for g, c in zip(part["grp"], part["change"])]
        if len(named) <= 2 * SHOW:   # few groups: list them all, highest first
            groups_text = "from highest to lowest " + ", ".join(named)
        else:
            groups_text = f"highest {', '.join(named[:SHOW])}; lowest {', '.join(named[::-1][:SHOW])}"
        facts.append(f"{dim} (unevenness {unevenness:.1f}x the overall change): {groups_text}")
    return facts, warnings
