"""Build an HTML report that charts every planted effect with an explanation.

Usage:
    python scripts/report_planted_effects.py      # reads DATABASE_URL from .env

Writes evals/planted_effects_report.html. It shows answers, so like the answer key
it lives in evals/ and must never be shown to the agent.
"""

import json
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
ANSWER_KEY = ROOT / "evals" / "planted_effects.json"
OUTPUT = ROOT / "evals" / "planted_effects_report.html"

# Plain-language explanation per effect: what is planted, how the generator does it.
EXPLAIN = {
    "q4_lift": dict(
        title="Holiday sales lift",
        planted="November and December get about 30% more sales than January to October.",
        how="The generator gives Nov and Dec a monthly volume factor of 1.34, not 1.0. "
            "It is set above 1.30 because Black Friday discounts (last 7 days of November) "
            "and 2026 having no December pull the measured lift down a little.",
        read="Each column is one month of revenue. Blue columns are Nov and Dec; the dashed "
             "line is the Jan to Oct monthly average."),
    "revenue_growth_2025": dict(
        title="Revenue growth 2024 to 2025",
        planted="2025 revenue is about 18% higher than 2024.",
        how="Yearly volume factors set how many sales each year gets (2025 = 1.16 vs 2024 = 1.00). "
            "The SaaS Pro price rise in July 2025 adds a little extra revenue on top.",
        read="Yearly revenue. 2026 covers January to November only, so it is not a full year."),
    "gold_revenue_share": dict(
        title="Gold customers drive revenue",
        planted="Gold customers are 15% of customers but bring in about 47% of revenue.",
        how="Every sale picks a customer weighted by tier: Gold customers are 5 times as likely "
            "to buy as Silver or Bronze. Tiers are assigned in blocks of 100 by signup order, so "
            "every period has the same tier mix.",
        read="Top bar: share of customers per tier. Bottom bar: share of revenue per tier."),
    "top_product_2025_revenue": dict(
        title="Top product in 2025",
        planted="SaaS Pro is the product with the highest 2025 revenue.",
        how="SaaS Pro has the largest sales weight (30% of sales) and its price rose from 99.99 "
            "to 119.99 in July 2025. Each month gets an exact product mix, so rankings do not "
            "depend on luck.",
        read="2025 revenue per product, highest first."),
    "top_product_avg_sale_revenue": dict(
        title="Highest revenue per sale",
        planted="Enterprise Plan has the highest average revenue per sale.",
        how="Enterprise Plan costs 999.99, five times the next product, so even with only 3% of "
            "sales its average sale is far above the rest.",
        read="Average revenue per sale per product, all years."),
    "regions_below_target_2026": dict(
        title="Region below its 2026 target",
        planted="South is the only region below its 2026 revenue target.",
        how="Targets are derived from actual Jan to Nov 2026 revenue divided by a planted "
            "achievement rate: North 1.05, East 1.02, West 1.03, South 0.85.",
        read="2026 revenue as a percentage of target. The dashed line is 100% (target met)."),
    "churn_ratio_after_price_change": dict(
        title="Churn doubles after the price change",
        planted="Subscriptions started from July 2025 are canceled twice as often as earlier ones.",
        how="Exactly 15% of subscriptions started before 2025-07-01 are canceled, and exactly 30% "
            "of those started on or after it (quotas, not coin flips).",
        read="Cancel rate per start quarter. Gray: started before July 2025. Blue: from July 2025."),
    "top_churn_reason_after_change": dict(
        title="Price becomes the main churn reason",
        planted="For subscriptions started from July 2025, Price is the most common churn reason.",
        how="Before the change the four reasons are split evenly (25% each). After it, the split "
            "is Price 60%, Competitor 20%, Service 10%, No Usage 10%.",
        read="Share of each churn reason among canceled subscriptions, before vs after July 2025."),
    "best_channel_conversions_per_dollar": dict(
        title="Most efficient marketing channel",
        planted="Email has the most conversions per dollar spent.",
        how="Each channel has a planted conversion rate per dollar (Email 0.12, Organic 0.10, "
            "Referral 0.08, down to Twitter 0.03, which also declines 20% a year). Campaigns add "
            "+/-15% noise.",
        read="Total conversions divided by total spend, per channel."),
    "departments_over_budget_10pct_2026": dict(
        title="Budget overrun in 2026",
        planted="Operations in Q2 2026 is the only department and quarter more than 10% over budget.",
        how="Actual spend is the sum of expenses. The budget is derived from it: actual / ratio, "
            "with ratio between 0.92 and 1.06 for normal cells and 1.25 for Operations Q2 2026.",
        read="Each dot is one 2026 quarter for a department: actual spend as % of budget. "
             "The dashed line is the 110% threshold."),
}


