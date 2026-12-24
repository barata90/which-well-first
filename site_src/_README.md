# Which well first?

[![Checks](https://github.com/barata90/which-well-first/actions/workflows/ci.yml/badge.svg)](https://github.com/barata90/which-well-first/actions/workflows/ci.yml)
[![SQL Server 2022](https://github.com/barata90/which-well-first/actions/workflows/sqlserver.yml/badge.svg)](https://github.com/barata90/which-well-first/actions/workflows/sqlserver.yml)

**Open it: [which-well-first.vercel.app](https://which-well-first.vercel.app).** It works on a phone and there is nothing to install.

[![A real well seen from above: four pipes inside each other, and the pressure in the gap between two of them](site/assets/share.png)](https://which-well-first.vercel.app)

An oil well is pipe inside pipe. When pressure turns up in a gap between two pipes, somebody has to decide which well
gets the crew first. This is a working answer, built on public records of **{{wells_total|int}} real wells**.

I am Barata Amrin, a statistician at Statistics Indonesia. This is my work sample for a petroleum data analyst role in
well integrity: the analysis, the relational database behind it, and a plan to run it.

## Three questions, answered on real records

| Question | Answer | See it |
|---|---|---|
| **How much can each gap hold?** | {{limits.annuli_with_limit|int}} limits in {{limits.wells_with_limit|int}} US offshore wells, worked out from pipe records alone. One alarm at {{limits.flat_alarm|int}} psi for every well would ring too late in {{limits.b_below_flat|int}} of {{limits.b_count|int}}. | [Limits](https://which-well-first.vercel.app/limits.html) |
| **Is it heat or a leak?** | A well that is switched off cools down. If the pressure leaves with the heat, it was heat. Eight years of North Sea data hold {{shutin.tests|int}} such moments: {{x.heat|int}} say heat, {{x.unclear|int}} are not clear and {{x.rebuilt|int}} needs a phone call. Nobody had to send a crew. | [Pressure](https://which-well-first.vercel.app/pressure.html) |
| **Who is still waiting?** | On {{as_of|day}} Alberta’s register held {{register.open_serious|int}} serious cases with no fix on file, {{register.open_serious_past_deadline|int}} of them past the 90-day rule. They are ranked, and the points are added up in the open. | [Cases](https://which-well-first.vercel.app/cases.html) |

## What the records taught

* **Rock or pipe.** Rock can hold back about as much pressure as it weighs, {{register.rock_or_pipe.rock}} kPa for every metre of depth.
  Of the closed cases above that line, {{register.rock_or_pipe.above_rock.share|pct}} turned out to be a hole in the casing or a leaking wellhead seal. Where a column of water
  could hold the pressure, it was {{register.rock_or_pipe.below_water.share|pct}}. So the source depth says which crew to send, and {{register.open_serious_without_depth|int}} of the {{register.open_serious|int}} open cases
  have none on file. That is the number to ask for first.
* **Patch or cement.** Between 10 and 300 metres deep, another casing failure follows {{x.shallow.patch.within_5y|pct}} of steel patches within five
  years and {{x.shallow.cement.within_5y|pct}} of cement jobs. In the top 10 metres there is no gap.
* **The top 10 metres.** One casing failure in five sits there, and {{x.top10_last.share_10m|pct}} of those found since 2021.
* **A trap.** {{register.same_day.share_before|pct}} of the serious cases reported from 2000 to 2002 were closed on the same day, because people typed them in when the
  work was done. Used as they are, they make the past look fast. Repair times here start in {{register.same_day.first_year}}.

Each of these sentences has [a test of its own](tests/test_claims.py). When new data stop supporting one, the build fails.

## What the role asks for, and where it is

| Asked for | Where to look |
|---|---|
| Analyse well integrity data, onshore and offshore | The three pages above, a [notebook from file to answer](notebooks/00_real_records.ipynb) and [how the records became answers](docs/real_records.md) |
| Be the end-user focal point for the Well Integrity Management System (WIMS) | [The first 90 days](https://which-well-first.vercel.app/first-90-days.html) and a [playbook](docs/wims_focal_point_playbook.md) with a user test script, change control and roles |
| Design and create relational databases (SQL Server, MS Access) | [15 tables](docs/public_database.md) in [SQL Server](sql/public/sqlserver), an [Access file](site/files/well-records-access.zip) and SQLite. [Ask it in the browser](https://which-well-first.vercel.app/database.html) |
| Take part in well integrity investigations | [{{shutin.tests|int}} shut-ins](https://which-well-first.vercel.app/pressure.html) with their curves, and [one well from alarm to decision](notebooks/02_well_integrity_investigation.ipynb) |

## How it fits together

```mermaid
flowchart LR
  A[US offshore<br/>pipe reports] --> R
  B[North Sea<br/>daily readings] --> R
  C[Alberta<br/>two registers] --> R
  R[Read and clean<br/>every row accounted for] --> D[(One database<br/>15 tables)]
  D --> Q{ {{data_quality.questions|Word}} questions<br/>for the data}
  Q --> L[Limit<br/>of every gap]
  Q --> H[Heat<br/>or a leak]
  Q --> W[Ranked list<br/>with reasons]
  L --> S[Site, reports,<br/>files to take away]
  H --> S
  W --> S
  D -.same answers.- E[SQL Server, Access,<br/>your browser]
```

The rule for the limits runs in Python, in T-SQL, in Access SQL and in the browser. The answers are compared row by row.

## How I know it is right

| Check | Result |
|---|---|
| Burst and collapse against [published ratings](tests/data/published_pipe_ratings.csv) of 26 API pipes | within 10 psi on all of them |
| {{engines.sqlserver.limits.compared|int}} gaps, SQL Server 2022 against Python | {{engines.sqlserver.limits.different|int}} different |
| {{engines.msaccess.limits.compared|int}} limits, Access file against Python | {{engines.msaccess.limits.different|int}} different |
| Points of {{engines.sqlserver.priority.compared|int}} cases, SQL Server and browser against Python | {{engines.sqlserver.priority.different|int}} different |
| Rock or pipe, against a second register: casing failure in the same well within two years | {{register.rock_or_pipe.above_rock.other_register|pct}} above the line, {{register.rock_or_pipe.below_water.other_register|pct}} below it |
| Heat or leak, on nine simulated fields with known answers | {{x.sim.total.leaking_flagged}} of {{x.sim.total.leaking}} leaking gaps found, {{x.sim.total.healthy_cleared}} of {{x.sim.total.healthy}} healthy ones cleared |
| {{rows_received|int}} rows received | every one loaded, repeated or left out with a reason |
| Numbers on the site and in this README | filled in by the build from [`kpis.json`](reports/public/kpis.json) |

These run on every push: [tests](tests), [browser parity](tests/js), [a visit to every page in Chrome](scripts/check_site.py)
and a [comparison with a real SQL Server](.github/workflows/sqlserver.yml).

## Run it

Python 3.10 or newer. The tests need no download, because the database travels with the site.

```bash
git clone https://github.com/barata90/which-well-first.git
cd which-well-first
pip install -e ".[dev]"
pytest                             # about a minute
python -m http.server -d site 8000 # the site, on your own computer
```

Rebuild everything from the public files (about 140 MB the first time, then 20 seconds):

```bash
python -m wims real                # files -> database -> reports -> data of the site
python scripts/build_site.py       # pages and this README
node --test "tests/js/*.test.mjs"  # Node 24
```

The registers grow every week. The workflow [Refresh the real records](.github/workflows/refresh.yml) downloads all four files
again, rebuilds everything and tests every finding. Its result is attached to the run, so a person reads it before it is
published.

With SQL Server 2022 and a JDK at hand, `python -m wims real --engines` also loads SQL Server, writes the Access file and
compares both. The password is read from `WIMS_MSSQL_PASSWORD`.

## Use your own files

| Used here | In an operating company | Goes into |
|---|---|---|
| US offshore pipe reports | Casing tallies and well files | `casing_section` |
| North Sea daily readings | Pressure and temperature from the historian | `daily_reading` |
| Alberta registers | The present integrity system, logbooks and spreadsheets | `integrity_case` |

One reader per file lives in [`sources.py`](src/wims/real/sources.py). The [points of the ranking](config/priority.yaml) and
the [questions for the data](config/data_questions.yaml) are plain text that an engineer can read and change.

## What is where

```
site/                 the site as published; site_src/ holds the text, scripts/build_site.py fills in the numbers
src/wims/real/        real records: read, rate the pipe, find the shut-ins, rank the cases
src/wims/             a simulated field of 160 wells, where every answer is known
sql/public/           the database for real records: SQL Server, SQLite, Access
sql/sqlserver/ ...    the full WIMS model of the simulated field, 20 tables
config/               sources, points, questions and rules as plain text
docs/                 methods, data dictionaries, focal point playbook
notebooks/            one analysis of the real records, two of the simulated field
reports/              every number and table behind the site
tests/                Python and browser tests
```

I found no operator that publishes its valve tests, barriers and work orders. The [simulated field](docs/simulated_field.md) has all of
them, so a complete system can be shown and the methods can be graded against the truth.

## What this cannot tell you

* **Whether a given well is safe.** The limits come from pipe records without wear or corrosion. An engineer approves them.
* **Whether a late case broke a rule.** The public register does not show permitted delays, and a repair may be missing.
* **How the heat rule behaves on real leaks.** The North Sea wells in the open data turned out to be tight, so leaks were
  tested on simulated fields only.
* The Access file was written and queried with open-source tools. It has not been opened in desktop Access yet.

## Records and licence

The code is under the [MIT licence](LICENSE). The records stay under the terms of their publishers and are used here for
study and demonstration:

* Bureau of Safety and Environmental Enforcement, United States: public data. Contact names and phone numbers are never read.
* Equinor and the former Volve licence partners: Equinor Open Data Licence. No resale.
* Alberta Energy Regulator, Canada: non-commercial use with the source named. This is not an official version of the AER’s
  registers and the AER does not endorse it.

Company names are left out of everything published here, because the subject is the method.

Built with Claude as pair programmer.
