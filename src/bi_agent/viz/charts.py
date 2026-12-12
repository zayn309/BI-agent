"""Chart type selection and Plotly figure rendering from result DataFrames.

Plain rules, no LLM: the shape of the result picks the chart.

    over time (a date, month or year column)  -> line chart, one line per group (max 8)
    categories + numbers                      -> horizontal bars, in the query's order
    two category columns (one with <= 8 values) -> grouped bars, coloured by the small one
    one row, or anything else                 -> no chart (the answer and table say it)

    fig = make_chart(df, dark=True)   # plotly Figure, or None when no chart fits

Colours are a validated colourblind-safe palette, assigned in fixed order
(slot 1 first, never cycled). The result table under the chart is its
accessible twin.
"""

import datetime as dt
import re

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from bi_agent.analysis import is_breakdown, split_changes

# Categorical slots, fixed order (validated light on #ffffff, dark on #191919).
PALETTE = {
    "light": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
    "dark": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
}
INK = {"light": {"text": "#191919", "muted": "#666666", "grid": "#e7e7e7", "axis": "#c2c2c2"},
       "dark": {"text": "#efefef", "muted": "#9c9c9c", "grid": "#303030", "axis": "#474747"}}

MAX_SERIES = 8       # palette ceiling: more groups -> no chart
MAX_BARS = 30        # more categories than this reads better as a table
TIME_WORDS = ("date", "month", "week", "day", "year", "period", "time")
MONEY_WORDS = ("revenue", "spend", "amount", "price", "budget", "cost", "mrr", "variance", "shortfall")
COUNT_WORDS = ("count", "number", "num_", "quantity", "qty", "conversions", "subscriptions", "customers")
# When several measures differ in unit, plot the first match: a difference column is
# usually the answer itself (variance, shortfall, change), then rates, then totals.
PRIORITY = ("variance", "shortfall", "diff", "change", "growth", "gap", "pct", "rate",
            "revenue", "amount", "spend", "total", "count", "sum")


# --- column roles -------------------------------------------------------------

def _is_time(s: pd.Series) -> bool:
    name = str(s.name).lower()
    if pd.api.types.is_datetime64_any_dtype(s):
        return True
    non_null = s.dropna()
    if non_null.empty:
        return False
    if isinstance(non_null.iloc[0], (dt.date, dt.datetime)):
        return True
    if any(w in name for w in TIME_WORDS):
        if pd.api.types.is_integer_dtype(s) and name.endswith("year"):
            return non_null.between(1900, 2100).all()
        if s.dtype == object or pd.api.types.is_string_dtype(s):
            return pd.to_datetime(non_null.astype(str), errors="coerce", format="mixed").notna().all()
    return False


def _roles(df: pd.DataFrame) -> tuple[list[str], list[str], list[str]]:
    """Split columns into time, category and measure columns."""
    times, cats, nums = [], [], []
    for c in df.columns:
        s = df[c]
        if _is_time(s):
            times.append(c)
        elif pd.api.types.is_bool_dtype(s):
            cats.append(c)
        elif pd.api.types.is_numeric_dtype(s):
            nums.append(c)
        else:
            cats.append(c)
    return times, cats, nums


def _measures(nums: list[str]) -> list[str]:
    """Columns to plot on the one y-axis: all _pct columns if several share that unit,
    otherwise the single most relevant measure (never two scales on one axis)."""
    pct = [c for c in nums if str(c).lower().endswith(("_pct", "_percent"))]
    if len(pct) > 1:
        return pct
    for word in PRIORITY:
        for c in nums:
            if word in str(c).lower():
                return [c]
    return nums[:1]


def _label(col: str) -> str:
    text = re.sub(r"_pct$", " (%)", str(col))
    return text.replace("_", " ").strip().capitalize()


def _tick_format(cols: list[str]) -> dict:
    names = " ".join(str(c).lower() for c in cols)
    if all(str(c).lower().endswith(("_pct", "_percent")) for c in cols):
        return {"ticksuffix": "%"}
    if any(w in names for w in MONEY_WORDS) and not any(w in names for w in COUNT_WORDS):
        return {"tickformat": "$,.0f"}   # -$40,000, not $-40,000
    return {"tickformat": ","}


# --- figure -------------------------------------------------------------------

def make_chart(df: pd.DataFrame | None, dark: bool = False, kind: str = "normal") -> go.Figure | None:
    """Pick a chart for the result, or return None when a table says it better."""
    if df is None or len(df) < 2 or df.columns.duplicated().any():
        return None
    if kind == "breakdown":
        return _breakdown(df, "dark" if dark else "light")
    times, cats, nums = _roles(df)
    if not nums:
        return None
    measures = _measures(nums)
    mode = "dark" if dark else "light"
    colors = PALETTE[mode]

    if len(times) == 1 and len(cats) <= 1:
        fig = _line(df, times[0], cats[0] if cats else None, measures, colors)
    elif not times and len(cats) == 1 and len(df) <= MAX_BARS:
        fig = _bars(df, cats[0], None, measures, colors)
    elif not times and len(cats) == 2:
        small, big = sorted(cats, key=lambda c: df[c].nunique())
        if df[small].nunique() > MAX_SERIES or df[big].nunique() > MAX_BARS or len(measures) > 1:
            return None
        fig = _bars(df, big, small, measures, colors)
    else:
        return None
    if fig is None:
        return None
    return _style(fig, measures, mode)


