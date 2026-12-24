"""Single-file interactive dashboard (docs/dashboard/index.html, servable by GitHub Pages).

Charts are Plotly specs built here as plain dicts, rendered by plotly.js from a CDN.
Every chart has hover tooltips and a table view; colours follow the light and dark
chart tokens and switch with the theme.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .config import DOCS_DIR, Config
from .figures import SERIES, STATUS, STATUS_LABEL

PLOTLY_CDN = "https://cdn.jsdelivr.net/npm/plotly.js-dist-min@4.1.1/plotly.min.js"
ORDER = ["GREEN", "YELLOW", "ORANGE", "RED"]


def _j(obj) -> str:
    def default(o):
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return None if np.isnan(o) else float(o)
        if isinstance(o, (pd.Timestamp,)):
            return o.strftime("%Y-%m-%d")
        if isinstance(o, np.ndarray):
            return o.tolist()
        return str(o)
    return json.dumps(obj, default=default, allow_nan=False).replace("</", "<\\/")


def _clean(v):
    if isinstance(v, float) and (np.isnan(v) or np.isinf(v)):
        return None
    return v


def _table(df: pd.DataFrame, fmt: dict | None = None, cls: str = "") -> str:
    fmt = fmt or {}
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    rows = []
    for r in df.itertuples(index=False):
        cells = []
        for c, v in zip(df.columns, r, strict=False):
            if v is None or (isinstance(v, float) and np.isnan(v)):
                s = ""
            elif c in fmt:
                s = fmt[c](v)
            else:
                s = str(v)
            num = isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool)
            cells.append(f'<td class="{"num" if num else ""}">{html.escape(s)}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return f'<table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def _layout(**kw) -> dict:
    base = {
        "margin": {"l": 10, "r": 20, "t": 10, "b": 40},
        "paper_bgcolor": "rgba(0,0,0,0)", "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"family": "system-ui, -apple-system, Segoe UI, sans-serif", "size": 13, "color": "#191919"},
        "hoverlabel": {"font": {"size": 13}},
        "xaxis": {"gridcolor": "#e7e7e7", "linecolor": "#c2c2c2", "zeroline": False, "automargin": True,
                  "tickfont": {"color": "#666666"}, "title": {"font": {"color": "#666666"}}},
        "yaxis": {"gridcolor": "#e7e7e7", "linecolor": "#c2c2c2", "zeroline": False, "automargin": True,
                  "tickfont": {"color": "#666666"}, "title": {"font": {"color": "#666666"}}},
        "legend": {"orientation": "h", "y": -0.25, "x": 0, "font": {"size": 12}},
        "showlegend": True,
    }
    for k, v in kw.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            base[k] = {**base[k], **v}
        else:
            base[k] = v
    return base


# ---------------------------------------------------------------------------
# Chart specs
# ---------------------------------------------------------------------------
def spec_status_by_field(R: dict) -> dict:
    t = R["status_by_field"].copy()
    t.loc["All wells"] = t.sum()
    share = t.div(t.sum(axis=1), axis=0)
    data = []
    for cat in ORDER:
        data.append({
            "type": "bar", "orientation": "h", "name": STATUS_LABEL[cat], "y": list(t.index), "x": share[cat].round(4).tolist(),
            "customdata": t[cat].tolist(), "marker": {"color": STATUS[cat], "line": {"width": 2, "color": "var(--surface)"}},
            "text": [str(v) if v / max(1, n) >= 0.06 else "" for v, n in zip(t[cat], t.sum(axis=1), strict=False)],
            "textposition": "inside", "insidetextanchor": "middle", "textangle": 0, "constraintext": "none",
            "textfont": {"color": "#0b0b0b" if cat == "YELLOW" else "#ffffff", "size": 13},
            "hovertemplate": "%{y}<br>" + STATUS_LABEL[cat] + ": %{customdata} wells (%{x:.0%})<extra></extra>",
        })
    lay = _layout(barmode="stack", bargap=0.35, height=320, legend={"traceorder": "normal"},
                  xaxis={"tickformat": ".0%", "range": [0, 1]}, yaxis={"autorange": "reversed"})
    return {"data": data, "layout": lay}


def spec_status_trend(R: dict, cfg: Config) -> dict:
    h = R["history_counts"]
    h = h[h.index >= cfg.history_start]
    data = [{"type": "scatter", "mode": "lines+markers", "name": STATUS_LABEL[c], "x": [d.strftime("%Y-%m-%d") for d in h.index],
             "y": h[c].tolist(), "line": {"color": STATUS[c], "width": 2}, "marker": {"size": 7},
             "hovertemplate": "%{x|%b %Y}: %{y} wells<extra>" + c.title() + "</extra>"} for c in ORDER]
    return {"data": data, "layout": _layout(height=320, yaxis={"title": {"text": "Wells"}, "rangemode": "tozero"},
                                            hovermode="x unified")}


def spec_pressure_top(R: dict) -> tuple[dict, pd.DataFrame]:
    lt = R["latest"].copy()
    lt["pct"] = lt["pressure_psi"] / lt["mawop_psi"]
    top = lt.sort_values("pct", ascending=False).head(15).iloc[::-1]
    labels = (top["well_name"] + " " + top["annulus_name"] + "-ann").tolist()
    data = [{"type": "bar", "orientation": "h", "y": labels, "x": top["pct"].round(3).tolist(), "name": "Latest % of MAWOP",
             "marker": {"color": SERIES[0]}, "width": 0.55,
             "customdata": np.column_stack([top["pressure_psi"].round(0), top["mawop_psi"].round(0), top["reading_date"]]).tolist(),
             "hovertemplate": "%{y}<br>%{customdata[0]:,} psi of MAWOP %{customdata[1]:,} psi (%{x:.0%})"
                              "<br>reading %{customdata[2]}<extra></extra>"}]
    shapes = [{"type": "line", "x0": v, "x1": v, "yref": "paper", "y0": 0, "y1": 1,
               "line": {"color": "#666666", "width": 1.5, "dash": "dash"}} for v in (0.8, 1.0)]
    ann = [{"x": v, "y": 1.02, "yref": "paper", "text": t, "showarrow": False, "font": {"color": "#666666", "size": 12},
            "xanchor": "center", "yanchor": "bottom"} for v, t in ((0.8, "80% MAWOP"), (1.0, "MAWOP"))]
    lay = _layout(height=470, showlegend=False, shapes=shapes, annotations=ann, margin={"t": 30},
                  xaxis={"tickformat": ".0%", "range": [0, max(1.1, top["pct"].max() * 1.05)]})
    tbl = top.iloc[::-1][["well_name", "annulus_name", "reading_date", "pressure_psi", "mawop_psi", "pct"]]
    return {"data": data, "layout": lay}, tbl


def spec_explorer(R: dict, wells: list[str]) -> dict:
    rd = R["readings"].merge(R["wells"][["well_id", "well_name"]], on="well_id")
    rd = rd[rd["well_name"].isin(wells)].copy()
    rd["pct"] = rd["pressure_psi"] / rd["mawop_psi"]
    rd["week"] = rd["reading_date"].dt.to_period("W").dt.end_time.dt.normalize()
    wk = rd.groupby(["well_name", "annulus_name", "week"]).agg(pct=("pct", "max"), psi=("pressure_psi", "max")).reset_index()
    series = {}
    for (w, a), d in wk.groupby(["well_name", "annulus_name"]):
        series.setdefault(w, {})[a] = {"x": d["week"].dt.strftime("%Y-%m-%d").tolist(), "y": d["pct"].round(3).tolist(),
                                       "psi": d["psi"].round(0).tolist()}
    return series


def spec_compliance(R: dict) -> dict:
    c = R["compliance"]["by_class"].sort_values("on_time_pct")
    data = [{"type": "bar", "orientation": "h", "y": c["facility_class"].tolist(), "x": c["on_time_pct"].round(1).tolist(),
             "marker": {"color": SERIES[0]}, "width": 0.5, "text": [f"{v:.1f}%" for v in c["on_time_pct"]],
             "textposition": "inside", "insidetextanchor": "start", "textfont": {"color": "#ffffff"},
             "customdata": c["tests"].tolist(),
             "hovertemplate": "%{y}<br>%{x:.1f}% on time of %{customdata} tests<extra></extra>"}]
    overall = R["compliance"]["overall_on_time_pct"]
    lay = _layout(height=260, showlegend=False, margin={"t": 30},
                  shapes=[{"type": "line", "x0": overall, "x1": overall, "yref": "paper", "y0": 0, "y1": 1,
                           "line": {"color": "#666666", "width": 1.5, "dash": "dash"}}],
                  annotations=[{"x": overall, "y": 1.02, "yref": "paper", "text": f"All tests {overall:.1f}%",
                                "showarrow": False, "font": {"color": "#666666", "size": 12}, "yanchor": "bottom"}],
                  xaxis={"range": [0, 100], "ticksuffix": "%"})
    return {"data": data, "layout": lay}


def spec_failure_rates(R: dict) -> dict:
    r = R["rates_by_type_location"]
    order = R["rates_by_type"].sort_values("rate_per_100_element_years")["element_type"].tolist()
    data = []
    for i, loc in enumerate(["OFFSHORE", "ONSHORE"]):
        d = r[r["location"] == loc].set_index("element_type").reindex(order).dropna(subset=["rate_per_100_element_years"])
        data.append({"type": "scatter", "mode": "markers", "name": loc.title(), "y": d.index.tolist(), "orientation": "h",
                     "x": d["rate_per_100_element_years"].round(2).tolist(),
                     "error_x": {"type": "data", "symmetric": False,
                                 "array": (d["ci_high"] - d["rate_per_100_element_years"]).round(2).tolist(),
                                 "arrayminus": (d["rate_per_100_element_years"] - d["ci_low"]).round(2).tolist(),
                                 "color": SERIES[i], "thickness": 2, "width": 0},
                     "marker": {"color": SERIES[i], "size": 10, "line": {"width": 2, "color": "#ffffff"}},
                     "customdata": np.column_stack([d["failures"], d["exposure_years"].round(0), d["ci_low"].round(1),
                                                    d["ci_high"].round(1)]).tolist(),
                     "hovertemplate": "%{y} " + loc.lower() + ": %{x:.1f} per 100 element-years<br>"
                                      "95% CI %{customdata[2]}-%{customdata[3]}<br>%{customdata[0]} failures in "
                                      "%{customdata[1]} element-years<extra></extra>"})
    lay = _layout(height=360, xaxis={"title": {"text": "Failures per 100 element-years (95% CI)"}, "rangemode": "tozero"},
                  yaxis={"categoryorder": "array", "categoryarray": order}, scattermode="group", scattergap=0.6)
    return {"data": data, "layout": lay}


def spec_aft(R: dict) -> tuple[dict, pd.DataFrame]:
    aft = R["aft"].loc[["vendor_B", "vendor_C", "h2s", "offshore"]].iloc[::-1]
    labels = {"vendor_B": "Vendor B vs A", "vendor_C": "Vendor C vs A", "h2s": "H2S service", "offshore": "Offshore vs onshore"}
    names = [labels[k] for k in aft.index]
    data = [{"type": "scatter", "mode": "markers", "name": "Estimate (95% CI)", "y": names, "x": aft["time_ratio"].round(3).tolist(),
             "error_x": {"type": "data", "symmetric": False, "array": (aft["ci_high"] - aft["time_ratio"]).round(3).tolist(),
                         "arrayminus": (aft["time_ratio"] - aft["ci_low"]).round(3).tolist(), "color": SERIES[0],
                         "thickness": 2, "width": 0},
             "marker": {"color": SERIES[0], "size": 11, "line": {"width": 2, "color": "#ffffff"}},
             "customdata": np.column_stack([aft["ci_low"].round(2), aft["ci_high"].round(2), aft["p_value"].round(4)]).tolist(),
             "hovertemplate": "%{y}: time ratio %{x:.2f}<br>95% CI %{customdata[0]}-%{customdata[1]}, p = %{customdata[2]}"
                              "<extra></extra>"}]
    truth = R.get("aft_truth")
    if truth:
        data.append({"type": "scatter", "mode": "markers", "name": "Value used in the simulation", "y": names,
                     "x": [truth[k] for k in aft.index],
                     "marker": {"symbol": "diamond-open", "size": 12, "color": "#191919", "line": {"width": 2}},
                     "hovertemplate": "%{y}: simulated %{x:.2f}<extra></extra>"})
    lay = _layout(height=380, margin={"t": 30, "b": 70}, legend={"y": -0.42},
                  xaxis={"type": "log", "title": {"text": "Time ratio (below 1 = shorter life)"},
                                                        "tickvals": [0.3, 0.5, 0.7, 1, 1.5, 2, 3], "range": [np.log10(0.28), np.log10(3.4)]},
                  shapes=[{"type": "line", "x0": 1, "x1": 1, "yref": "paper", "y0": 0, "y1": 1,
                           "line": {"color": "#666666", "width": 1.5, "dash": "dash"}}],
                  annotations=[{"x": 0, "y": 1.02, "yref": "paper", "text": "No effect = 1", "showarrow": False,
                                "font": {"color": "#666666", "size": 12}, "yanchor": "bottom", "xanchor": "left"}])
    tbl = aft.iloc[::-1].reset_index().rename(columns={"covariate": "factor"})
    tbl["factor"] = tbl["factor"].map(labels)
    if truth:
        tbl["simulated"] = [truth[k] for k in R["aft"].loc[["vendor_B", "vendor_C", "h2s", "offshore"]].index]
    return {"data": data, "layout": lay}, tbl


def spec_dq(R: dict) -> dict:
    sc = R["dq_scorecard"]
    sc = sc[sc["records_failed"] > 0].sort_values("records_failed")
    data = [{"type": "bar", "orientation": "h", "y": (sc["rule_id"] + "  " + sc["short_name"]).tolist(),
             "x": sc["records_failed"].tolist(), "marker": {"color": SERIES[0]}, "width": 0.55,
             "customdata": np.column_stack([sc["dimension"], sc["records_checked"], sc["pass_rate_pct"]]).tolist(),
             "hovertemplate": "%{y}<br>%{x:,} of %{customdata[1]:,} records (%{customdata[0]})<br>pass rate "
                              "%{customdata[2]}%<extra></extra>"}]
    return {"data": data, "layout": _layout(height=420, showlegend=False,
                                            xaxis={"type": "log", "title": {"text": "Records flagged (log scale)"},
                                                   "tickvals": [1, 10, 100, 1000], "ticktext": ["1", "10", "100", "1,000"]})}


# ---------------------------------------------------------------------------
PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Well Integrity Dashboard (synthetic data)</title>
<style>
:root { color-scheme: light; --surface:#ffffff; --page:#f9f9f9; --ink:#191919; --ink2:#666666; --grid:#e7e7e7;
        --axis:#c2c2c2; --border:rgba(11,11,11,0.10); --accent:#257de0; --chip:#f1f1f1; }
@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) { color-scheme: dark; --surface:#191919; --page:#0b0b0b; --ink:#efefef;
        --ink2:#9c9c9c; --grid:#303030; --axis:#474747; --border:rgba(255,255,255,0.10); --accent:#338ced; --chip:#262626; }
}
:root[data-theme="dark"] { color-scheme: dark; --surface:#191919; --page:#0b0b0b; --ink:#efefef; --ink2:#9c9c9c;
        --grid:#303030; --axis:#474747; --border:rgba(255,255,255,0.10); --accent:#338ced; --chip:#262626; }
* { box-sizing: border-box; }
body { margin:0; background:var(--page); color:var(--ink); font-family:system-ui,-apple-system,"Segoe UI",sans-serif; font-size:15px; line-height:1.5; }
header { padding:28px 32px 8px; max-width:1320px; margin:0 auto; }
header h1 { margin:0; font-size:26px; font-weight:650; }
header p { margin:4px 0 0; color:var(--ink2); }
.notice { display:inline-block; margin-top:10px; padding:4px 10px; border-radius:999px; background:var(--chip); color:var(--ink2); font-size:13px; }
.toggle { float:right; border:1px solid var(--border); background:var(--surface); color:var(--ink); border-radius:8px; padding:6px 12px; cursor:pointer; font:inherit; font-size:13px; }
main { max-width:1320px; margin:0 auto; padding:8px 32px 48px; }
.tiles { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; margin:16px 0 8px; }
.tile { background:var(--surface); border:1px solid var(--border); border-radius:12px; padding:14px 16px; }
.tile .label { color:var(--ink2); font-size:13px; }
.tile .value { font-size:28px; font-weight:600; margin-top:2px; }
.tile .sub { color:var(--ink2); font-size:12.5px; }
.status-dot { display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:6px; vertical-align:middle; }
h2 { font-size:19px; margin:30px 0 4px; font-weight:650; }
.lead { color:var(--ink2); margin:0 0 12px; max-width:980px; }
.grid2 { display:grid; grid-template-columns:repeat(auto-fit,minmax(520px,1fr)); gap:16px; }
.card { background:var(--surface); border:1px solid var(--border); border-radius:12px; padding:16px 18px 10px; min-width:0; }
.card h3 { margin:0; font-size:15.5px; font-weight:600; }
.card .sub { color:var(--ink2); font-size:13px; margin:2px 0 6px; }
details { margin:4px 0 6px; }
summary { cursor:pointer; color:var(--ink2); font-size:13px; }
table { border-collapse:collapse; width:100%; font-size:13px; margin-top:6px; }
th { text-align:left; color:var(--ink2); font-weight:600; border-bottom:1px solid var(--axis); padding:6px 8px; white-space:nowrap; }
td { border-bottom:1px solid var(--grid); padding:6px 8px; vertical-align:top; }
td:first-child { white-space:nowrap; }
td.num { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
.tablewrap { overflow-x:auto; max-height:520px; overflow-y:auto; }
.filters { display:flex; gap:12px; flex-wrap:wrap; align-items:center; margin:6px 0 10px; }
.filters label { color:var(--ink2); font-size:13px; }
select { font:inherit; font-size:13px; padding:5px 8px; border-radius:8px; border:1px solid var(--border); background:var(--surface); color:var(--ink); }
.badge { display:inline-block; padding:1px 8px; border-radius:999px; font-size:12px; font-weight:600; white-space:nowrap; }
.b-GREEN { background:#0aac23; color:#fff; } .b-YELLOW { background:#fbb315; color:#0b0b0b; }
.b-ORANGE { background:#f18a59; color:#0b0b0b; } .b-RED { background:#dc3c3d; color:#fff; }
.b-VERY { background:#dc3c3d; color:#fff; } .b-HIGH { background:#f18a59; color:#0b0b0b; }
.b-MEDIUM { background:#fbb315; color:#0b0b0b; } .b-LOW { background:#0aac23; color:#fff; }
footer { color:var(--ink2); font-size:13px; max-width:1320px; margin:0 auto; padding:0 32px 40px; }
.plot { width:100%; }
</style>
<script src="__PLOTLY__"></script>
</head>
<body>
<header>
  <button class="toggle" id="themeToggle" type="button" aria-label="Switch colour theme">Switch theme</button>
  <h1>Well Integrity Dashboard</h1>
  <p>WIMS analytics for three fields (two offshore, one onshore) &middot; status as of <strong>__ASOF__</strong></p>
  <span class="notice">Synthetic data generated for a portfolio project. Fields, wells and vendors are fictional.</span>
</header>
<main>
<section class="tiles" aria-label="Key figures">__TILES__</section>

<h2>Where the fleet stands</h2>
<p class="lead">Every well gets a traffic-light category from the rule book (first matching rule wins). Hover a bar or a point for counts; open the table view for the numbers.</p>
<div class="grid2">
  <div class="card"><h3>Integrity category by field</h3><div class="sub">Share of wells; labels are well counts</div>
    <div id="c_status" class="plot"></div><details><summary>Table view</summary>__T_STATUS__</details></div>
  <div class="card"><h3>Category at each month end</h3><div class="sub">Same rules recomputed for every month end</div>
    <div id="c_trend" class="plot"></div><details><summary>Table view</summary>__T_TREND__</details></div>
</div>

<h2>Priority list</h2>
<p class="lead">Risk = likelihood (what the data says about barriers and pressures) x consequence (offshore, manned, gas service, H2S). Each row carries the main driver and the next action.</p>
<div class="card">
  <div class="filters">
    <label for="f_field">Field</label><select id="f_field"><option value="">All</option>__FIELD_OPTS__</select>
    <label for="f_prio">Priority</label><select id="f_prio"><option value="">All</option><option>VERY HIGH</option><option>HIGH</option><option>MEDIUM</option><option>LOW</option></select>
    <span id="f_count" class="sub"></span>
  </div>
  <div class="tablewrap">__T_RISK__</div>
</div>

<h2>Annulus pressure and sustained casing pressure</h2>
<p class="lead">Pressures are shown as a share of MAWOP so annuli with different ratings can be compared on one axis. The build-up model flags annuli whose pressure rebuilds towards a source after a bleed or after an onset.</p>
<div class="grid2">
  <div class="card"><h3>Annuli closest to MAWOP</h3><div class="sub">Latest valid reading, top 15</div>
    <div id="c_press" class="plot"></div><details><summary>Table view</summary>__T_PRESS__</details></div>
  <div class="card"><h3>Annulus explorer</h3><div class="sub">Weekly maximum, % of MAWOP, priority wells</div>
    <div class="filters"><label for="f_well">Well</label><select id="f_well">__WELL_OPTS__</select></div>
    <div id="c_explore" class="plot"></div></div>
</div>
<div class="card" style="margin-top:16px"><h3>Annuli with an SCP signature in the data</h3>
  <div class="sub">Estimated source pressure (Ps) and time constant (tau) from the build-up model; projected share of MAWOP if not bled</div>
  <div class="tablewrap">__T_SCP__</div></div>

<h2>Barrier tests and reliability</h2>
<div class="grid2">
  <div class="card"><h3>Tests done by the due date</h3><div class="sub">__CHI__</div>
    <div id="c_comp" class="plot"></div><details><summary>Table view</summary>__T_COMP__</details></div>
  <div class="card"><h3>What shortens element life</h3><div class="sub">Weibull AFT, interval censored between tests, left truncated, adjusted for element type</div>
    <div id="c_aft" class="plot"></div><details><summary>Table view</summary>__T_AFT__</details></div>
</div>
<div class="card" style="margin-top:16px"><h3>Failure rate by element type</h3><div class="sub">Failures found by tests per 100 element-years; exposure counted up to each element's last test</div>
  <div id="c_rates" class="plot"></div><details><summary>Table view</summary>__T_RATES__</details></div>

<h2>Data quality</h2>
<p class="lead">__DQ_LEAD__</p>
<div class="card"><h3>Exceptions by rule</h3><div class="sub">Rules with zero exceptions not shown</div>
  <div id="c_dq" class="plot"></div></div>
<div class="card" style="margin-top:16px"><h3>Rule catalogue and pass rates</h3><div class="sub">Excluded = flagged rows are left out of the analytics views (never deleted); owner = who corrects the source</div>
  <div class="tablewrap">__T_DQ__</div></div>
</main>
<footer>Built with Python, SQLite and plotly.js from the repository's pipeline (<code>python -m wims all</code>). Rules: config/wims_rules.yaml. Simplified MAWOP after API RP 90; SSSV leak acceptance after API RP 14B; barrier envelopes after ISO 16530-1 concepts. Not an operator standard.</footer>
<script>
const SPECS = __SPECS__;
const EXPLORER = __EXPLORER__;
const DARK = {font:"#efefef", ink2:"#9c9c9c", grid:"#303030", axis:"#474747", surface:"#191919", ann:["#338ced","#e76624","#00a888"]};
const LIGHT = {font:"#191919", ink2:"#666666", grid:"#e7e7e7", axis:"#c2c2c2", surface:"#ffffff", ann:["#257de0","#f47230","#00b894"]};
const CFG = {displaylogo:false, responsive:true, modeBarButtonsToRemove:["lasso2d","select2d","autoScale2d","toggleSpikelines"]};
function isDark(){ const t=document.documentElement.getAttribute("data-theme");
  return t ? t==="dark" : window.matchMedia("(prefers-color-scheme: dark)").matches; }
function themeLayout(p){ return {"font.color":p.font, "xaxis.gridcolor":p.grid, "yaxis.gridcolor":p.grid,
  "xaxis.linecolor":p.axis, "yaxis.linecolor":p.axis, "xaxis.tickfont.color":p.ink2, "yaxis.tickfont.color":p.ink2,
  "xaxis.title.font.color":p.ink2, "yaxis.title.font.color":p.ink2}; }
function draw(id, spec){ const p=isDark()?DARK:LIGHT; const s=JSON.parse(JSON.stringify(spec));
  (s.data||[]).forEach(t=>{ if(t.marker&&t.marker.line&&t.marker.line.color) t.marker.line.color=p.surface;
    if(t.marker&&String(t.marker.symbol||"").includes("open")) t.marker.color=p.font; });
  (s.layout.shapes||[]).forEach(sh=>{ if(sh.line) sh.line.color=p.ink2; });
  (s.layout.annotations||[]).forEach(a=>{ if(a.font) a.font.color=p.ink2; });
  Plotly.newPlot(id, s.data, s.layout, CFG).then(()=>Plotly.relayout(id, themeLayout(p))); }
function drawExplorer(){ const w=document.getElementById("f_well").value; const p=isDark()?DARK:LIGHT;
  const names=Object.keys(EXPLORER[w]||{}).sort();
  const data=names.map((a,i)=>({type:"scatter", mode:"lines", name:a+"-annulus", x:EXPLORER[w][a].x, y:EXPLORER[w][a].y,
     customdata:EXPLORER[w][a].psi, line:{color:p.ann[i%3], width:2},
     hovertemplate:"%{x|%d %b %Y}<br>"+a+"-annulus %{customdata:,} psi (%{y:.0%} of MAWOP)<extra></extra>"}));
  const ymax=Math.max(1.1, ...names.flatMap(a=>EXPLORER[w][a].y))*1.05;
  const layout={height:360, margin:{l:10,r:20,t:30,b:40}, paper_bgcolor:"rgba(0,0,0,0)", plot_bgcolor:"rgba(0,0,0,0)",
     font:{family:"system-ui, -apple-system, Segoe UI, sans-serif", size:13, color:p.font}, hovermode:"x unified",
     legend:{orientation:"h", y:-0.2, x:0},
     xaxis:{gridcolor:p.grid, linecolor:p.axis, tickfont:{color:p.ink2}, automargin:true},
     yaxis:{gridcolor:p.grid, linecolor:p.axis, tickfont:{color:p.ink2}, tickformat:".0%", range:[0,ymax], automargin:true},
     shapes:[0.8,1.0].map(v=>({type:"line", xref:"paper", x0:0, x1:1, y0:v, y1:v, line:{color:p.ink2, width:1.5, dash:"dash"}})),
     annotations:[[0.8,"80% MAWOP"],[1.0,"MAWOP"]].map(([v,t])=>({xref:"paper", x:0, y:v, text:t, showarrow:false,
        xanchor:"left", yanchor:"bottom", font:{color:p.ink2, size:12}}))};
  Plotly.newPlot("c_explore", data, layout, CFG); }
function drawAll(){ for (const [id,spec] of Object.entries(SPECS)) draw(id, spec); drawExplorer(); }
document.getElementById("f_well").addEventListener("change", drawExplorer);
document.getElementById("themeToggle").addEventListener("click", ()=>{
  document.documentElement.setAttribute("data-theme", isDark() ? "light" : "dark"); drawAll(); });
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawAll);
function filterRisk(){ const f=document.getElementById("f_field").value, p=document.getElementById("f_prio").value; let n=0;
  document.querySelectorAll("#riskTable tbody tr").forEach(tr=>{ const ok=(!f||tr.dataset.field===f)&&(!p||tr.dataset.prio===p);
    tr.style.display=ok?"":"none"; if(ok) n++; });
  document.getElementById("f_count").textContent=n+" wells"; }
document.getElementById("f_field").addEventListener("change", filterRisk);
document.getElementById("f_prio").addEventListener("change", filterRisk);
if (window.Plotly) { drawAll(); } else { document.querySelectorAll(".plot").forEach(d=>d.textContent="Charts need plotly.js from the CDN; the table views still work."); }
filterRisk();
</script>
</body>
</html>
"""