def query(conn, sql):
    return [[float(v) if isinstance(v, Decimal) else (v.isoformat() if hasattr(v, "isoformat") else v)
             for v in row] for row in conn.execute(text(sql))]


def collect(engine) -> dict:
    with engine.connect() as c:
        data = {
            "monthly": query(c, """SELECT EXTRACT(YEAR FROM sale_date)::int, EXTRACT(MONTH FROM sale_date)::int,
                                          SUM(revenue) FROM sales GROUP BY 1, 2 ORDER BY 1, 2"""),
            "yearly": query(c, """SELECT EXTRACT(YEAR FROM sale_date)::int, SUM(revenue)
                                  FROM sales GROUP BY 1 ORDER BY 1"""),
            "tiers": query(c, """SELECT c.loyalty_tier, COUNT(DISTINCT c.customer_id),
                                        (SELECT SUM(s.revenue) FROM sales s JOIN customers c2 USING (customer_id)
                                         WHERE c2.loyalty_tier = c.loyalty_tier)
                                 FROM customers c GROUP BY 1"""),
            "product_2025": query(c, """SELECT p.name, SUM(s.revenue) FROM sales s JOIN products p USING (product_id)
                                        WHERE EXTRACT(YEAR FROM s.sale_date) = 2025 GROUP BY 1 ORDER BY 2 DESC"""),
            "product_avg": query(c, """SELECT p.name, AVG(s.revenue), COUNT(*) FROM sales s JOIN products p USING (product_id)
                                       GROUP BY 1 ORDER BY 2 DESC"""),
            "regions": query(c, """SELECT r.name, SUM(s.revenue), r.target_revenue FROM sales s JOIN regions r USING (region_id)
                                   WHERE EXTRACT(YEAR FROM s.sale_date) = 2026 GROUP BY 1, 3
                                   ORDER BY SUM(s.revenue) / r.target_revenue DESC"""),
            "churn_quarters": query(c, """SELECT EXTRACT(YEAR FROM start_date)::int, EXTRACT(QUARTER FROM start_date)::int,
                                                 COUNT(*), COUNT(*) FILTER (WHERE status = 'Canceled')
                                          FROM subscriptions GROUP BY 1, 2 ORDER BY 1, 2"""),
            "churn_reasons": query(c, """SELECT CASE WHEN start_date < DATE '2025-07-01' THEN 'before' ELSE 'after' END,
                                                churn_reason, COUNT(*) FROM subscriptions
                                         WHERE status = 'Canceled' GROUP BY 1, 2"""),
            "channels": query(c, """SELECT channel, SUM(conversions), SUM(spend), SUM(conversions)::numeric / SUM(spend)
                                    FROM marketing GROUP BY 1 ORDER BY 4 DESC"""),
            "budget_2026": query(c, """SELECT department, quarter, allocated_budget, actual_spend
                                       FROM operating_budget WHERE year = 2026 ORDER BY 1, 2"""),
        }
        effects = json.loads(ANSWER_KEY.read_text(encoding="utf-8"))["effects"]
        for e in effects:
            rows = query(c, e["reference_sql"])
            if e["check"] == "ratio":
                got = rows[0][0]
                e["got"] = round(got, 4)
                e["passed"] = abs(got - e["expected"]) <= e["tolerance"]
            elif e["check"] == "exact":
                e["got"] = rows[0][0]
                e["passed"] = rows[0][0] == e["expected"]
            else:
                if isinstance(e["expected"][0], dict):
                    keys = list(e["expected"][0])
                    got = sorted(" ".join(str(v) for v in r) for r in rows)
                    want = sorted(" ".join(str(x[k]) for k in keys) for x in e["expected"])
                else:
                    got, want = sorted(r[0] for r in rows), sorted(e["expected"])
                e["got"], e["passed"] = got, got == want
            e.update(EXPLAIN[e["id"]])
        data["effects"] = effects
    return data


def main() -> None:
    from bi_agent import config
    engine = create_engine(config.DATABASE_URL)
    data = collect(engine)
    engine.dispose()
    html = TEMPLATE.replace("/*__DATA__*/null", json.dumps(data))
    OUTPUT.write_text(html, encoding="utf-8")
    passed = sum(e["passed"] for e in data["effects"])
    print(f"{passed}/{len(data['effects'])} effects pass. Report: {OUTPUT}")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Planted effects</title>