def _line(df, x, group, measures, colors) -> go.Figure | None:
    data = df.copy()
    whole_years = pd.api.types.is_integer_dtype(data[x])
    if not whole_years:
        data[x] = pd.to_datetime(data[x].astype(str), errors="coerce", format="mixed")
    data = data.sort_values(x)
    if group:
        groups = list(dict.fromkeys(data[group]))   # first-seen order = SQL order
        if len(groups) > MAX_SERIES or len(measures) > 1:
            return None
        series = [(str(g), data[data[group] == g], measures[0]) for g in groups]
    else:
        if len(measures) > MAX_SERIES:
            return None
        series = [(_label(m), data, m) for m in measures]
    fig = go.Figure()
    for i, (name, part, y) in enumerate(series):
        fig.add_trace(go.Scatter(
            x=part[x], y=part[y], name=name, mode="lines+markers" if len(part) <= 24 else "lines",
            line={"color": colors[i], "width": 2}, marker={"size": 8, "color": colors[i]},
        ))
    fig.update_layout(hovermode="x unified", showlegend=len(series) > 1, height=380)
    fig.update_xaxes(title_text=_label(x))
    if whole_years:
        fig.update_xaxes(dtick=1, tickformat="d")
    return fig


def _bars(df, cat, group, measures, colors) -> go.Figure | None:
    fig = go.Figure()
    if group:
        groups = list(dict.fromkeys(df[group]))
        series = [(str(g), df[df[group] == g], measures[0]) for g in groups]
    else:
        if len(measures) > MAX_SERIES:
            return None
        series = [(_label(m), df, m) for m in measures]
    for i, (name, part, x) in enumerate(series):
        fig.add_trace(go.Bar(
            y=part[cat].astype(str), x=part[x], name=name, orientation="h",
            marker={"color": colors[i], "cornerradius": 4},
        ))
    n_bars = df[cat].nunique()
    fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.08,
                      showlegend=len(series) > 1, hovermode="closest",
                      height=max(260, min(900, 60 + n_bars * (22 + 10 * len(series)))))
    fig.update_yaxes(autorange="reversed", title_text=None)   # first row on top, like the table
    return fig


def _breakdown(df: pd.DataFrame, mode: str) -> go.Figure | None:
    """One panel per dimension, most uneven first: each group's % change as a bar, with a
    line at the overall change, so the groups that moved more or less than average stand out."""
    if not is_breakdown(df):
        return None
    total, groups = split_changes(df)
    if groups.empty:
        return None
    overall = None if total.empty else total["change"].iloc[0]
    spread = groups.groupby("dimension", sort=False)["change"].agg(lambda s: s.max() - s.min())
    dims = list(spread.sort_values(ascending=False).index)   # same order as the facts
    sizes = [int((groups["dimension"] == d).sum()) for d in dims]
    fig = make_subplots(rows=len(dims), cols=1, shared_xaxes=True, subplot_titles=dims,
                        row_heights=sizes, vertical_spacing=min(0.08, 0.35 / len(dims)))
    ink = INK[mode]
    for row, dim in enumerate(dims, 1):
        part = groups[groups["dimension"] == dim].sort_values("change", ascending=False)
        fig.add_trace(go.Bar(
            x=part["change"], y=part["grp"].astype(str), orientation="h", showlegend=False,
            marker={"color": PALETTE[mode][0], "cornerradius": 4},
            hovertemplate="%{y}: %{x:+.1f}%<extra></extra>",
        ), row=row, col=1)
        fig.update_yaxes(autorange="reversed", row=row, col=1)
        if overall is not None and pd.notna(overall):
            fig.add_vline(x=overall, line={"color": ink["text"], "width": 1}, row=row, col=1)
    if overall is not None and pd.notna(overall):
        fig.add_annotation(x=overall, y=1, xref="x", yref="paper", yanchor="bottom", showarrow=False,
                           text=f"overall {overall:+.1f}%", font={"size": 12, "color": ink["muted"]})
    fig.update_layout(height=max(300, 60 + 26 * sum(sizes) + 45 * len(dims)), bargap=0.3,
                      hovermode="closest")
    for d in dims:
        fig.update_annotations(selector={"text": d}, x=0, xanchor="left",
                               font={"size": 13, "color": ink["muted"]})
    fig = _style(fig, ["change_pct"], mode, horizontal=True)
    fig.update_xaxes(title_text=None)
    fig.update_xaxes(title_text="Change from before to after (%)", row=len(dims), col=1)
    return fig


def _style(fig: go.Figure, measures: list[str], mode: str, horizontal: bool | None = None) -> go.Figure:
    ink = INK[mode]
    if horizontal is None:   # values run along x for horizontal bars
        horizontal = any(getattr(t, "orientation", None) == "h" for t in fig.data)
    value_axis = fig.update_xaxes if horizontal else fig.update_yaxes
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font={"family": 'system-ui, -apple-system, "Segoe UI", sans-serif', "color": ink["text"], "size": 13},
        margin={"l": 10, "r": 10, "t": 40, "b": 60},   # room for tilted ticks + axis title
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0,
                "font": {"color": ink["muted"]}, "title": None},
        hoverlabel={"font": {"family": 'system-ui, "Segoe UI", sans-serif'}},
    )
    fig.update_xaxes(gridcolor=ink["grid"], linecolor=ink["axis"], tickfont={"color": ink["muted"]},
                     title_font={"color": ink["muted"]}, zeroline=False, showgrid=horizontal, automargin=True)
    fig.update_yaxes(gridcolor=ink["grid"], linecolor=ink["axis"], tickfont={"color": ink["muted"]},
                     title_font={"color": ink["muted"]}, zeroline=False, showgrid=not horizontal, automargin=True)
    value_axis(title_text=_label(measures[0]) if len(measures) == 1 else None,
               **_tick_format(measures), rangemode="tozero")
    return fig