def _risk_table(risk: pd.DataFrame) -> str:
    cols = ["well_name", "field_code", "facility_code", "category", "likelihood", "consequence", "risk_score", "priority",
            "driver", "recommended_action"]
    head = ["Well", "Field", "Facility", "Category", "L", "C", "Score", "Priority", "Main driver", "Next action"]
    rows = []
    for r in risk[cols].itertuples(index=False):
        prio_cls = "VERY" if r.priority == "VERY HIGH" else r.priority
        cat = r.category if isinstance(r.category, str) else ""
        rows.append(
            f'<tr data-field="{r.field_code}" data-prio="{r.priority}"><td>{html.escape(r.well_name)}</td>'
            f"<td>{r.field_code}</td><td>{r.facility_code}</td>"
            f'<td><span class="badge b-{cat}">{cat.title()}</span></td><td class="num">{r.likelihood}</td>'
            f'<td class="num">{r.consequence}</td><td class="num">{r.risk_score}</td>'
            f'<td><span class="badge b-{prio_cls}">{r.priority.title()}</span></td>'
            f"<td>{html.escape(str(r.driver))}</td><td>{html.escape(str(r.recommended_action))}</td></tr>")
    return (f'<table id="riskTable"><thead><tr>{"".join(f"<th>{h}</th>" for h in head)}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def _tiles(R: dict) -> str:
    k = R["kpis"]
    cc = k["category_counts"]
    tiles = [
        ("Wells", f"{k['wells']}", f"{k['offshore_wells']} offshore, {k['onshore_wells']} onshore, {k['annuli']} annuli"),
        ("Green wells", f"{k['pct_green']:.0f}%", f"{cc['GREEN']} of {k['wells']}"),
        ("Orange or red wells", f"{cc['ORANGE'] + cc['RED']}", f"{cc['ORANGE']} orange, {cc['RED']} red"),
        ("Open SCP anomalies", f"{k['annuli_scp_confirmed_open']}",
         (f"plus {k['annuli_trend_flag_not_diagnosed']} annuli flagged by the data, not yet diagnosed"
          if k["annuli_trend_flag_not_diagnosed"] else "every annulus flagged by the data is diagnosed")),
        ("Tests on time", f"{k['tests_on_time_pct']:.1f}%", f"{k['elements_overdue_now']} elements overdue now"),
        ("High-priority wells", f"{k['wells_very_high_or_high_priority']}", "very high or high risk score"),
        ("Data-quality pass rate", f"{k['dq_overall_pass_pct']:.2f}%", f"{k['dq_records_flagged']:,} records flagged by {k['dq_rules']} rules"),
    ]
    out = []
    for label, value, sub in tiles:
        out.append(f'<div class="tile"><div class="label">{label}</div><div class="value">{value}</div>'
                   f'<div class="sub">{html.escape(sub)}</div></div>')
    return "".join(out)


def build_dashboard(R: dict, cfg: Config, out: Path | None = None, inline_js: bool = False) -> Path:
    out = out or (DOCS_DIR / "dashboard" / "index.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    specs = {"c_status": spec_status_by_field(R), "c_trend": spec_status_trend(R, cfg), "c_comp": spec_compliance(R),
             "c_rates": spec_failure_rates(R), "c_dq": spec_dq(R)}
    specs["c_press"], t_press = spec_pressure_top(R)
    specs["c_aft"], t_aft = spec_aft(R)
    risk = R["risk"]
    focus = risk.head(12)["well_name"].tolist()
    explorer = spec_explorer(R, focus)

    t_status = R["status_by_field"].copy()
    t_status.loc["All wells"] = t_status.sum()
    t_status = t_status.reset_index().rename(columns={"field_code": "Field"})
    h = R["history_counts"]
    t_trend = h[h.index >= cfg.history_start].reset_index()
    t_trend["status_date"] = t_trend["status_date"].dt.strftime("%Y-%m-%d")
    scr = R["scp_screen"].merge(R["wells"][["well_id", "well_name"]], on="well_id")
    scr = scr.merge(R["diag"][["annulus_id", "diag_scp"]], on="annulus_id", how="left")
    flagged = scr[scr["trend_flag"]].sort_values("projected_pct_of_mawop", ascending=False)
    t_scp = pd.DataFrame({
        "Well": flagged["well_name"], "Annulus": flagged["annulus_name"], "Signature": flagged["signature"],
        "First flagged": pd.to_datetime(flagged["first_flag_month_end"]).dt.strftime("%Y-%m"),
        "Flagged now": flagged["current_flag"].map({True: "yes", False: "no"}),
        "Ps (psi)": flagged["ps_hat"].round(0), "tau (days)": flagged["tau_hat"].round(1),
        "MAWOP (psi)": flagged["mawop_psi"].round(0), "Ps / MAWOP": (100 * flagged["projected_pct_of_mawop"]).round(0),
        "Confirmed by 24-h test": flagged["diag_scp"].map({True: "yes"}).fillna("no"),
    })
    comp = R["compliance"]
    chi = comp["chi2"]
    sc = R["dq_scorecard"]
    t_dq = sc[["rule_id", "short_name", "dimension", "records_checked", "records_failed", "pass_rate_pct",
               "excluded_from_analytics", "data_owner"]].rename(columns={
        "rule_id": "Rule", "short_name": "Check", "dimension": "Dimension", "records_checked": "Checked",
        "records_failed": "Flagged", "pass_rate_pct": "Pass %", "excluded_from_analytics": "Excluded",
        "data_owner": "Owner"})
    t_dq["Excluded"] = t_dq["Excluded"].map({True: "yes", False: "no"})
    mig = R["migration"]
    dq_lead = (f"{len(sc)} rules run on every load. The legacy onshore logbook migration received "
               f"{mig['rows_received']:,} rows, loaded {mig['rows_loaded']:,} and rejected {mig['rows_rejected']} with a "
               f"reason; every well reconciles (received = loaded + rejected).")
    rates = R["rates_by_type_location"][["element_type", "location", "elements", "failures", "exposure_years",
                                          "rate_per_100_element_years", "ci_low", "ci_high"]]

    num = lambda d: (lambda v: f"{v:,.{d}f}")  # noqa: E731
    repl = {
        "__PLOTLY__": PLOTLY_CDN,
        "__ASOF__": cfg.as_of.strftime("%d %b %Y"),
        "__TILES__": _tiles(R),
        "__T_STATUS__": _table(t_status),
        "__T_TREND__": _table(t_trend),
        "__FIELD_OPTS__": "".join(f"<option>{f}</option>" for f in sorted(risk["field_code"].unique())),
        "__T_RISK__": _risk_table(risk),
        "__T_PRESS__": _table(t_press.rename(columns={"well_name": "Well", "annulus_name": "Annulus", "reading_date": "Date",
                                                      "pressure_psi": "psi", "mawop_psi": "MAWOP", "pct": "Share"}),
                              {"psi": num(0), "MAWOP": num(0), "Share": lambda v: f"{v:.0%}"}),
        "__WELL_OPTS__": "".join(f"<option>{w}</option>" for w in focus if w in explorer),
        "__T_SCP__": _table(t_scp, {"Ps (psi)": num(0), "MAWOP (psi)": num(0), "Ps / MAWOP": lambda v: f"{v:.0f}%",
                                    "tau (days)": num(1)}),
        "__CHI__": f"Scheduled tests in the window; difference between classes chi-square p = {chi['p_value']:.1e}",
        "__T_COMP__": _table(comp["by_class"][["facility_class", "tests", "on_time", "on_time_pct"]],
                             {"on_time_pct": num(1)}),
        "__T_AFT__": _table(t_aft, {"time_ratio": num(2), "ci_low": num(2), "ci_high": num(2), "p_value": num(4),
                                    "simulated": num(2)}),
        "__T_RATES__": _table(rates, {"exposure_years": num(0), "rate_per_100_element_years": num(2), "ci_low": num(2),
                                      "ci_high": num(2)}),
        "__DQ_LEAD__": html.escape(dq_lead),
        "__T_DQ__": _table(t_dq, {"Checked": num(0), "Flagged": num(0), "Pass %": num(3)}),
        "__SPECS__": _j(specs),
        "__EXPLORER__": _j(explorer),
    }
    page = PAGE
    for k, v in repl.items():
        page = page.replace(k, v)
    if inline_js:
        import plotly.offline

        page = page.replace(f'<script src="{PLOTLY_CDN}"></script>',
                            "<script>" + plotly.offline.get_plotlyjs() + "</script>")
    out.write_text(page, encoding="utf-8")
    return out