<style>
.viz-root {
  color-scheme: light;
  --page: #f9f9f9; --surface-1: #ffffff;
  --text-primary: #191919; --text-secondary: #666666;
  --grid: #e7e7e7; --axis: #c2c2c2; --border: rgba(11,11,11,0.10);
  --series-1: #257de0; --series-2: #f47230; --series-3: #00b894; --series-4: #f2a600;
  --muted: #c4c4c4; --good: #0aac23; --good-text: #006c10; --critical: #dc3c3d;
  --code-bg: #f3f3f3;
}
@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) .viz-root {
    color-scheme: dark;
    --page: #0b0b0b; --surface-1: #191919;
    --text-primary: #efefef; --text-secondary: #9c9c9c;
    --grid: #303030; --axis: #474747; --border: rgba(255,255,255,0.10);
    --series-1: #338ced; --series-2: #e76624; --series-3: #00a888; --series-4: #d28e05;
    --muted: #4f4f4f; --good: #0aac23; --good-text: #53c556; --critical: #dc3c3d;
    --code-bg: #232323;
  }
}
* { box-sizing: border-box; }
body { margin: 0; }
.viz-root { background: var(--page); color: var(--text-primary); min-height: 100vh;
  font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; padding: 32px 16px 64px; }
main { max-width: 820px; margin: 0 auto; }
h1 { font-size: 28px; margin: 0 0 4px; font-weight: 650; }
.lede { color: var(--text-secondary); margin: 0 0 24px; max-width: 680px; }
.summary { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 28px; }
.tile { background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px; padding: 14px 18px; min-width: 180px; }
.tile .label { color: var(--text-secondary); font-size: 13px; }
.tile .value { font-size: 30px; font-weight: 600; }
.card { background: var(--surface-1); border: 1px solid var(--border); border-radius: 12px; padding: 22px 24px; margin-bottom: 20px; }
.card-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; }
.card h2 { font-size: 19px; margin: 0; font-weight: 620; }
.num { color: var(--text-secondary); font-size: 13px; margin-right: 6px; }
.question { color: var(--text-secondary); margin: 2px 0 14px; font-style: italic; }
.badge { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; font-weight: 600; white-space: nowrap;
  border: 1px solid var(--border); border-radius: 999px; padding: 3px 10px; }
.badge .dot { width: 8px; height: 8px; border-radius: 50%; }
.badge.pass { color: var(--good-text); } .badge.pass .dot { background: var(--good); }
.badge.fail { color: var(--critical); } .badge.fail .dot { background: var(--critical); }
.result { display: grid; grid-template-columns: repeat(3, auto); justify-content: start; gap: 2px 28px; margin: 0 0 16px; }
.result dt { color: var(--text-secondary); font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }
.result dd { margin: 0; font-weight: 600; font-variant-numeric: tabular-nums; }
.explain { display: grid; grid-template-columns: 110px 1fr; gap: 6px 14px; margin: 0 0 14px; font-size: 14px; }
.explain dt { color: var(--text-secondary); }
.explain dd { margin: 0; }
.chart { margin: 8px 0 4px; }
.chart svg { display: block; width: 100%; height: auto; overflow: visible; }
.chart text { fill: var(--text-secondary); font-size: 11px; font-family: inherit; }
.chart .strong { fill: var(--text-primary); font-weight: 600; }
.chart .grid { stroke: var(--grid); stroke-width: 1; }
.chart .axis { stroke: var(--axis); stroke-width: 1; }
.chart .ref { stroke: var(--text-secondary); stroke-width: 1.5; stroke-dasharray: 6 4; }
.chart .mark { cursor: default; }
.chart .mark:hover, .chart .hit:hover + .mark { opacity: .8; }
.legend { display: flex; gap: 16px; flex-wrap: wrap; font-size: 13px; color: var(--text-secondary); margin: 6px 0 0; }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
.legend i { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
details { margin-top: 12px; font-size: 13px; }
summary { cursor: pointer; color: var(--text-secondary); }
table { border-collapse: collapse; margin-top: 8px; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 4px 14px 4px 0; border-bottom: 1px solid var(--grid); }
th { color: var(--text-secondary); font-weight: 500; }
td.n, th.n { text-align: right; }
pre { background: var(--code-bg); border-radius: 8px; padding: 12px; overflow-x: auto; white-space: pre-wrap; font-size: 12px; margin: 8px 0 0; }
#tip { position: fixed; pointer-events: none; background: var(--surface-1); color: var(--text-primary);
  border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; font-size: 13px;
  box-shadow: 0 4px 16px rgba(0,0,0,.12); opacity: 0; transition: opacity .08s; z-index: 10; max-width: 260px; }
