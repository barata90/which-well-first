"""Build and execute the analysis notebooks from their cell definitions.

    python scripts/build_notebooks.py            # writes notebooks/*.ipynb with outputs
    python scripts/build_notebooks.py 00         # only the one on the real records

Keeping the cells here makes the notebooks reviewable in a diff; the executed
.ipynb files are committed so they render on GitHub without running anything.
"""
from __future__ import annotations

import sys
from pathlib import Path

import nbformat as nbf
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]
NB_DIR = ROOT / "notebooks"
REPO_URL = "https://github.com/barata90/which-well-first"

SETUP = f'''# Environment setup: local clone or Google Colab
import os, sys, warnings, subprocess
from pathlib import Path
warnings.filterwarnings("ignore")

IN_COLAB = "google.colab" in sys.modules
if IN_COLAB:
    if not Path("/content/which-well-first").exists():
        subprocess.run(["git", "clone", "-q", "{REPO_URL}", "/content/which-well-first"], check=True)
    os.chdir("/content/which-well-first")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-e", "."], check=True)
    from google.colab import drive
    drive.mount("/content/drive")
    OUT_DIR = Path("/content/drive/MyDrive/wims_outputs")      # outputs are kept on Google Drive
else:
    root = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
    os.chdir(root)
    sys.path.insert(0, str(root / "src"))
    OUT_DIR = root / "reports" / "notebook_outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from IPython.display import Image, display, Markdown
pd.set_option("display.width", 160)
pd.set_option("display.max_columns", 30)
print("outputs saved to:", OUT_DIR if IN_COLAB else OUT_DIR.relative_to(root))'''

ZIP = '''# Package the outputs (and download them when running in Colab)
import shutil
for f in (Path("reports") / "figures").glob("*.png"):
    shutil.copy(f, OUT_DIR / f.name)
archive = shutil.make_archive(str(OUT_DIR.parent / OUT_DIR.name), "zip", OUT_DIR)
print("archive:", Path(archive).name)
if IN_COLAB:
    from google.colab import files
    files.download(archive)'''


def md(text: str):
    return nbf.v4.new_markdown_cell(text.strip())


def code(text: str):
    return nbf.v4.new_code_cell(text.strip())


# ---------------------------------------------------------------------------
# Notebook 0: the real records
# ---------------------------------------------------------------------------
STYLE = '''# One look for every figure: steel for structure, warm colours only for "close to the limit"
INK, STEEL, RULE = "#0d3b56", "#90a2ad", "#c9d5dc"
HEAT = ["#ffb163", "#f26a1b", "#b5112f"]
plt.rcParams.update({"font.size": 13, "axes.titlesize": 16, "axes.titleweight": "bold", "axes.titlelocation": "left",
                     "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": INK, "axes.labelcolor": INK,
                     "text.color": INK, "axes.titlecolor": INK, "xtick.color": INK, "ytick.color": INK,
                     "legend.frameon": False, "legend.fontsize": 12, "figure.dpi": 110, "savefig.bbox": "tight"})


def keep(fig, name):
    fig.savefig(OUT_DIR / name, dpi=160)
    plt.show()'''

