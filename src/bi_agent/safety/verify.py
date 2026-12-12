"""Deterministic result verification: empty/null checks and sanity bounds.

No LLM: plain checks on the query result. Each problem becomes a short warning
the interpreter must mention, so a suspicious result is never presented as fact.

    check_result(df, truncated=False)
    # ['result is empty: no rows matched']
"""

import pandas as pd

# Columns whose names contain these words hold money or counts and should not be negative.
NON_NEGATIVE_WORDS = ("revenue", "spend", "amount", "price", "budget", "count", "quantity",
                      "conversions", "subscriptions", "customers")


def check_result(df: pd.DataFrame | None, truncated: bool = False) -> list[str]:
    """Return warnings about the result; an empty list means nothing looks wrong."""
    if df is None or df.empty:
        return ["result is empty: no rows matched"]

    warnings = []
    if truncated:
        warnings.append(f"result was cut at {len(df)} rows; totals over it would be incomplete")

    # By position, not name: a join can return two columns with the same name.
    null_cols = [df.columns[i] for i in range(df.shape[1]) if df.iloc[:, i].isna().all()]
    if null_cols and len(null_cols) == len(df.columns):
        warnings.append("every value is NULL: probably no rows matched the filters")
    elif null_cols:
        warnings.append(f"columns with only NULL values: {', '.join(map(str, null_cols))}")

    for i in range(df.shape[1]):
        c, s = df.columns[i], df.iloc[:, i]
        name = str(c).lower()
        if pd.api.types.is_numeric_dtype(s) and any(w in name for w in NON_NEGATIVE_WORDS) \
                and "variance" not in name and "change" not in name and "diff" not in name \
                and (s < 0).any():
            warnings.append(f"{c} has negative values, which is unusual for this kind of column")

    if df.columns.duplicated().any():
        warnings.append("result has duplicate column names")
    return warnings