#tip b { font-weight: 600; }
.foot { color: var(--text-secondary); font-size: 13px; margin-top: 28px; }
</style>
</head>
<body>
<div class="viz-root">
<main>
  <h1>Planted effects</h1>
  <p class="lede">The generated data contains ten deliberate patterns. Each eval question has one right answer because of them.
  Every card shows the pattern, how the generator plants it, the answer measured from the database with the eval's reference SQL, and a chart of the evidence.</p>
  <div class="summary" id="summary"></div>
  <div id="cards"></div>
  <p class="foot">Built by scripts/report_planted_effects.py from the database in DATABASE_URL and evals/planted_effects.json.
  This page contains the answers: never show it to the agent.</p>
</main>
<div id="tip" role="tooltip"></div>
</div>
<script>
const DATA = /*__DATA__*/null;
const MONTHS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const NS = "http://www.w3.org/2000/svg";

// ---------- formatting ----------
const money = v => v >= 1e6 ? "$" + (v/1e6).toFixed(2).replace(/\.?0+$/, "") + "M"
                 : v >= 1e4 ? "$" + Math.round(v/1e3) + "K" : "$" + Math.round(v).toLocaleString();
const moneyFull = v => "$" + Math.round(v).toLocaleString();
const pct = (v, d = 0) => (v * 100).toFixed(d) + "%";