NB0 = [
    md("""
# Which well first? Real records, from file to answer

We open the database that ships with this repository: public well integrity records of the United States, Norway and
Canada. We ask it three questions and check each answer as we go.

1. How much pressure can each gap between two pipes hold?
2. Is a pressure rise only heat, or is it a leak?
3. Which open cases go first, and why?

Nothing is downloaded, so this runs in about a minute. The rules and thresholds are written down in
[docs/real_records.md](../docs/real_records.md).
"""),
    code(SETUP),
    code(STYLE),
    md("""
## The records

Every file has to balance before we use it: rows received = loaded + repeated + left out. The database refuses a file that
does not add up, and we repeat the sum here.
"""),
    code('''
import sqlite3
from wims.real.export import site_db

con = sqlite3.connect(site_db())
q = lambda sql, **kw: pd.read_sql_query(sql, con, **kw)

files = q("SELECT title, rows_received, rows_loaded, rows_repeated, rows_rejected, retrieved_on FROM source_file")
files["balance"] = files.rows_received - files.rows_loaded - files.rows_repeated - files.rows_rejected
wells = q("SELECT register, setting, COUNT(*) AS wells FROM well GROUP BY register, setting ORDER BY wells DESC")
assert (files.balance == 0).all()
display(files, wells)
'''),
    md("""
## 1. How much can each gap hold?

We start with one real well and work it out in the open. Three things can fail when pressure builds up in a gap: the pipe
outside it bursts, the next pipe further out bursts, or the pipe inside it is crushed. The US notice NTL 2009-G01 allows 50%,
80% and 75% of those ratings. The lowest one is the limit. The last casing of the well may take 30% of its burst rating.
"""),
    code('''
from wims.real.limits import annulus_limits, surface_strings

WELL = "1770640826"                        # Vermilion 264, US Gulf
pipe = q("""SELECT s.od_in, s.weight_ppf, s.steel_text AS grade_raw, s.top_ft, s.shoe_ft, s.string_type
            FROM casing_section s JOIN well w USING (well_id) WHERE w.well_ref = ? ORDER BY s.od_in DESC""", params=(WELL,))
strings = surface_strings(pipe)
display(pipe.rename(columns={"od_in": "size (in)", "weight_ppf": "weight (lb/ft)", "grade_raw": "steel", "top_ft": "top (ft)", "shoe_ft": "shoe (ft)"}))
display(pd.DataFrame([{"size (in)": s.od_in, "burst (psi)": round(s.burst_psi), "collapse (psi)": round(s.collapse_psi)} for s in strings]))
for gap in annulus_limits(strings):
    print(f"Gap {gap['annulus']}, between {gap['outer_od']:g} and {gap['inner_od']:g} in: limit {gap['limit_psi']:,.0f} psi, set by the {gap['governed_by']}")
    print("      " + ", ".join(f"{name} allows {psi:,}" for name, psi in gap["parts"].items()))
'''),
    md("""
The database holds the same rule as a view, so a limit is worked out each time it is asked for. We check that the view agrees
with the sum above, then look at every innermost gap at once. The dashed line is a single alarm at 1,000 psi for all wells.
"""),
    code('''
limits = q("SELECT * FROM v_annulus_limit")
view = limits[limits.well_ref == WELL].set_index("name").limit_psi
assert all(abs(view[g["annulus"]] - g["limit_psi"]) < 1e-6 for g in annulus_limits(strings))

ALARM = 1000
b = limits[(limits.name == "B") & limits.limit_psi.notna()].limit_psi
too_late, room = int((b < ALARM).sum()), int((b > 2 * ALARM).sum())
fig, ax = plt.subplots(figsize=(11, 4.8))
edges = np.arange(0, 7251, 250)
n, _, bars = ax.hist(b.clip(upper=7200), bins=edges, color=STEEL, edgecolor="white", linewidth=1.5)
for bar, left in zip(bars, edges):
    if left < ALARM:
        bar.set_facecolor(HEAT[2])
ax.axvline(ALARM, color=INK, ls="--", lw=1.6)
ax.set_ylim(0, n.max() * 1.18)
ax.text(ALARM + 70, n.max() * 1.09, f"alarm at {ALARM:,} psi", fontsize=13)
ax.text(ALARM - 70, n.max() * 1.02, f"{too_late:,} wells pass\\ntheir limit first", color=HEAT[2], fontsize=13, fontweight="bold", ha="right", va="center")
ax.set(title=f"One alarm does not fit {len(b):,} wells", xlabel="Limit of the innermost casing gap (psi; the last bar also holds everything above 7,000)", ylabel="Wells")
ax.xaxis.set_major_formatter(lambda v, _: f"{v:,.0f}")
keep(fig, "real_01_limits.png")
'''),
    md("""
## 2. Is it heat or a leak?

A warm well raises the pressure in its own gaps. Each time the well is switched off it cools, and that is a free test: heat
takes its pressure along, a leak does not. We run the rule on the daily readings of the Volve field and compare the
result with the table in the database.
"""),
    code('''
from wims.real.shutin import shut_in_tests

daily = q("SELECT w.well_ref, d.* FROM daily_reading d JOIN well w USING (well_id)", parse_dates=["reading_date"]).rename(columns={"reading_date": "date"})
tests = pd.concat([shut_in_tests(g).assign(well_ref=ref) for ref, g in daily.groupby("well_ref")], ignore_index=True)
stored = q("SELECT verdict, COUNT(*) AS n FROM shut_in_test GROUP BY verdict").set_index("verdict").n
assert tests.verdict.value_counts().to_dict() == stored.to_dict()
display(tests.pivot_table(index="well_ref", columns="verdict", values="start", aggfunc="count", fill_value=0))

one = tests[(tests.verdict == "HEAT") & tests.days.between(12, 40)].sort_values("annulus_before_psi").iloc[-1]
end = one.start + pd.Timedelta(days=int(one.days) - 1)
g = daily[daily.well_ref == one.well_ref].set_index("date").loc[one.start - pd.Timedelta(days=12): end + pd.Timedelta(days=5)]
fig, (top, low) = plt.subplots(2, 1, figsize=(11, 6.6), sharex=True, gridspec_kw={"hspace": .3, "top": .86})
for ax, col, title, colour in ((top, "annulus_psi", "Pressure in the gap (psi)", HEAT[1]), (low, "temp_c", "Wellhead temperature (°C)", INK)):
    ax.axvspan(one.start, end, color="#e6edf0", lw=0)
    ax.plot(g.index, g[col], color=colour, lw=2.4)
    ax.set_ylim(0, g[col].max() * 1.15)
    ax.set_title(title, fontsize=14)
top.text(one.start + (end - one.start) / 2, g.annulus_psi.max() * .95, "well switched off", fontsize=13, ha="center")
low.xaxis.set_major_locator(plt.matplotlib.dates.AutoDateLocator(maxticks=7))
low.xaxis.set_major_formatter(plt.matplotlib.dates.DateFormatter("%d %b %Y"))
fig.suptitle(f"Well {one.well_ref}: the pressure leaves with the heat", x=.125, ha="left", fontsize=16, fontweight="bold")
keep(fig, "real_02_shut_in.png")
'''),
    md("""
### Our own file

The same rule reads any file with one row per day and the columns `date`, `gap_psi`, `tubing_psi`, `temp_c`, `hours_on`. In
Colab the cell asks for a file. Without one it uses the sample that travels with the site.
"""),
    code('''
import io

source = Path("site/files/sample-daily-readings.csv")
if IN_COLAB:
    from google.colab import files as colab_files
    picked = colab_files.upload()                    # press Cancel to use the sample
    if picked:
        source = io.BytesIO(next(iter(picked.values())))
own = pd.read_csv(source, parse_dates=["date"]).rename(columns={"gap_psi": "annulus_psi"})
found = shut_in_tests(own)
display(found[["start", "days", "annulus_before_psi", "annulus_low_psi", "lost_share", "topped_up", "verdict"]].round(2).tail(8))
'''),
    md("""
## 3. Who is still waiting?

Alberta publishes every vent flow, gas migration and casing failure. Before we time anything, we look at how the register was
kept. A case that is reported and closed on the same day was typed in when the work was done, and its repair time means
nothing.
"""),
    code('''
from wims.real import register

cases = register.load_cases(con)
as_of = pd.Timestamp(q("SELECT as_of_date FROM report_param").iloc[0, 0])
serious = cases[(cases.severity == "SERIOUS") & cases.dates_usable].copy()
by_year = (serious.closed_on == serious.reported_on).groupby(serious.reported_on.dt.year).mean().loc[1995:]
fig, ax = plt.subplots(figsize=(11, 3.8))
ax.bar(by_year.index, 100 * by_year, color=[HEAT[2] if y < register.FIRST_YEAR else STEEL for y in by_year.index], width=.8)
ax.set(title="Serious cases reported and closed on the same day", ylabel="Share (%)")
ax.text(register.FIRST_YEAR - .4, 100 * by_year.max() * .9, f"we start in {register.FIRST_YEAR}", fontsize=13)
keep(fig, "real_03_same_day.png")
print({k: round(v, 3) for k, v in register.same_day(cases).items()})
'''),
    md("""
From 2003 on the dates can be used. Many cases are still open, so an average over the closed ones would flatter the answer.
We use Kaplan-Meier curves, which count the open ones as well.
"""),
    code('''
from lifelines import KaplanMeierFitter

close = register.time_to_close(cases, as_of)
serious["days"] = (serious.closed_on.fillna(as_of) - serious.reported_on).dt.days
quickest, latest = close.reported[close.median_days.idxmin()], close.reported.iloc[-1]
fig, ax = plt.subplots(figsize=(11, 5.2))
for a, z in register.PERIODS:
    g, name = serious[serious.reported_on.dt.year.between(a, z)], f"{a}-{z}"
    s = 100 * KaplanMeierFitter().fit(g.days, g.closed_on.notna()).survival_function_.iloc[:, 0].loc[:1500]
    colour = {latest: HEAT[2], quickest: INK}.get(name, RULE)
    ax.step(s.index, s, where="post", color=colour, lw=2.8 if colour != RULE else 1.8, zorder=3 if colour != RULE else 2)
    if colour != RULE:
        ax.text(640, np.interp(640, s.index, s) + 3, f"reported {a} to {z}", color=colour, fontsize=13, fontweight="bold",
                bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.5})
ax.axvline(90, color=INK, ls="--", lw=1.5)
ax.text(105, 97, "90 days", fontsize=13, va="top")
ax.set(title="How long serious cases stay open (grey: the other periods)", xlabel="Days since the report", ylabel="Still open (%)", xlim=(0, 1500), ylim=(0, 100))
ax.xaxis.set_major_formatter(lambda v, _: f"{v:,.0f}")
keep(fig, "real_04_time_to_close.png")
display(close.round(2))
'''),
    md("""
### Rock or pipe?

Rock can hold back about as much pressure as it weighs, 22.6 kPa for every metre of depth. A column of water makes 9.8. We
divide the shut-in pressure of each closed vent flow by its source depth and look at how the case ended. A second register,
the one for casing failures, tells us whether the same well had a hole within two years.
"""),
    code('''
rock = register.rock_or_pipe(cases)
classes = pd.DataFrame(rock["classes"])
names = [f"{r['from']:g} to {r['to']:g}" if pd.notna(r["to"]) else f"above {r['from']:g}" for _, r in classes.iterrows()]
colours = [HEAT[2] if a >= rock["rock"] else HEAT[1] if a >= rock["water"] else STEEL for a in classes["from"]]
fig, ax = plt.subplots(figsize=(11, 4.8))
ax.bar(names, 100 * classes.share, color=colours, width=.78)
ax.errorbar(names, 100 * classes.share, yerr=100 * np.array([classes.share - classes.lo, classes.hi - classes.share]), fmt="none", ecolor=INK, lw=1.5)
for i, r in classes.iterrows():
    ax.text(i, 100 * r.hi + 1.5, f"{r.share:.0%}", ha="center", fontsize=13, fontweight="bold")
ax.set(title="Leaks that sat in the pipe, by pressure per metre of depth", xlabel="kPa per metre (water: 9.8, weight of the rock: 22.6)", ylabel="Share of closed cases (%)", ylim=(0, 82))
keep(fig, "real_05_rock_or_pipe.png")
display(classes.round(3))
no_depth = q("SELECT COUNT(*) AS n FROM integrity_case WHERE resolution_code = 'NONE' AND closed_on IS NULL AND severity = 'SERIOUS' AND COALESCE(depth_m, 0) = 0").n[0]
print(f"open serious cases without a source depth: {no_depth}")
'''),
    md("""
Now the list. The points are rows in the table `priority_rule`, so an engineer can change them without touching code. We show
where the points of the first ten cases come from.
"""),
    code('''
ranked = q("SELECT * FROM v_priority ORDER BY points DESC, days_open DESC")
first = ranked.head(10).iloc[::-1]
parts = {"age_points": ("waiting time", INK), "pressure_points": ("pressure", HEAT[2]), "flow_points": ("flow", HEAT[1]),
         "history_points": ("casing failures", STEEL), "fluid_points": ("what comes out", RULE)}
fig, ax = plt.subplots(figsize=(11, 5.8))
left, rows = np.zeros(len(first)), np.arange(len(first))
for col, (name, colour) in parts.items():
    ax.barh(rows, first[col], left=left, color=colour, edgecolor="white", linewidth=1.5, height=.68, label=name)
    left += first[col].to_numpy()
for y, total in enumerate(left):
    ax.text(total + .8, y, f"{total:.0f}", va="center", fontsize=13, fontweight="bold")
ax.set_yticks(rows, "licence " + first.well_ref)
ax.set(title="Ten cases to look at first", xlabel="Points", xlim=(0, 108))
ax.legend(ncol=5, loc="upper center", bbox_to_anchor=(.45, -.13), columnspacing=1.2, handlelength=1.1)
keep(fig, "real_06_first_ten.png")
'''),
    md("""
## What is wrong with the data, and who fixes it?

Twelve questions run on every load. A fault without an owner stays, so each question names one.
"""),
    code('''
faults = q("SELECT owner, question, found, wells, treatment FROM v_fault_by_owner ORDER BY owner, found DESC")
pd.set_option("display.max_colwidth", 90)
display(faults)
'''),
    md("""
## Reading of this run

The text below is put together from the numbers above. It changes when the data or a rule changes, and it says nothing that
the tables do not show.
"""),
    code('''
repairs, p = register.repair_durability(cases, as_of)
pair = register.patch_or_cement(cases, as_of)["by_depth"][1]
depth = register.failure_depth(cases)
v = tests.verdict.value_counts()
known = limits[limits.limit_psi.notna()]
weak = known[known.name == "B"].governed_by.value_counts(normalize=True)
worst, best = repairs.iloc[-1], repairs.iloc[0]
fault_owner = faults.groupby("owner").found.sum()
lines = [
    f"LIMITS. {len(known):,} gaps in {known.well_id.nunique():,} wells have a limit. For the innermost casing gap it runs from {b.quantile(.05):,.0f} to "
    f"{b.quantile(.95):,.0f} psi (5th to 95th percentile), with a median of {b.median():,.0f} psi. In {weak.iloc[0]:.0%} of these gaps it is set by the {weak.index[0]}.",
    f"ALARM. At a flat {ALARM:,} psi, {too_late:,} of {len(b):,} wells ({too_late / len(b):.0%}) pass their own limit before the alarm, and {room:,} could hold more than twice as much.",
    f"HEAT OR LEAK. {len(tests)} shut-ins cooled a well enough to serve as a test: " + ", ".join(f"{n} {k.lower()}" for k, n in v.items()) + ". "
    + ("No gap kept its pressure while the well was cold." if v.get("STAYED", 0) == 0 else f"{v['STAYED']} kept their pressure while the well was cold and need a test."),
    f"WAITING. {len(ranked):,} serious cases have no fix on file on {as_of:%d %B %Y}. {int((ranked.days_open > 90).sum()):,} are older than 90 days and half are older than {ranked.days_open.median() / 365.25:.1f} years.",
    f"ROCK OR PIPE. Above {rock['rock']:g} kPa per metre {rock['above_rock']['share']:.0%} of {rock['above_rock']['cases']:,} closed cases sat in the pipe, against {rock['below_water']['share']:.0%} of "
    f"{rock['below_water']['cases']:,} that a column of water could hold. {no_depth:,} open serious cases have no source depth on file, so this cannot be asked of them yet.",
    f"TIME TO CLOSE. The median is {close.median_days.min():,.0f} days for cases reported {quickest} and {close.median_days.iloc[-1]:,.0f} days for {latest}. "
    f"After 90 days {close.open_after_90d.iloc[-1]:.0%} of the latest group were still open.",
    f"REPAIRS. Within five years another casing failure followed {worst.within_5y:.1%} of repairs by {worst.repair.lower()} and {best.within_5y:.1%} by {best.repair.lower()} "
    f"(log-rank p = {p:.1g} over all six kinds). Between {pair['from_m']} and {pair['to_m']} m it was {pair['patch']['within_5y']:.1%} after a patch and {pair['cement']['within_5y']:.1%} after cement. "
    "The wells behind each repair differ, so this is a question for the engineer.",
    f"DEPTH. {depth['within_10m']:,} of {depth['with_depth']:,} casing failures with a depth on file ({depth['share_10m']:.0%}) sit in the top 10 metres.",
    f"DATA. The questions found {faults.found.sum():,} faults. The largest group, {fault_owner.max():,}, is for the {fault_owner.idxmax().lower()}.",
]
text = "\\n\\n".join(lines)
print(text)
_ = (OUT_DIR / "real_records_reading.txt").write_text(text, encoding="utf-8")
'''),
    code(ZIP),
]


