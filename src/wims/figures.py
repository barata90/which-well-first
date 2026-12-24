"""Static figures (PNG) for the README, the notebooks and the written report.

Style rules (kept in one place): one y-axis per chart, thin marks, hairline
solid grid, dashed reference lines in the secondary ink with their name and
value, text in text inks (never in the series colour), at least 12 pt type so
the figures stay readable when pasted into a report.
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

if "ipykernel" not in sys.modules:  # headless pipeline; notebooks keep their inline backend
    matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

from .config import FIG_DIR, Config  # noqa: E402

# palette (validated categorical slots + fixed status colours)
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
STATUS = {"GREEN": "#0aac23", "YELLOW": "#fbb315", "ORANGE": "#f18a59", "RED": "#dc3c3d"}
STATUS_LABEL = {"GREEN": "Green: healthy", "YELLOW": "Yellow: watch", "ORANGE": "Orange: one envelope degraded",
                "RED": "Red: limit exceeded or both envelopes"}
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
BLUE_RAMP = ["#ffffff", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]


def _style() -> None:
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 13, "axes.titlesize": 15, "axes.titleweight": "bold",
        "axes.titlelocation": "left", "axes.labelsize": 13, "xtick.labelsize": 12, "ytick.labelsize": 12,
        "legend.fontsize": 12, "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "xtick.color": INK2,
        "ytick.color": INK2, "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
        "grid.linestyle": "-", "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 110,
        "savefig.dpi": 160, "savefig.bbox": "tight", "legend.frameon": False, "lines.linewidth": 2,
        "lines.solid_capstyle": "round",
    })


def _ref(ax, y: float, label: str, side: str = "right", va: str = "bottom") -> None:
    """Dashed reference line across the plot, ending in its name and value."""
    ax.axhline(y, color=INK2, lw=1.5, ls=(0, (6, 4)), zorder=1.5)
    x = 0.995 if side == "right" else 0.005
    ax.text(x, y, f" {label} ", color=INK2, fontsize=12, va=va, ha=side, transform=ax.get_yaxis_transform(),
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.0, "alpha": 0.85})


def _subtitle(ax, text: str) -> None:
    ax.text(0, 1.015, text, transform=ax.transAxes, color=INK2, fontsize=12, va="bottom")


def _save(fig, name: str, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / name
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


# ---------------------------------------------------------------------------
def fig_status_by_field(R: dict, cfg: Config, out: Path) -> Path:
    t = R["status_by_field"].copy()
    t.loc["All wells"] = t.sum()
    t = t.iloc[::-1]
    share = t.div(t.sum(axis=1), axis=0)
    fig, ax = plt.subplots(figsize=(11, 4.6))
    y = np.arange(len(t))
    left = np.zeros(len(t))
    for cat in ["GREEN", "YELLOW", "ORANGE", "RED"]:
        w = share[cat].to_numpy()
        ax.barh(y, np.where(w > 0, w - 0.004, 0), left=left + 0.002, height=0.55, color=STATUS[cat],
                label=STATUS_LABEL[cat], zorder=3)
        for yi, (wi, li, n) in enumerate(zip(w, left, t[cat].to_numpy(), strict=False)):
            if wi >= 0.06:
                ax.text(li + wi / 2, yi, f"{n}", ha="center", va="center", fontsize=12,
                        color="#0b0b0b" if cat == "YELLOW" else "white", fontweight="bold", zorder=4)
        left += w
    ax.set_yticks(y, [f"{i}  ({int(n)} wells)" for i, n in zip(t.index, t.sum(axis=1), strict=False)])
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.grid(axis="y", visible=False)
    ax.set_title("Well integrity category by field", pad=28)
    _subtitle(ax, f"As of {cfg.as_of:%d %b %Y}; numbers inside the bars are well counts")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2)
    return _save(fig, "fig01_status_by_field.png", out)


def fig_status_trend(R: dict, cfg: Config, out: Path) -> Path:
    h = R["history_counts"]
    h = h[h.index >= cfg.history_start]
    fig, ax = plt.subplots(figsize=(11, 4.8))
    for cat in ["GREEN", "YELLOW", "ORANGE", "RED"]:
        ax.plot(h.index, h[cat], color=STATUS[cat], marker="o", ms=4, label=STATUS_LABEL[cat])
        ax.text(h.index[-1] + pd.Timedelta(days=8), h[cat].iloc[-1], f"{cat.title()} {h[cat].iloc[-1]}",
                va="center", fontsize=12, color=INK)
    ax.set_ylabel("Wells")
    ax.set_ylim(0, h.to_numpy().max() * 1.1)
    ax.set_xlim(h.index[0] - pd.Timedelta(days=10), h.index[-1] + pd.Timedelta(days=75))
    ax.set_title("Integrity category at each month end", pad=28)
    _subtitle(ax, "Recomputed for every month end from the same rules; starts after the first full test cycle")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2)
    return _save(fig, "fig02_status_trend.png", out)


def fig_scp_example(R: dict, cfg: Config, out: Path) -> Path:
    rd, scr, bl = R["readings"], R["scp_screen"], R["bleeds"]
    cand = scr[(scr["trend_flag"]) & (scr["series"] == "SCADA") & (scr["annulus_name"] != "A")].sort_values(
        ["months_flagged", "n_post_bleed"], ascending=False)
    scp = cand.iloc[0] if len(cand) else scr[scr["trend_flag"]].iloc[0]
    therm_pool = scr[(~scr["trend_flag"]) & (scr["series"] == "SCADA") & (scr["annulus_name"] == "A")]
    therm_pool = therm_pool.assign(rng=therm_pool["max_valid_psi"]).sort_values("rng", ascending=False)
    thm = therm_pool.iloc[min(3, len(therm_pool) - 1)]
    names = R["wells"].set_index("well_id")["well_name"]

    fig, axes = plt.subplots(3, 1, figsize=(11, 10.5), sharex=True, gridspec_kw={"hspace": 0.45})
    s = rd[rd["annulus_id"] == scp["annulus_id"]]
    ax = axes[0]
    ax.plot(s["reading_date"], s["pressure_psi"], color=SERIES[0], lw=1.6)
    b = bl[bl["annulus_id"] == scp["annulus_id"]]
    ax.scatter(b["bleed_date"], b["start_psi"], s=46, color=SERIES[1], edgecolor="white", linewidth=1.5, zorder=4)
    ax.set_ylim(0, max(scp["mawop_psi"], s["pressure_psi"].max()) * 1.15)
    _ref(ax, scp["mawop_psi"], f"MAWOP {scp['mawop_psi']:,.0f} psi", side="left")
    if pd.notna(scp.get("ps_hat")):
        _ref(ax, scp["ps_hat"], f"Estimated source pressure {scp['ps_hat']:,.0f} psi", side="left")
    ax.set_ylabel("psi")
    ax.set_title(f"{names[scp['well_id']]} {scp['annulus_name']}-annulus: sustained casing pressure", pad=26)
    _subtitle(ax, f"Builds up towards a source after the onset and after each bleed (dots = logged bleeds); "
                  f"time constant {scp['tau_hat']:.0f} days")

    t = rd[rd["annulus_id"] == thm["annulus_id"]]
    ax = axes[1]
    ax.plot(t["reading_date"], t["pressure_psi"], color=SERIES[0], lw=1.6)
    bt = bl[bl["annulus_id"] == thm["annulus_id"]]
    if len(bt):
        ax.scatter(bt["bleed_date"], bt["start_psi"], s=46, color=SERIES[1], edgecolor="white", linewidth=1.5, zorder=4)
    ax.set_ylim(0, max(150, t["pressure_psi"].max() * 1.25))
    _ref(ax, 100, "Monitoring threshold 100 psi", side="left")
    ax.set_ylabel("psi")
    ax.set_title(f"{names[thm['well_id']]} A-annulus: thermal pressure only", pad=26)
    _subtitle(ax, "Moves with wellhead temperature (panel below) and stays down after a bleed")

    ax = axes[2]
    ax.plot(t["reading_date"], t["wellhead_temp_f"], color=SERIES[2], lw=1.6)
    ax.set_ylabel("deg F")
    ax.set_title(f"{names[thm['well_id']]} wellhead temperature", pad=10)
    for a in axes:
        a.margins(x=0.01)
    return _save(fig, "fig03_scp_vs_thermal.png", out)


def fig_scp_recovery(R: dict, cfg: Config, out: Path) -> Path | None:
    est = R.get("scp_parameter_recovery")
    if est is None or est.empty:
        return None
    e = est[est["source_pressure_psi"].notna() & est["ps_hat"].notna()]
    fig, ax = plt.subplots(figsize=(7.5, 6.6))
    lim = max(e["source_pressure_psi"].max(), e["ps_hat"].max()) * 1.1
    ax.plot([0, lim], [0, lim], color=INK2, lw=1.5, ls=(0, (6, 4)), label="Estimate = truth")
    for i, name in enumerate(["B", "C"]):
        d = e[e["annulus_name"] == name]
        ax.scatter(d["source_pressure_psi"], d["ps_hat"], s=70, color=SERIES[i], edgecolor="white", linewidth=2,
                   label=f"{name}-annulus ({len(d)})", zorder=3)
    mape = (100 * (e["ps_hat"] - e["source_pressure_psi"]).abs() / e["source_pressure_psi"]).median()
    ax.set_xlim(0, lim)
    ax.set_ylim(0, lim)
    ax.set_xlabel("True source pressure (simulation), psi")
    ax.set_ylabel("Estimated from readings, psi")
    ax.set_title("SCP source pressure recovered from data", pad=26)
    _subtitle(ax, f"B/C annuli flagged by the build-up model; median absolute error {mape:.1f}%")
    ax.legend(loc="upper left")
    return _save(fig, "fig04_scp_source_pressure_recovery.png", out)


def fig_compliance(R: dict, cfg: Config, out: Path) -> Path:
    c = R["compliance"]["by_class"].sort_values("on_time_pct")
    overall = R["compliance"]["overall_on_time_pct"]
    fig, ax = plt.subplots(figsize=(10, 3.8))
    y = np.arange(len(c))
    ax.barh(y, c["on_time_pct"], height=0.5, color=SERIES[0], zorder=3)
    for yi, v in zip(y, c["on_time_pct"], strict=False):
        ax.text(1.5, yi, f"{v:.1f}%", va="center", ha="left", fontsize=12, color="white", fontweight="bold", zorder=5)
    ax.set_yticks(y, [f"{k}  ({n:,} tests)" for k, n in zip(c["facility_class"], c["tests"], strict=False)])
    ax.set_xlim(0, 105)
    ax.axvline(overall, color=INK2, lw=1.5, ls=(0, (6, 4)), zorder=4)
    ax.text(overall, len(c) - 0.45, f"All tests {overall:.1f}%", color=INK2, fontsize=12, ha="center")
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Scheduled barrier tests done by the due date, %")
    p = R["compliance"]["chi2"]["p_value"]
    ax.set_title("Barrier test compliance by facility class", pad=26)
    _subtitle(ax, f"Difference between classes: chi-square p = {p:.1e}")
    return _save(fig, "fig05_test_compliance.png", out)


def fig_failure_rates(R: dict, cfg: Config, out: Path) -> Path:
    r = R["rates_by_type_location"]
    order = R["rates_by_type"].sort_values("rate_per_100_element_years")["element_type"].tolist()
    fig, ax = plt.subplots(figsize=(10, 5.2))
    for i, loc in enumerate(["OFFSHORE", "ONSHORE"]):
        d = r[r["location"] == loc].set_index("element_type").reindex(order)
        y = np.arange(len(order)) + (0.17 if i == 0 else -0.17)
        ok = d["rate_per_100_element_years"].notna()
        ax.errorbar(d["rate_per_100_element_years"][ok], y[ok.to_numpy()],
                    xerr=[(d["rate_per_100_element_years"] - d["ci_low"])[ok], (d["ci_high"] - d["rate_per_100_element_years"])[ok]],
                    fmt="o", ms=8, color=SERIES[i], ecolor=SERIES[i], elinewidth=2, capsize=0,
                    markeredgecolor="white", markeredgewidth=2, label=loc.title(), zorder=3)
    ax.set_yticks(np.arange(len(order)), order)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Failures per 100 element-years (95% exact CI)")
    ax.set_title("Barrier element failure rate", pad=26)
    _subtitle(ax, "Failures found by tests; exposure counted up to the last test")
    ax.legend(loc="lower right")
    return _save(fig, "fig06_failure_rates.png", out)


def fig_aft(R: dict, cfg: Config, out: Path) -> Path:
    aft = R["aft"].loc[["vendor_B", "vendor_C", "h2s", "offshore"]]
    labels = {"vendor_B": "Vendor B vs Vendor A", "vendor_C": "Vendor C vs Vendor A", "h2s": "H2S service",
              "offshore": "Offshore vs onshore"}
    truth = R.get("aft_truth")
    fig, ax = plt.subplots(figsize=(10, 4.6))
    y = np.arange(len(aft))[::-1]
    ax.errorbar(aft["time_ratio"], y, xerr=[aft["time_ratio"] - aft["ci_low"], aft["ci_high"] - aft["time_ratio"]],
                fmt="o", ms=9, color=SERIES[0], elinewidth=2, markeredgecolor="white", markeredgewidth=2,
                label="Estimate with 95% CI", zorder=3)
    if truth:
        ax.scatter([truth[k] for k in aft.index], y, marker="D", s=70, facecolor="white", edgecolor=INK,
                   linewidth=1.6, label="Value used in the simulation", zorder=4)
    ax.axvline(1, color=INK2, lw=1.5, ls=(0, (6, 4)))
    ax.text(1.01, y.max() + 0.45, "No effect (1.0)", color=INK2, fontsize=12)
    for yi, (k, row) in zip(y, aft.iterrows(), strict=False):
        ax.text(max(row["ci_high"], truth[k] if truth else 0) * 1.07, yi, f"{row['time_ratio']:.2f}",
                va="center", fontsize=12, color=INK)
    ax.set_yticks(y, [labels[k] for k in aft.index])
    ax.set_xscale("log")
    ax.set_xticks([0.3, 0.5, 0.7, 1, 1.5, 2, 3], ["0.3", "0.5", "0.7", "1", "1.5", "2", "3"])
    ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax.set_xlim(0.28, 3.4)
    ax.set_ylim(-0.6, len(aft) - 0.1)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Time ratio (below 1 = shorter life)")
    ax.set_title("What shortens barrier element life", pad=26)
    _subtitle(ax, "Weibull AFT, interval censored between tests, left truncated; adjusted for element type")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2)
    return _save(fig, "fig07_reliability_time_ratios.png", out)


def fig_km(R: dict, cfg: Config, out: Path) -> Path:
    fig, ax = plt.subplots(figsize=(10, 5.6))
    km = R["km"]
    order = sorted(km, key=lambda k: -float(km[k].survival_function_.iloc[:, 0].iloc[-1]))
    ends = []
    for i, k in enumerate(order):
        sf = km[k].survival_function_
        sf = sf[sf.index <= 30]
        ax.step(sf.index, sf.iloc[:, 0], where="post", color=SERIES[i], lw=2, label=k)
        ends.append((sf.index[-1], float(sf.iloc[-1, 0]), k))
    ax.set_xlabel("Element age, years")
    ax.set_ylabel("Share still working")
    ax.set_ylim(0, 1.02)
    ax.set_xlim(0, 32)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_title("Survival by barrier element type (Kaplan-Meier)", pad=26)
    _subtitle(ax, "Age at the failing test; elements enter at their age on 1 Jan 2024 (left truncation)")
    ax.legend(loc="lower left", ncol=5)
    return _save(fig, "fig08_survival_by_element_type.png", out)


def fig_risk_matrix(R: dict, cfg: Config, out: Path) -> Path:
    risk = R["risk"]
    bands = cfg.risk["priority_bands"]
    m = pd.crosstab(risk["likelihood"], risk["consequence"]).reindex(index=range(1, 6), columns=range(1, 6), fill_value=0)
    band_color = lambda sc: (STATUS["RED"] if sc >= bands["VERY_HIGH"] else STATUS["ORANGE"] if sc >= bands["HIGH"]  # noqa: E731
                             else STATUS["YELLOW"] if sc >= bands["MEDIUM"] else STATUS["GREEN"])
    fig, ax = plt.subplots(figsize=(8.6, 7.6))
    for L in range(1, 6):
        for C in range(1, 6):
            sc = L * C
            ax.add_patch(plt.Rectangle((C - 0.5 + 0.03, L - 0.5 + 0.03), 0.94, 0.94, facecolor=band_color(sc),
                                       alpha=0.28, edgecolor="none"))
            n = m.loc[L, C]
            ax.text(C, L + 0.08, f"{n}" if n else "-", ha="center", va="center", fontsize=16,
                    fontweight="bold" if n else "normal", color=INK if n else INK2)
            ax.text(C, L - 0.27, f"score {sc}", ha="center", va="center", fontsize=10, color=INK2)
    ax.set_xlim(0.5, 5.5)
    ax.set_ylim(0.5, 5.5)
    ax.set_aspect("equal")
    ax.set_xticks(range(1, 6))
    ax.set_yticks(range(1, 6))
    ax.grid(False)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.tick_params(length=0)
    ax.set_xlabel("Consequence (1 = onshore oil, 5 = manned offshore sour gas)")
    ax.set_ylabel("Likelihood")
    handles = [plt.Rectangle((0, 0), 1, 1, facecolor=STATUS[k], alpha=0.28) for k in ["RED", "ORANGE", "YELLOW", "GREEN"]]
    ax.legend(handles, [f"Very high ({bands['VERY_HIGH']}+)", f"High ({bands['HIGH']}-{bands['VERY_HIGH'] - 1})",
                        f"Medium ({bands['MEDIUM']}-{bands['HIGH'] - 1})", f"Low (<{bands['MEDIUM']})"],
              loc="upper center", bbox_to_anchor=(0.5, -0.11), ncol=4, fontsize=11, handlelength=1.2)
    vh = int((risk["priority"] == "VERY HIGH").sum())
    hi = int((risk["priority"] == "HIGH").sum())
    ax.set_title("Risk matrix: number of wells per cell", pad=26)
    _subtitle(ax, f"{vh} very high and {hi} high priority wells; cell tint = priority band")
    return _save(fig, "fig09_risk_matrix.png", out)


def fig_dq(R: dict, cfg: Config, out: Path) -> Path:
    sc = R["dq_scorecard"]
    sc = sc[sc["records_failed"] > 0].sort_values("records_failed")
    fig, ax = plt.subplots(figsize=(10, 6.2))
    y = np.arange(len(sc))
    ax.barh(y, sc["records_failed"], height=0.55, color=SERIES[0], zorder=3)
    ax.set_xscale("log")
    for yi, v in zip(y, sc["records_failed"], strict=False):
        ax.text(v * 1.12, yi, f"{v:,}", va="center", fontsize=12, color=INK)
    ax.set_yticks(y, [f"{r}  {d}" for r, d in zip(sc["rule_id"], sc["short_name"], strict=False)])
    ax.set_xlim(0.8, sc["records_failed"].max() * 4)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Records flagged (log scale)")
    total = R["kpis"]["dq_overall_pass_pct"]
    ax.set_title("Data-quality exceptions by rule", pad=26)
    _subtitle(ax, f"{len(R['dq_scorecard'])} rules; {total:.2f}% of checked records pass; rules with zero exceptions not shown")
    return _save(fig, "fig10_data_quality.png", out)


def fig_mttr(R: dict, cfg: Config, out: Path) -> Path:
    m = R["mttr"].dropna(subset=["median_days"])
    order = m.groupby("element_type")["median_days"].max().sort_values().index.tolist()
    fig, ax = plt.subplots(figsize=(10, 5))
    for i, loc in enumerate(["OFFSHORE", "ONSHORE"]):
        d = m[m["location_type"] == loc].set_index("element_type").reindex(order)
        y = np.arange(len(order)) + (0.17 if i == 0 else -0.17)
        ok = d["median_days"].notna().to_numpy()
        ax.errorbar(d["median_days"][ok], y[ok], xerr=[(d["median_days"] - d["ci_low"])[ok].clip(lower=0),
                                                         (d["ci_high"] - d["median_days"])[ok].clip(lower=0)],
                    fmt="o", ms=8, color=SERIES[i], elinewidth=2, markeredgecolor="white", markeredgewidth=2,
                    label=loc.title(), zorder=3)
    ax.set_yticks(np.arange(len(order)), order)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Median days from detection to repair (Kaplan-Meier, 95% CI)")
    ax.set_title("Time to restore a failed barrier element", pad=26)
    _subtitle(ax, "Repairs still open at the reporting date are censored, not dropped")
    ax.legend(loc="lower right")
    return _save(fig, "fig11_time_to_repair.png", out)


def make_figures(R: dict, cfg: Config, out: Path = FIG_DIR) -> list[Path]:
    _style()
    makers = [fig_status_by_field, fig_status_trend, fig_scp_example, fig_scp_recovery, fig_compliance,
              fig_failure_rates, fig_aft, fig_km, fig_risk_matrix, fig_dq, fig_mttr]
    paths = [f(R, cfg, out) for f in makers]
    return [p for p in paths if p is not None]


__all__ = ["make_figures", "SERIES", "STATUS", "STATUS_LABEL", "Line2D"]