// ---------- tiny DOM / SVG helpers ----------
function el(tag, attrs = {}, parent) {
  const n = tag === "svg" || ["g","rect","path","line","text","circle"].includes(tag)
    ? document.createElementNS(NS, tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "text") n.textContent = v; else if (k === "html") n.innerHTML = v; else n.setAttribute(k, v);
  }
  if (parent) parent.appendChild(n);
  return n;
}
const tip = document.getElementById("tip");
function hover(node, html) {
  node.addEventListener("mouseenter", () => { tip.innerHTML = html; tip.style.opacity = 1; });
  node.addEventListener("mousemove", e => {
    const w = tip.offsetWidth, x = e.clientX + 14 + w > innerWidth ? e.clientX - w - 14 : e.clientX + 14;
    tip.style.left = x + "px"; tip.style.top = (e.clientY + 14) + "px";
  });
  node.addEventListener("mouseleave", () => { tip.style.opacity = 0; });
}
function niceTicks(max, count = 4) {
  const raw = max / count, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw);
  const ticks = []; for (let t = 0; t <= max + step * 0.001; t += step) ticks.push(t);
  if (ticks[ticks.length - 1] < max) ticks.push(ticks[ticks.length - 1] + step);
  return ticks;
}
// Bar path: 4px rounded data end, square at the baseline.
function vbar(x, y, w, h) {
  const r = Math.min(4, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}
function hbar(x, y, w, h) {
  const r = Math.min(4, h / 2, w);
  return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`;
}
function table(parent, head, rows, numericCols = []) {
  const d = el("details", {}, parent); el("summary", { text: "Show data table" }, d);
  const t = el("table", {}, d), tr = el("tr", {}, el("thead", {}, t));
  head.forEach((h, i) => el("th", { text: h, class: numericCols.includes(i) ? "n" : "" }, tr));
  const tb = el("tbody", {}, t);
  rows.forEach(r => { const row = el("tr", {}, tb); r.forEach((c, i) => el("td", { text: c, class: numericCols.includes(i) ? "n" : "" }, row)); });
}
function legend(parent, items) {
  const l = el("div", { class: "legend" }, parent);
  items.forEach(([name, color]) => { const s = el("span", {}, l); el("i", { style: `background:var(${color})` }, s); s.append(name); });
}

// ---------- chart: vertical columns ----------
function columns(parent, { items, refLine, yFormat = money, height = 240, xLabel }) {
  const W = 760, H = height, m = { t: 16, r: 120, b: 28, l: 52 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" }, el("div", { class: "chart" }, parent));
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  const max = Math.max(...items.map(d => d.value), refLine ? refLine.value : 0);
  const ticks = niceTicks(max), top = ticks[ticks.length - 1];
  const y = v => m.t + ph - (v / top) * ph;
  ticks.forEach(t => {
    el("line", { x1: m.l, x2: m.l + pw, y1: y(t), y2: y(t), class: t === 0 ? "axis" : "grid" }, svg);
    el("text", { x: m.l - 8, y: y(t) + 4, "text-anchor": "end", text: yFormat(t) }, svg);
  });
  const band = pw / items.length, bw = Math.min(24, band - 2);
  items.forEach((d, i) => {
    const x = m.l + i * band + (band - bw) / 2;
    const hit = el("rect", { x: m.l + i * band, y: m.t, width: band, height: ph, fill: "transparent", class: "hit" }, svg);
    const bar = el("path", { d: vbar(x, y(d.value), bw, y(0) - y(d.value)), fill: `var(${d.color})`, class: "mark" }, svg);
    hover(hit, d.tip); hover(bar, d.tip);
    if (d.xLabel) el("text", { x: x + bw / 2, y: H - m.b + 16, "text-anchor": d.anchor || "middle", text: d.xLabel }, svg);
    if (d.label) el("text", { x: x + bw / 2, y: y(d.value) - 6, "text-anchor": "middle", class: "strong", text: d.label }, svg);
  });
  if (refLine) {
    el("line", { x1: m.l, x2: m.l + pw, y1: y(refLine.value), y2: y(refLine.value), class: "ref" }, svg);
    el("text", { x: m.l + pw + 6, y: y(refLine.value) - 2, text: refLine.name }, svg);
    el("text", { x: m.l + pw + 6, y: y(refLine.value) + 12, class: "strong", text: yFormat(refLine.value) }, svg);
  }
}

// ---------- chart: horizontal bars ----------
function bars(parent, { items, max, refLine, format, labelWidth = 130 }) {
  const rowH = 30, W = 760, m = { t: refLine ? 22 : 6, r: 70, b: 8, l: labelWidth };
  const H = m.t + items.length * rowH + m.b, pw = W - m.l - m.r;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" }, el("div", { class: "chart" }, parent));
  const top = max || Math.max(...items.map(d => d.value)) * 1.05;
  const x = v => m.l + (v / top) * pw;
  el("line", { x1: m.l, x2: m.l, y1: m.t - 4, y2: H - m.b, class: "axis" }, svg);
  items.forEach((d, i) => {
    const yy = m.t + i * rowH, bh = Math.min(20, rowH - 8), by = yy + (rowH - bh) / 2;
    el("text", { x: m.l - 10, y: yy + rowH / 2 + 4, "text-anchor": "end", class: d.strong ? "strong" : "", text: d.name }, svg);
    const hit = el("rect", { x: 0, y: yy, width: W, height: rowH, fill: "transparent", class: "hit" }, svg);
    const bar = el("path", { d: hbar(m.l, by, Math.max(1, x(d.value) - m.l), bh), fill: `var(${d.color})`, class: "mark" }, svg);
    hover(hit, d.tip); hover(bar, d.tip);
    el("text", { x: x(d.value) + 8, y: yy + rowH / 2 + 4, class: d.strong ? "strong" : "", text: format(d.value) + (d.flag ? "  " + d.flag : "") }, svg);
  });
  if (refLine) {
    el("line", { x1: x(refLine.value), x2: x(refLine.value), y1: m.t - 6, y2: H - m.b, class: "ref" }, svg);
    el("text", { x: x(refLine.value), y: 11, "text-anchor": "middle", text: refLine.name }, svg);
  }
}

// ---------- chart: tall segmented bars (one whole split into parts) ----------
function segmented(parent, { rows, parts }) {
  const W = 760, rowH = 46, lw = 120, H = rows.length * rowH;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" }, el("div", { class: "chart" }, parent));
  const pw = W - lw - 10;
  rows.forEach((row, ri) => {
    const yy = ri * rowH + 6, total = row.values.reduce((a, b) => a + b, 0);
    el("text", { x: lw - 10, y: yy + 18, "text-anchor": "end", class: "strong", text: row.name }, svg);
    let x = lw;
    row.values.forEach((v, i) => {
      const w = (v / total) * pw - 2; if (w <= 0) { x += 2; return; }
      const seg = el("rect", { x, y: yy, width: w, height: 28, rx: 4, fill: `var(${parts[i].color})`, class: "mark" }, svg);
      hover(seg, `<b>${parts[i].name}</b><br>${row.name}: ${pct(v / total, 1)}<br>${row.fmt(v)}`);
      const label = pct(v / total);
      if (w > 44) el("text", { x: x + 8, y: yy + 18, style: `fill:${parts[i].ink || "#ffffff"};font-size:12px;font-weight:600`, text: label }, svg);
      x += w + 2;
    });
  });
  legend(parent, parts.map(p => [p.name, p.color]));
}

// ---------- chart: dot plot (rows x value) ----------
function dots(parent, { rows, min, max, refLine, format }) {
  const W = 760, rowH = 30, m = { t: 24, r: 40, b: 26, l: 110 }, H = m.t + rows.length * rowH + m.b;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" }, el("div", { class: "chart" }, parent));
  const pw = W - m.l - m.r, x = v => m.l + ((v - min) / (max - min)) * pw;
  for (let t = Math.ceil(min * 20) / 20; t <= max + 1e-9; t += 0.05) {
    el("line", { x1: x(t), x2: x(t), y1: m.t - 4, y2: H - m.b, class: "grid" }, svg);
    el("text", { x: x(t), y: H - m.b + 16, "text-anchor": "middle", text: format(t) }, svg);
  }
  el("line", { x1: x(refLine.value), x2: x(refLine.value), y1: m.t - 8, y2: H - m.b, class: "ref" }, svg);
  el("text", { x: x(refLine.value), y: 11, "text-anchor": "middle", text: refLine.name }, svg);
  rows.forEach((row, i) => {
    const yy = m.t + i * rowH + rowH / 2;
    el("text", { x: m.l - 12, y: yy + 4, "text-anchor": "end", class: row.strong ? "strong" : "", text: row.name }, svg);
    el("line", { x1: m.l, x2: m.l + pw, y1: yy, y2: yy, class: "grid" }, svg);
    row.points.forEach(p => {
      const c = el("circle", { cx: x(p.value), cy: yy, r: p.highlight ? 6 : 5, fill: `var(${p.color})`,
                               stroke: "var(--surface-1)", "stroke-width": 2, class: "mark" }, svg);
      const hit = el("circle", { cx: x(p.value), cy: yy, r: 11, fill: "transparent" }, svg);
      hover(c, p.tip); hover(hit, p.tip);
      if (p.label) el("text", { x: x(p.value) + 12, y: yy + 4, class: "strong", text: p.label }, svg);
    });
  });
}

// ---------- the ten effects ----------
const BUILD = {
  q4_lift(box) {
    const rows = DATA.monthly;
    const rest = rows.filter(r => r[1] <= 10), avgRest = rest.reduce((a, r) => a + r[2], 0) / rest.length;
    columns(box, {
      items: rows.map(([y, mo, v]) => ({
        value: v, color: mo >= 11 ? "--series-1" : "--muted",
        xLabel: mo === 1 ? String(y) : "", anchor: "start",
        tip: `<b>${MONTHS[mo - 1]} ${y}</b><br>${moneyFull(v)}<br>${pct(v / avgRest - 1)} vs Jan to Oct average`,
      })),
      refLine: { value: avgRest, name: "Jan to Oct avg" },
    });
    legend(box, [["Nov and Dec", "--series-1"], ["Jan to Oct", "--muted"]]);
    table(box, ["Year", "Month", "Revenue"], rows.map(([y, mo, v]) => [y, MONTHS[mo - 1], moneyFull(v)]), [2]);
  },
  revenue_growth_2025(box) {
    const rows = DATA.yearly, by = Object.fromEntries(rows);
    columns(box, {
      height: 220,
      items: rows.map(([y, v]) => ({
        value: v, color: y === 2025 ? "--series-1" : "--muted",
        xLabel: y === 2026 ? "2026 (Jan to Nov)" : String(y),
        label: y === 2025 ? `${pct(v / by[2024] - 1, 1)} vs 2024` : "",
        tip: `<b>${y}${y === 2026 ? " (Jan to Nov)" : ""}</b><br>${moneyFull(v)}` + (by[y - 1] ? `<br>${pct(v / by[y - 1] - 1, 1)} vs ${y - 1}` : ""),
      })),
    });
    table(box, ["Year", "Revenue", "Change vs prior year"],
      rows.map(([y, v]) => [y === 2026 ? "2026 (Jan to Nov)" : y, moneyFull(v), by[y - 1] ? pct(v / by[y - 1] - 1, 1) : ""]), [1, 2]);
  },
  gold_revenue_share(box) {
    const order = ["Gold", "Silver", "Bronze"], t = Object.fromEntries(DATA.tiers.map(r => [r[0], r]));
    segmented(box, {
      parts: [{ name: "Gold", color: "--series-1" }, { name: "Silver", color: "--series-2" }, { name: "Bronze", color: "--series-3" }],
      rows: [
        { name: "Customers", values: order.map(k => t[k][1]), fmt: v => v.toLocaleString() + " customers" },
        { name: "Revenue", values: order.map(k => t[k][2]), fmt: moneyFull },
      ],
    });
    const nc = order.reduce((a, k) => a + t[k][1], 0), rv = order.reduce((a, k) => a + t[k][2], 0);
    table(box, ["Tier", "Customers", "Share of customers", "Revenue", "Share of revenue"],
      order.map(k => [k, t[k][1].toLocaleString(), pct(t[k][1] / nc, 1), moneyFull(t[k][2]), pct(t[k][2] / rv, 1)]), [1, 2, 3, 4]);
  },
  top_product_2025_revenue(box) {
    bars(box, {
      items: DATA.product_2025.map(([n, v], i) => ({ name: n, value: v, color: i === 0 ? "--series-1" : "--muted", strong: i === 0,
        tip: `<b>${n}</b><br>2025 revenue: ${moneyFull(v)}` })),
      format: money,
    });
    table(box, ["Product", "2025 revenue"], DATA.product_2025.map(([n, v]) => [n, moneyFull(v)]), [1]);
  },
  top_product_avg_sale_revenue(box) {
    bars(box, {
      items: DATA.product_avg.map(([n, v, c], i) => ({ name: n, value: v, color: i === 0 ? "--series-1" : "--muted", strong: i === 0,
        tip: `<b>${n}</b><br>Average sale: ${moneyFull(v)}<br>${c.toLocaleString()} sales` })),
      format: moneyFull,
    });
    table(box, ["Product", "Average revenue per sale", "Sales"], DATA.product_avg.map(([n, v, c]) => [n, moneyFull(v), c.toLocaleString()]), [1, 2]);
  },
  regions_below_target_2026(box) {
    bars(box, {
      items: DATA.regions.map(([n, a, t]) => {
        const below = a < t;
        return { name: n, value: a / t, color: below ? "--critical" : "--muted", strong: below, flag: below ? "▼ below target" : "",
                 tip: `<b>${n}</b><br>2026 revenue: ${moneyFull(a)}<br>Target: ${moneyFull(t)}<br>${pct(a / t, 1)} of target` };
      }),
      max: 1.2, refLine: { value: 1, name: "Target (100%)" }, format: v => pct(v, 1), labelWidth: 90,
    });
    table(box, ["Region", "2026 revenue (Jan to Nov)", "Target", "% of target"],
      DATA.regions.map(([n, a, t]) => [n, moneyFull(a), moneyFull(t), pct(a / t, 1)]), [1, 2, 3]);
  },
  churn_ratio_after_price_change(box) {
    const rows = DATA.churn_quarters;
    columns(box, {
      height: 220, yFormat: v => pct(v),
      items: rows.map(([y, q, n, c]) => {
        const after = y > 2025 || (y === 2025 && q >= 3);
        return { value: c / n, color: after ? "--series-1" : "--muted", xLabel: q === 1 ? String(y) : "", anchor: "start",
                 tip: `<b>Started ${y} Q${q}</b><br>${c} of ${n} canceled<br>Cancel rate ${pct(c / n, 1)}` };
      }),
    });
    legend(box, [["Started before Jul 2025", "--muted"], ["Started from Jul 2025", "--series-1"]]);
    table(box, ["Start quarter", "Subscriptions", "Canceled", "Cancel rate"],
      rows.map(([y, q, n, c]) => [`${y} Q${q}`, n, c, pct(c / n, 1)]), [1, 2, 3]);
  },
  top_churn_reason_after_change(box) {
    const reasons = ["Price", "Competitor", "Service", "No Usage"];
    const get = (p, r) => (DATA.churn_reasons.find(x => x[0] === p && x[1] === r) || [0, 0, 0])[2];
    segmented(box, {
      parts: [{ name: "Price", color: "--series-1" }, { name: "Competitor", color: "--series-2" },
              { name: "Service", color: "--series-3" }, { name: "No Usage", color: "--series-4", ink: "#0b0b0b" }],
      rows: [
        { name: "Before Jul 2025", values: reasons.map(r => get("before", r)), fmt: v => v + " cancellations" },
        { name: "From Jul 2025", values: reasons.map(r => get("after", r)), fmt: v => v + " cancellations" },
      ],
    });
    table(box, ["Reason", "Before Jul 2025", "From Jul 2025"], reasons.map(r => [r, get("before", r), get("after", r)]), [1, 2]);
  },
  best_channel_conversions_per_dollar(box) {
    bars(box, {
      items: DATA.channels.map(([ch, c, s, r], i) => ({ name: ch, value: r * 1000, color: i === 0 ? "--series-1" : "--muted", strong: i === 0,
        tip: `<b>${ch}</b><br>${c.toLocaleString()} conversions<br>${moneyFull(s)} spend<br>${(r * 1000).toFixed(1)} per $1,000` })),
      format: v => v.toFixed(1) + " per $1K", labelWidth: 90,
    });
    table(box, ["Channel", "Conversions", "Spend", "Conversions per $1,000"],
      DATA.channels.map(([ch, c, s, r]) => [ch, c.toLocaleString(), moneyFull(s), (r * 1000).toFixed(1)]), [1, 2, 3]);
  },
  departments_over_budget_10pct_2026(box) {
    const depts = [...new Set(DATA.budget_2026.map(r => r[0]))];
    const ratios = DATA.budget_2026.map(r => r[3] / r[2]);
    dots(box, {
      min: Math.floor(Math.min(...ratios) * 20) / 20, max: Math.ceil(Math.max(...ratios) * 20) / 20,
      refLine: { value: 1.1, name: "10% over budget" }, format: v => pct(v),
      rows: depts.map(d => {
        const pts = DATA.budget_2026.filter(r => r[0] === d).map(([, q, a, s]) => {
          const over = s > a * 1.1;
          return { value: s / a, highlight: over, color: over ? "--critical" : "--muted", label: over ? `▲ ${q}: ${pct(s / a)}` : "",
                   tip: `<b>${d} ${q} 2026</b><br>Budget ${moneyFull(a)}<br>Actual ${moneyFull(s)}<br>${pct(s / a, 1)} of budget` };
        });
        return { name: d, strong: pts.some(p => p.highlight), points: pts };
      }),
    });
    table(box, ["Department", "Quarter", "Budget", "Actual", "% of budget"],
      DATA.budget_2026.map(([d, q, a, s]) => [d, q, moneyFull(a), moneyFull(s), pct(s / a, 1)]), [2, 3, 4]);
  },
};

// ---------- page ----------
function fmtValue(e, v) {
  if (e.check === "ratio") return typeof v === "number" ? v.toFixed(3) : v;
  if (Array.isArray(v)) return v.map(x => typeof x === "object" ? Object.values(x).join(" ") : x).join(", ");
  return v;
}
const effects = DATA.effects, passed = effects.filter(e => e.passed).length;
const summary = document.getElementById("summary");
[["Effects passing", `${passed} of ${effects.length}`], ["Sales rows", "20,000"],
 ["Data period", "Jan 2023 to Nov 2026"]].forEach(([l, v]) => {
  const t = el("div", { class: "tile" }, summary); el("div", { class: "label", text: l }, t); el("div", { class: "value", text: v }, t);
});
const cards = document.getElementById("cards");
effects.forEach((e, i) => {
  const card = el("section", { class: "card", id: e.id }, cards);
  const head = el("div", { class: "card-head" }, card);
  const h = el("h2", {}, head); el("span", { class: "num", text: String(i + 1).padStart(2, "0") }, h); h.append(e.title);
  const b = el("span", { class: "badge " + (e.passed ? "pass" : "fail") }, head);
  el("span", { class: "dot" }, b); b.append(e.passed ? "✓ Pass" : "✗ Fail");
  el("p", { class: "question", text: "“" + e.question + "”" }, card);
  const res = el("dl", { class: "result" }, card);
  el("dt", { text: "Measured" }, res); el("dt", { text: "Expected" }, res); el("dt", { text: e.check === "ratio" ? "Allowed range" : "Check" }, res);
  el("dd", { text: fmtValue(e, e.got) }, res);
  el("dd", { text: fmtValue(e, e.expected) }, res);
  el("dd", { text: e.check === "ratio" ? `${(e.expected - e.tolerance).toFixed(2)} to ${(e.expected + e.tolerance).toFixed(2)}`
                                       : (e.check === "exact" ? "Exact match" : "Same set") }, res);
  const ex = el("dl", { class: "explain" }, card);
  [["What's planted", e.planted], ["How", e.how], ["Chart", e.read]].forEach(([k, v]) => { el("dt", { text: k }, ex); el("dd", { text: v }, ex); });
  BUILD[e.id](card);
  const d = el("details", {}, card); el("summary", { text: "Show reference SQL" }, d); el("pre", { text: e.reference_sql }, d);
});
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