# ---------------------------------------------------------------------------
# Notebook 1: fleet analytics
# ---------------------------------------------------------------------------
NB1 = [
    md("""
# Well integrity analytics: fleet view

Working notes for the WIMS analytics pipeline. We take the source extracts that a Well Integrity Management
System (WIMS) receives (SCADA annulus pressures, a legacy onshore logbook, barrier tests, bleed logs, anomalies and
work orders), load them into a relational model, check their quality, and turn them into the views a well
integrity team acts on: integrity category per well, sustained casing pressure (SCP) screening, barrier test
compliance, barrier element reliability and a risk-ranked action list.

The data are synthetic (three fictional fields, two offshore and one onshore, 160 wells, 2024-2025). Because we
generated them, we also know the true answers, so the last section checks each method against that truth.

All thresholds come from `config/wims_rules.yaml`. Nothing below hard-codes a limit.
"""),
    md("""
**Setup.** The first cell works in a local clone and in Google Colab. In Colab it clones the repository, installs
the package, mounts Google Drive and keeps every output in `MyDrive/wims_outputs`; the last cell zips that folder
and downloads it.
"""),
    code(SETUP),
    md("""
## 1. Build the WIMS database

We run the pipeline steps in the order a real load runs: generate the source extracts, create the schema
(constraints, indexes, audit triggers), load reference and master data, calculate MAWOP for every annulus, load
the transactions with one load batch per source file, migrate the legacy onshore logbook with a reconciliation,
run the data-quality rules, create the reporting views and compute the integrity category at every month end.
If the database already exists we reuse it.
"""),
    code('''
from wims.config import load_config, DB_PATH, RAW_DIR, TRUTH_DIR
from wims.generate import generate
from wims.database import build_database, connect
from wims.pipeline import analyze
from wims.figures import make_figures, _style

cfg = load_config()
if not DB_PATH.exists():
    generate(cfg, RAW_DIR, TRUTH_DIR)
    build_database(DB_PATH, RAW_DIR, cfg)
R = analyze(cfg)                       # every analysis once; tables also written to reports/tables
_style()
FIGS = {p.stem: p for p in make_figures(R, cfg)}
con = connect(DB_PATH)
counts = pd.read_sql_query("""
    SELECT 'well' AS table_name, COUNT(*) AS n FROM well UNION ALL
    SELECT 'annulus', COUNT(*) FROM annulus UNION ALL
    SELECT 'barrier_element', COUNT(*) FROM barrier_element UNION ALL
    SELECT 'well_daily_condition', COUNT(*) FROM well_daily_condition UNION ALL
    SELECT 'annulus_pressure_reading', COUNT(*) FROM annulus_pressure_reading UNION ALL
    SELECT 'annulus_bleed_event', COUNT(*) FROM annulus_bleed_event UNION ALL
    SELECT 'integrity_test', COUNT(*) FROM integrity_test UNION ALL
    SELECT 'anomaly', COUNT(*) FROM anomaly UNION ALL
    SELECT 'work_order', COUNT(*) FROM work_order""", con)
batches = pd.read_sql_query("SELECT source_system, source_file, rows_received, rows_loaded, rows_rejected FROM data_load_batch", con)
display(counts)
display(batches)
'''),
    code('''
# Interpretation of the load (computed from the results above)
mig = R["migration"]
rec = R["migration_reconciliation"]
print(f"The database holds {int(counts.loc[counts.table_name == 'annulus_pressure_reading', 'n'].iloc[0]):,} annulus "
      f"pressure readings for {R['kpis']['annuli']} annuli in {R['kpis']['wells']} wells.")
print(f"Legacy logbook: {mig['rows_received']:,} rows received, {mig['rows_loaded']:,} loaded and "
      f"{mig['rows_rejected']} rejected; reasons: {mig['reject_reasons']}.")
print("Every well reconciles (received = loaded + rejected)." if rec["balanced"].all()
      else f"{(~rec['balanced']).sum()} wells do not reconcile and need a look before sign-off.")
print("Suspected unit errors and duplicates were loaded as received; the data-quality rules flag them "
      "so the correction stays visible and owned.")
'''),
    md("""
## 2. Data quality

Seventeen rules cover completeness, validity, uniqueness, consistency, timeliness and integrity. Each rule is a
SQL query with a named data owner. Rules marked *excluded* keep the offending rows in the tables but leave them out
of the analytics views, so one bad transmitter value cannot turn a well red.

Two of the consistency rules use engineering context rather than plain thresholds. DQ04 (kPa typed as psi) only
fires when no bleed was logged on the same day at that pressure, so a real peak that was bled is not called a typo.
DQ09 (unlogged bleed) ignores pressure drops explained by cooling (wellhead temperature fell) or by a drop in
tubing head pressure, which an A-annulus with tubing communication follows.
"""),
    code('''
sc = R["dq_scorecard"]
display(sc[["rule_id", "short_name", "dimension", "records_checked", "records_failed", "pass_rate_pct",
            "excluded_from_analytics", "data_owner"]])
display(R["dq_dimensions"])
display(Image(FIGS["fig10_data_quality"]))
'''),
    code('''
# Interpretation of the data-quality results
k = R["kpis"]
worst = sc.sort_values("records_failed", ascending=False).iloc[0]
dims = R["dq_dimensions"].set_index("dimension")["pass_rate_pct"]
print(f"{k['dq_overall_pass_pct']:.2f}% of checked records pass; {k['dq_records_flagged']:,} records sit in the "
      f"exception register.")
print(f"The largest group is {worst.rule_id} ({worst.short_name.lower()}, {worst.records_failed:,} records), "
      f"owned by {worst.data_owner}.")
print(f"Lowest dimension: {dims.idxmin().lower()} at {dims.min():.2f}%.")
zero = sc.loc[sc["records_failed"] == 0, "rule_id"].tolist()
if zero:
    print(f"Rules with no exception this run ({', '.join(zero)}) stay in the catalogue as regression guards.")
'''),
    md("""
## 3. Where the fleet stands

The rule book evaluates the rules top-down and the first match wins:
red (pressure above MAWOP, or a breach in both barrier envelopes), orange (a breach in one envelope, or pressure
above 80% of MAWOP), yellow (an overdue test, pressure above the 100 psi monitoring threshold, or an open watch item),
otherwise green. The same rules exist in Python and in SQL (SQLite and SQL Server); a test checks that they agree
for every month end.
"""),
    code('''
display(R["status_by_field"].assign(total=lambda d: d.sum(axis=1)))
display(R["status_by_rule"])
display(Image(FIGS["fig01_status_by_field"]))
display(Image(FIGS["fig02_status_trend"]))
display(R["transitions"])
'''),
    code('''
# Interpretation of the fleet status
cc = k["category_counts"]
byf = R["status_by_field"]
share_oe = (byf["ORANGE"] + byf["RED"]) / byf.sum(axis=1)
h = R["history_counts"]
h = h[h.index >= cfg.history_start]
print(f"At {cfg.as_of:%d %b %Y}: {cc['GREEN']} wells are green, {cc['YELLOW']} yellow, {cc['ORANGE']} orange and {cc['RED']} red.")
print(f"{share_oe.idxmax()} has the highest share of orange or red wells ({share_oe.max():.0%}); "
      f"{share_oe.idxmin()} the lowest ({share_oe.min():.0%}).")
nongreen = R["status_by_rule"][R["status_by_rule"]["rule_code"] != "GREEN"].iloc[0]
print(f"Most common reason for a non-green status: {nongreen.rule_code} ({nongreen.wells} wells).")
t = R["transitions"]
print(f"Month to month, {t.loc['GREEN', 'GREEN']:.0f}% of green wells stay green and "
      f"{t.loc['ORANGE', 'ORANGE']:.0f}% of orange wells stay orange; orange is sticky because SCP anomalies stay open "
      f"until a remediation is completed.")
print(f"Since {cfg.history_start:%b %Y} the number of orange wells moved from {h['ORANGE'].iloc[0]} to {h['ORANGE'].iloc[-1]}.")
'''),
    md("""
## 4. Annulus pressure and sustained casing pressure

Annulus pressure has two common sources. Thermal pressure follows wellhead temperature and stays down after a bleed.
Sustained casing pressure (SCP) comes back after a bleed because a source (tubing leak, cement channel, shallow gas)
keeps feeding the annulus. The field test for this is the 24-hour bleed-down / build-up test.

We add a screen that reads the same signature from the routine readings. Between two readings the change in pressure
is modelled as

`dP = c + phi * P_prev + k * dT + delta * dTHP`

Exponential build-up towards a source pressure Ps with time constant tau gives `phi = -(1 - exp(-step / tau))` and
`c = -phi * Ps`, so Ps and tau come straight from the coefficients. A logged bleed turns the next pair into a
post-bleed rebuild that starts from the logged end-of-bleed pressure, which is the most informative pair of all.

One trap: the previous pressure carries gauge noise, and plain least squares then drifts towards `phi = -1` for any
flat, noisy series (errors in variables). Every stable annulus would look like a fast SCP. We therefore instrument
the previous pressure with the state one step earlier (or with the logged end-of-bleed pressure). A flat series then
gives a weak instrument and no significant phi; only real build-up dynamics produce a signature. `tests/test_analytics.py`
keeps both behaviours under test.
"""),
    code('''
display(Image(FIGS["fig03_scp_vs_thermal"]))
scr = R["scp_screen"].merge(R["wells"][["well_id", "well_name"]], on="well_id")
flag = scr[scr["trend_flag"]].sort_values("projected_pct_of_mawop", ascending=False)
display(flag[["well_name", "annulus_name", "series", "signature", "first_flag_month_end", "current_flag",
              "ps_hat", "tau_hat", "mawop_psi", "projected_pct_of_mawop"]].round(2).head(20))
print("24-h diagnostic test results in the window:", R["diag_results"])
'''),
    code('''
# Interpretation of the SCP screen
cur = flag[flag["current_flag"]]
above = flag[flag["projected_pct_of_mawop"] > 1]
d = R["diag"]
inconc = d[d["diag_inconclusive_only"].fillna(False)]
print(f"The build-up model finds an SCP signature on {len(flag)} annuli; {len(cur)} still show it in the latest window.")
if len(above):
    print(f"{len(above)} {'annulus has' if len(above) == 1 else 'annuli have'} an estimated source pressure above MAWOP "
          f"({', '.join(above['well_name'] + ' ' + above['annulus_name'])}): the limit would be exceeded if the annulus "
          "were not bled, so these rank high in the priority list.")
else:
    print("No annulus has an estimated source pressure above its MAWOP.")
both = flag.merge(d, on="annulus_id", how="left")
only_model = both[~both["diag_scp"].astype("boolean").fillna(False).astype(bool)]
print(f"{len(only_model)} flagged annuli have no confirming 24-h test yet; {len(inconc)} annuli had only inconclusive "
      "24-h results. Slow leaks rebuild too little in 24 hours to pass the test threshold, which is where the screen adds value.")
'''),
    md("""
## 5. Barrier tests: compliance and a leading indicator

A barrier element is only known to work at its last passing test, so test compliance is an integrity measure, not
an administrative one. We measure the share of scheduled tests done by their due date per facility class and test
whether the classes differ. We also check whether a passing test with a leak rate above half of the acceptance
criterion predicts a failure at the next test.
"""),
    code('''
comp = R["compliance"]
display(comp["by_class"].round(1))
display(comp["by_type"].round(1))
print("chi-square:", {k2: round(v, 4) if isinstance(v, float) else v for k2, v in comp["chi2"].items()})
display(Image(FIGS["fig05_test_compliance"]))
li = R["leading_indicator"]
display(li["table"])
'''),
    code('''
# Interpretation of compliance and the leading indicator
bc = comp["by_class"].set_index("facility_class")["on_time_pct"]
p = comp["chi2"]["p_value"]
print(f"{comp['overall_on_time_pct']:.1f}% of scheduled tests were on time. {bc.idxmax()} reaches {bc.max():.1f}%, "
      f"{bc.idxmin()} {bc.min():.1f}%.")
print("The difference between classes is statistically significant (p < 0.05)." if p < 0.05
      else "The classes do not differ significantly (p >= 0.05).")
print(f"After a passing test with a leak above {cfg.barrier_tests['leading_indicator_ratio']:.0%} of acceptance, the next "
      f"test failed {li['p_fail_given_watch']:.0%} of the time, against {li['p_fail_given_normal']:.1%} otherwise "
      f"(relative risk {li['relative_risk']:.1f}, 95% CI {li['rr_ci'][0]:.1f} to {li['rr_ci'][1]:.1f}).")
print(f"{li['share_of_failures_preceded_by_watch']:.0%} of the failures were preceded by such a watch item, so the "
      "indicator helps but does not replace the test interval.")
'''),
    md("""
## 6. Barrier element reliability

Three details decide whether the reliability numbers can be trusted:

* **Left truncation.** Most elements were installed years before 2024. An element enters the analysis at its age on
  1 Jan 2024; ignoring this would credit survival time that nobody observed.
* **Interval censoring.** A failure happens somewhere between the last passing test and the failing one. The Weibull
  accelerated failure time (AFT) model uses exactly that interval.
* **Censor at the last passing test, not at the report date.** An element is only known to work at its last test.
  Censoring at the report date counts hidden failures as survival and makes sites with longer test intervals look
  more reliable. We hit this bias while building the project: onshore valves (365-day interval) looked better than
  offshore ones until the censoring was fixed.

`exp(coef)` of the AFT model is a time ratio: below 1 means a shorter life.
"""),
    code('''
display(R["rates_by_type"].round(2))
display(R["aft"].round(3))
print("crude offshore / onshore rate ratio:", {k2: round(v, 3) if isinstance(v, float) else v
                                               for k2, v in R["rate_ratio_offshore"].items()})
display(Image(FIGS["fig06_failure_rates"]))
display(Image(FIGS["fig08_survival_by_element_type"]))
display(Image(FIGS["fig07_reliability_time_ratios"]))
'''),
    code('''
# Interpretation of the reliability model
aft = R["aft"]
def say(name, label):
    r = aft.loc[name]
    sig = r["ci_high"] < 1 or r["ci_low"] > 1
    eff = (f"about {abs(1 - r['time_ratio']):.0%} {'shorter' if r['time_ratio'] < 1 else 'longer'} life"
           if sig else "no clear effect")
    return f"{label}: time ratio {r['time_ratio']:.2f} (95% CI {r['ci_low']:.2f} to {r['ci_high']:.2f}), {eff}."
for name, label in [("vendor_B", "Vendor B vs Vendor A"), ("vendor_C", "Vendor C vs Vendor A"),
                    ("h2s", "H2S service"), ("offshore", "Offshore vs onshore")]:
    print(say(name, label))
rr = R["rate_ratio_offshore"]
print(f"The crude offshore/onshore failure-rate ratio is {rr['rate_ratio']:.2f}; the adjusted model separates the "
      "location from the vendor mix and sour service, which differ between the fields.")
pf = R["pfail"].sort_values("p_fail_12m", ascending=False)
print(f"Highest 12-month failure probability among SCSSV/LMV in service: {pf['p_fail_12m'].iloc[0]:.0%} "
      f"({pf['element_type'].iloc[0]}, {pf['manufacturer'].iloc[0]}, {pf['age_years'].iloc[0]:.1f} years old).")
'''),
    md("""
## 7. Anomalies and work orders

Time to repair is measured from detection to closure. Repairs still open at the report date are censored with
Kaplan-Meier rather than dropped, because dropping them would make long repairs disappear from the median.
"""),
    code('''
display(R["mttr"].round(1))
display(R["wo_costs"])
display(R["backlog"].tail(6))
display(Image(FIGS["fig11_time_to_repair"]))
'''),
    code('''
# Interpretation of repair times and costs
m = R["mttr"].set_index(["location_type", "element_type"])["median_days"]
if ("OFFSHORE", "SCSSV") in m.index and ("ONSHORE", "SCSSV") in m.index:
    print(f"A failed SCSSV takes a median {m[('OFFSHORE', 'SCSSV')]:.0f} days to restore offshore and "
          f"{m[('ONSHORE', 'SCSSV')]:.0f} days onshore; the primary envelope stays degraded for that time.")
c = R["wo_costs"].groupby("wo_type")["cost_musd"].sum().sort_values(ascending=False)
print(f"{c.index[0]} drives the spend (USD {c.iloc[0]:.1f} million of {c.sum():.1f} million), "
      "which is why SCP remediation needs a risk-based queue rather than first-come order.")
'''),
    md("""
## 8. Risk-based priority list

Likelihood (1-5) comes from what the data says about barriers and pressures: pressure against MAWOP, breached
envelopes, the projected SCP source pressure, overdue tests and the modelled 12-month failure probability of the
critical valves. Consequence (1-5) adds one point each for offshore, manned facility, gas service and H2S. Each well
gets the main driver and a next action.
"""),
    code('''
display(Image(FIGS["fig09_risk_matrix"]))
cols = ["well_name", "field_code", "category", "likelihood", "consequence", "risk_score", "priority", "driver",
        "recommended_action"]
display(R["risk"][cols].head(15))
'''),
    code('''
# Interpretation of the priority list
rk = R["risk"]
vh = rk[rk["priority"] == "VERY HIGH"]
print(f"{len(vh)} wells are very high priority and {int((rk['priority'] == 'HIGH').sum())} high.")
if len(vh):
    print(f"Very high wells by field: {vh['field_code'].value_counts().to_dict()}; main drivers: "
          f"{vh['driver'].str.split(':').str[0].value_counts().to_dict()}.")
top = rk.iloc[0]
print(f"First on the list: {top.well_name} ({top.field_code}, score {top.risk_score}): {top.driver}. Next action: "
      f"{top.recommended_action}.")
'''),
    md("""
## 9. Validation against the simulation truth

Real data never come with the answers. Synthetic data do, so we can measure each method before trusting it on
field data. The thresholds were set while building on seed 42; `scripts/validate_methods.py` repeats the full
pipeline on other seeds (results in `reports/validation/summary.md`).
"""),
    code('''
display(R["dq_validation"])
display(R["scp_methods"].round(3))
display(R["scp_lead_time"])
display(Image(FIGS["fig04_scp_source_pressure_recovery"]))
truth = pd.Series(R["aft_truth"])
display(pd.DataFrame({"estimate": R["aft"].loc[truth.index, "time_ratio"], "ci_low": R["aft"].loc[truth.index, "ci_low"],
                      "ci_high": R["aft"].loc[truth.index, "ci_high"], "simulated": truth}).round(3))
'''),
    code('''
# Interpretation of the validation
dqv = R["dq_validation"]
print(f"Data quality: {int(dqv['caught_by_any_rule'].sum())} of {int(dqv['injected'].sum())} injected defects caught "
      f"({dqv['caught_by_any_rule'].sum() / dqv['injected'].sum():.1%}).")
sm = R["scp_methods"].set_index("method")
for meth in sm.index:
    print(f"{meth}: precision {sm.loc[meth, 'precision']:.0%}, recall {sm.loc[meth, 'recall']:.0%}.")
lt = R["scp_lead_time"].dropna(subset=["days_to_trend_flag"])
if len(lt):
    print(f"For SCP that started inside the window, the screen flagged it a median {lt['days_to_trend_flag'].median():.0f} "
          "days after onset (month-end granularity); the 24-h test is faster when it is triggered, the screen covers "
          "the annuli where it is not.")
cov = ((R["aft"].loc[truth.index, "ci_low"] <= truth) & (truth <= R["aft"].loc[truth.index, "ci_high"])).mean()
print(f"The 95% intervals of the reliability model cover {cov:.0%} of the simulated effects in this run.")
'''),
    md("""
## 10. Outputs

Tables are in `reports/tables`, figures in `reports/figures`, the dashboard in `docs/dashboard/index.html` and the
monthly report in `reports/`. The cell below copies the figures to the output folder and zips it.
"""),
    code(ZIP),
]

# ---------------------------------------------------------------------------
# Notebook 2: one-well investigation
# ---------------------------------------------------------------------------
NB2 = [
    md("""
# Well integrity investigation: one well, end to end

Working notes for a well integrity investigation. We take the well at the top of the risk-ranked list and walk
through the evidence the WIMS holds: construction and MAWOP, annulus pressures with the bleed log, tubing head
pressure and temperature, the build-up model for each annulus, the barrier test history and the open anomalies
and work orders. The last cell writes the findings with the evidence behind each statement.

Change `WELL` in the second code cell to investigate another well.
"""),
    code(SETUP),
    code('''
from wims.config import load_config, DB_PATH, RAW_DIR, TRUTH_DIR
from wims.generate import generate
from wims.database import build_database, connect, set_as_of
from wims.pipeline import analyze
from wims import analytics as A
from wims.figures import _style, SERIES, INK2

cfg = load_config()
if not DB_PATH.exists():
    generate(cfg, RAW_DIR, TRUTH_DIR)
    build_database(DB_PATH, RAW_DIR, cfg)
R = analyze(cfg, write=False)
con = connect(DB_PATH)
_style()

WELL = R["risk"].iloc[0]["well_name"]          # top of the priority list; replace with any well name
w = R["risk"].set_index("well_name").loc[WELL]
print(WELL, "|", w.field_code, w.facility_code, w.well_type, w.fluid_type, "| H2S:", bool(w.h2s_flag))
print("category:", w.category, "|", w.rationale)
print("risk:", f"L{w.likelihood} x C{w.consequence} = {w.risk_score} ({w.priority})")
'''),
    md("""
## 1. Construction and limits

MAWOP per annulus is the lowest of three limits (50% of the burst rating of the outer string, 80% of the burst
rating of the next outer string, 75% of the collapse rating of the inner string). The governing limit tells us which
string would be the weak point.
"""),
    code('''
wid = int(w.well_id)
casing = pd.read_sql_query("SELECT string_order, string_type, od_in, weight_ppf, grade, setting_depth_ft, miyp_psi, "
                           "collapse_psi FROM casing_string WHERE well_id = ? ORDER BY string_order", con, params=(wid,))
annuli = pd.read_sql_query("SELECT annulus_id, annulus_name, mawop_psi, mawop_basis FROM annulus WHERE well_id = ?",
                           con, params=(wid,))
display(casing)
display(annuli)
'''),
    md("""
## 2. Pressures, bleeds and well conditions

We plot every annulus as a share of its MAWOP so the annuli share one axis, with the logged bleeds, and below it
the tubing head pressure and wellhead temperature. Thermal pressure moves with temperature; pressure that follows
the tubing head pressure points to tubing-to-annulus communication; pressure that rebuilds after each bleed points
to SCP.
"""),
    code('''
rd = R["readings"][R["readings"]["well_id"] == wid]
bl = R["bleeds"][R["bleeds"]["annulus_id"].isin(annuli["annulus_id"])]
cond = pd.read_sql_query("SELECT condition_date, is_flowing, wellhead_temp_f, thp_psi FROM well_daily_condition "
                         "WHERE well_id = ? ORDER BY condition_date", con, params=(wid,), parse_dates=["condition_date"])
fig, ax = plt.subplots(3, 1, figsize=(11, 10), sharex=True, gridspec_kw={"hspace": 0.4})
for i, a in enumerate(annuli.itertuples()):
    s = rd[rd["annulus_id"] == a.annulus_id]
    ax[0].plot(s["reading_date"], s["pressure_psi"] / a.mawop_psi, color=SERIES[i], lw=1.6, label=f"{a.annulus_name}-annulus")
    b = bl[bl["annulus_id"] == a.annulus_id]
    ax[0].scatter(b["bleed_date"], b["start_psi"] / a.mawop_psi, color=SERIES[i], s=40, edgecolor="white", zorder=4)
for v, lab in ((1.0, "MAWOP"), (0.8, "80% of MAWOP")):
    ax[0].axhline(v, color=INK2, lw=1.5, ls=(0, (6, 4)))
    ax[0].text(0.005, v, f" {lab}", transform=ax[0].get_yaxis_transform(), color=INK2, va="bottom", fontsize=12)
ax[0].yaxis.set_major_formatter(plt.matplotlib.ticker.PercentFormatter(1.0))
ax[0].set_ylim(0, max(1.15, (rd["pressure_psi"] / rd["mawop_psi"]).max() * 1.1))
ax[0].set_title(f"{WELL}: annulus pressure as a share of MAWOP (dots = logged bleeds)")
ax[0].legend(loc="upper center", bbox_to_anchor=(0.5, -0.08), ncol=3)
ax[1].plot(cond["condition_date"], cond["thp_psi"], color=SERIES[0], lw=1.4)
ax[1].set_title("Tubing head pressure, psi")
ax[2].plot(cond["condition_date"], cond["wellhead_temp_f"], color=SERIES[2], lw=1.4)
ax[2].set_title("Wellhead temperature, deg F")
fig.savefig(OUT_DIR / f"investigation_{WELL}_pressures.png", bbox_inches="tight", dpi=160)
plt.show()
display(bl.merge(annuli, on="annulus_id")[["bleed_date", "annulus_name", "start_psi", "end_psi", "bleed_hours",
                                           "returns_type", "is_diagnostic", "buildup_24h_psi", "diagnosis"]])
'''),
    md("""
## 3. What the readings say: build-up model and tubing communication

For each annulus we fit the build-up model on the full window and on the latest 90-day window, and we correlate
day-to-day pressure changes with tubing head pressure changes at lags of -3 to +3 days. A clear correlation at lag
0 on the A-annulus, with a coefficient near 1 in the model, is the signature of a tubing leak.
"""),
    code('''
rows, xc = [], []
for a in annuli.itertuples():
    s = rd[rd["annulus_id"] == a.annulus_id]
    manual = (s["source"] == "MANUAL").mean() > 0.5
    step = 7 if manual else 1
    pairs = A.buildup_pairs(s, bl[bl["annulus_id"] == a.annulus_id])
    full = A.fit_buildup(pairs, step, 24 if manual else 90) or {}
    last = A.fit_buildup(pairs[pairs["date"] > cfg.as_of - pd.Timedelta(days=182 if manual else 90)], step,
                         12 if manual else 45) or {}
    rows.append({"annulus": a.annulus_name, "MAWOP": a.mawop_psi, "signature_full": A._flag(full, a.annulus_name) if full else None,
                 "Ps_full": full.get("ps_hat"), "tau_full": full.get("tau_hat"), "delta_thp": full.get("delta_thp"),
                 "t_delta": full.get("t_delta"), "signature_latest": A._flag(last, a.annulus_name) if last else None,
                 "Ps_latest": last.get("ps_hat")})
    d = s.set_index("reading_date")["pressure_psi"].diff()
    t = cond.set_index("condition_date")["thp_psi"].reindex(s["reading_date"]).diff()
    for lag in range(-3, 4):
        xc.append({"annulus": a.annulus_name, "lag_days": lag, "corr": d.corr(t.shift(lag))})
model = pd.DataFrame(rows)
display(model.round(3))
xcorr = pd.DataFrame(xc).pivot(index="lag_days", columns="annulus", values="corr").round(3)
display(xcorr)
'''),
    md("""
## 4. Barrier test history

Leak rates are shown as a share of the acceptance criterion. A passing test above 50% of acceptance is a watch item;
section 5 of the fleet notebook shows that it predicts a failure at the next test.
"""),
    code('''
tests = R["tests"][R["tests"]["well_name"] == WELL].copy()
tests["accept"] = np.where(tests["leak_unit"] == "SCF_MIN", 15.0, 400.0)
tests["share_of_acceptance"] = tests["leak_rate"] / tests["accept"]
fig, ax = plt.subplots(figsize=(11, 4.5))
for i, (et, g) in enumerate(tests.groupby("element_type")):
    ax.plot(g["test_date"], g["share_of_acceptance"], marker="o", ms=6, lw=1.4, color=SERIES[i % len(SERIES)], label=et)
ax.axhline(1.0, color=INK2, lw=1.5, ls=(0, (6, 4)))
ax.text(0.005, 1.0, " acceptance limit", transform=ax.get_yaxis_transform(), color=INK2, va="bottom", fontsize=12)
ax.axhline(0.5, color=INK2, lw=1.5, ls=(0, (6, 4)))
ax.text(0.005, 0.5, " watch level", transform=ax.get_yaxis_transform(), color=INK2, va="bottom", fontsize=12)
ax.set_yscale("log")
ax.set_ylabel("Leak rate / acceptance")
ax.set_title(f"{WELL}: barrier test leak rates")
ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.15), ncol=6)
fig.savefig(OUT_DIR / f"investigation_{WELL}_tests.png", bbox_inches="tight", dpi=160)
plt.show()
display(tests[["test_date", "element_type", "envelope", "manufacturer", "is_scheduled", "leak_rate", "leak_unit",
               "result", "due_date"]].sort_values("test_date").tail(15))
'''),
    md("""
## 5. Open items and the barrier envelopes
"""),
    code('''
set_as_of(con, cfg.as_of, cfg)
openan = pd.read_sql_query("SELECT * FROM vw_open_anomaly WHERE well_id = ?", con, params=(wid,))
wos = pd.read_sql_query("""SELECT wo.* FROM work_order wo JOIN anomaly an ON an.anomaly_id = wo.anomaly_id
                           WHERE an.well_id = ? ORDER BY wo.raised_date""", con, params=(wid,))
comp_now = pd.read_sql_query("SELECT element_type, envelope, manufacturer, next_due_date, awaiting_repair, is_overdue "
                             "FROM vw_test_compliance WHERE well_id = ?", con, params=(wid,))
pf = R["pfail"][R["pfail"]["well_id"] == wid]
display(openan[["anomaly_type", "envelope", "severity", "label", "detected_date", "age_days"]])
display(wos)
display(comp_now)
display(pf.round(3))
'''),
    md("""
## 6. Findings
"""),
    code('''
# Findings written from the evidence above
f = []
lt = R["latest"][R["latest"]["well_id"] == wid].assign(pct=lambda d: d["pressure_psi"] / d["mawop_psi"])
worst = lt.sort_values("pct", ascending=False).iloc[0]
f.append(f"Highest latest valid reading: {worst.annulus_name}-annulus at {worst.pressure_psi:,.0f} psi, "
         f"{worst.pct:.0%} of its MAWOP ({worst.mawop_psi:,.0f} psi, governed by {annuli.set_index('annulus_name').loc[worst.annulus_name, 'mawop_basis']}).")
for r in model.itertuples():
    if r.signature_full or r.signature_latest:
        ps = r.Ps_latest if pd.notna(r.Ps_latest) else r.Ps_full
        f.append(f"{r.annulus}-annulus shows an SCP signature in the readings ({r.signature_full or r.signature_latest}); "
                 f"estimated source pressure {ps:,.0f} psi = {ps / r.MAWOP:.0%} of MAWOP"
                 + (f", time constant {r.tau_full:.1f} days." if pd.notna(r.tau_full) else "."))
a_row = model[model["annulus"] == "A"]
if len(a_row) and pd.notna(a_row["delta_thp"].iloc[0]):
    dthp, tdl = a_row["delta_thp"].iloc[0], a_row["t_delta"].iloc[0]
    c0 = xcorr.loc[0, "A"] if "A" in xcorr.columns else float("nan")
    if dthp > 0.3 and tdl > 4:
        f.append(f"A-annulus pressure follows tubing head pressure (coefficient {dthp:.2f}, t = {tdl:.1f}; lag-0 "
                 f"correlation {c0:.2f}). This is consistent with tubing-to-annulus communication; a tubing leak "
                 "detection log or a plug test would confirm the depth.")
    else:
        f.append(f"No evidence that the A-annulus follows tubing head pressure (coefficient {dthp:.2f}, t = {tdl:.1f}).")
diag = bl[bl["is_diagnostic"] == 1]
if len(diag):
    f.append(f"24-h diagnostic tests on this well: {diag['diagnosis'].value_counts().to_dict()}.")
if len(openan):
    f.append(f"Open anomalies: {', '.join(openan['label'] + ' (' + openan['severity'].str.lower() + ')')}.")
fail = tests[tests["result"] == "FAIL"]
if len(fail):
    f.append(f"Failed barrier tests in the window: {', '.join(fail['element_type'] + ' ' + fail['test_date'].dt.strftime('%Y-%m-%d'))}.")
dqw = pd.read_sql_query("""SELECT e.rule_id, COUNT(*) AS n FROM dq_exception e
                            JOIN annulus_pressure_reading r ON e.table_name = 'annulus_pressure_reading' AND r.reading_id = e.record_id
                            JOIN annulus a ON a.annulus_id = r.annulus_id
                            WHERE a.well_id = ? GROUP BY e.rule_id""", con, params=(wid,))
if len(dqw):
    from wims.quality import SHORT_NAMES
    f.append("Data-quality items on this well's readings: "
             + ", ".join(f"{r.rule_id} {SHORT_NAMES[r.rule_id].lower()} x{r.n}" for r in dqw.itertuples())
             + ". Unlogged bleeds (DQ09) show as pressure drops without a dot in the plot above; the bleed log "
               "needs completing before the build-up estimates are final.")
if len(pf):
    top = pf.sort_values("p_fail_12m").iloc[-1]
    f.append(f"Modelled probability that the {top.element_type} fails in the next 12 months: {top.p_fail_12m:.0%} "
             f"({top.manufacturer}, {top.age_years:.1f} years old).")
text = "\\n".join(f"{i}. {line}" for i, line in enumerate(f, start=1))
text += f"\\nRecommended next action: {w.recommended_action}."
print(text)
_ = (OUT_DIR / f"investigation_{WELL}_findings.txt").write_text(text)
'''),
    code(ZIP),
]


def build(cells, name: str, execute: bool = True) -> Path:
    nb = nbf.v4.new_notebook()
    nb["cells"] = cells
    nb["metadata"] = {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                      "language_info": {"name": "python"}}
    path = NB_DIR / name
    if execute:
        NotebookClient(nb, timeout=900, kernel_name="python3", resources={"metadata": {"path": str(NB_DIR)}}).execute()
    nbf.write(nb, path)
    return path


if __name__ == "__main__":
    NB_DIR.mkdir(exist_ok=True)
    run = "--no-exec" not in sys.argv
    wanted = [a for a in sys.argv[1:] if not a.startswith("-")]
    for cells, name in ((NB0, "00_real_records"), (NB1, "01_well_integrity_analytics"), (NB2, "02_well_integrity_investigation")):
        if not wanted or name[:2] in wanted:
            print(build(cells, f"{name}.ipynb", run).relative_to(ROOT))
