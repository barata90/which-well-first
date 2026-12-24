# How the records became answers

For the reader who wants to check the work. Every rule below is a few lines of code, and the file is named beside it.

## The four files

| File | What one row is | What was done with it |
|---|---|---|
| US offshore pipe reports (BSEE, Well Activity Reports) | One pipe section in one weekly report | Weekly reports repeat every string in every issue. The newest description of each string is kept, the rest count as repeats |
| North Sea daily readings (Volve field) | One well on one day | Kept: producing wells whose annulus gauge shows more than zero on at least 100 days |
| Alberta vent flows and gas migration (AER) | One case on one well | Kept, except rows without a type or a class. Codes are translated to one meaning each |
| Alberta casing failures (AER) | One failure on one well | Kept, except rows that the register marks as confidential |

Each file must balance: rows received = loaded + repeated + left out. The table `source_file` refuses a file that does
not. Every pipe section and case keeps the line number of the file it came from. Contact names, phone numbers and company
names are not read. Code: [`sources.py`](../src/wims/real/sources.py), [`build.py`](../src/wims/real/build.py).

## 1. How much can each gap hold?

**The pipe.** Burst is the API minimum internal yield pressure (Barlow with 87.5% of the wall). Collapse uses the four API
5C3 formulas. The wall comes from the API size table, or from the weight when the size is not listed. The results are
within 10 psi of [published ratings](../tests/data/published_pipe_ratings.csv) of 26 pipes.
Code: [`pipe.py`](../src/wims/real/pipe.py).

**The steel.** People type it by hand. The reader goes from the most specific rule to the most general one: remove names of
threads and couplings that carry numbers, look for an API letter with its number, then for a known strength in a trade
name. Every spelling stays in the table `steel_alias` with the rule that decided it, so a person can overrule any of them.
Code: [`grades.py`](../src/wims/real/grades.py).

**The limit.** The rule is the one in the US notice [NTL 2009-G01](https://www.bsee.gov/sites/bsee.gov/files/notices-to-lessees-ntl/notices-to-lessees/09-g01.pdf),
which took it from API RP 90. The lowest of these counts:

| Part | Share |
|---|---|
| Burst of the pipe outside the gap | 50% |
| Burst of the next pipe further out | 80% |
| Collapse of the pipe inside the gap | 75% |
| For the last casing of the well, burst of that casing | 30% |

Code: [`limits.py`](../src/wims/real/limits.py), and the same rule in
[T-SQL](../sql/public/sqlserver/02_views_procs.sql), [Access SQL](../sql/public/msaccess/queries.sql) and
[JavaScript](../site/assets/js/engine/limits.js).

## 2. Is it heat or a leak?

Heat expands the fluid in a gap and raises its pressure. A well that is shut in cools, so every shut-in is a leak test that
nobody had to order. The rule looks at each one:

| Step | Rule |
|---|---|
| Normal pressure | Median of the producing days (20 hours or more) among the 10 days before; at least 3 of them |
| Worth testing? | Normal pressure of 50 psi or more, and the wellhead cools by 15 °C or more |
| **Rebuilt** | The pressure comes back by 25% of normal (30 psi or more) while the well is off |
| Topped up | The same rise, but 60% of it on one day. A person did that, so it is noted and does not count as a leak |
| **Heat** | At least 50% of the pressure is lost |
| **Stayed** | Less than 25% is lost |
| **Not clear** | Everything between |

*Stayed* and *Rebuilt* mean: book a bleed-down and build-up test. The rule was graded on nine simulated fields where the
truth is known ([`validate_shutin.py`](../scripts/validate_shutin.py)). Code: [`shutin.py`](../src/wims/real/shutin.py).

## 3. Who is still waiting?

An open serious case has no resolution and no closing date in the register. Alberta’s
[Directive 087](https://www.aer.ca/documents/directives/directive-087.pdf) asks for the repair of a serious vent flow within
90 days of detection, unless the regulator agrees to wait. The points are a proposal to argue about, and they live in
[`priority.yaml`](../config/priority.yaml):

| Reason | Most points | How they are given |
|---|---|---|
| Waiting time | 30 | Grows evenly over the ten years after day 90 |
| Pressure | 25 | All from 3,000 kPa, 60% from 1,000, 30% from 300, 10% for any pressure |
| Flow | 20 | All from 300 m³/day (the regulator’s own line for serious), 50% from 30, 20% from 1 |
| History | 15 | All for an open casing failure on the same well, 60% for a past one |
| What comes out | 10 | All for oil or condensate, 60% for water, none for gas alone |

In SQL Server a change of points needs a reason and is written to a log
([`usp_ChangePriorityPoints`](../sql/public/sqlserver/02_views_procs.sql)).

**Time to close** and **time to the next failure** use Kaplan-Meier curves, because many cases are still open and many
repairs have not failed yet. Dates that the data questions reject are left out. Code: [`register.py`](../src/wims/real/register.py).

## Rock or pipe?

Rock can hold back about as much pressure as it weighs. That is close to 22.6 kPa for every metre of depth (1 psi per foot).
A column of water makes 9.8. For every closed vent flow with a shut-in pressure and a source depth, the pressure is divided
by the depth, and two outcomes are counted:

1. The case was closed as a casing failure or a wellhead seal leak. The leak sat in the well and not in the rock.
2. The other register holds a casing failure in the same well within two years of the report. This one does not depend on
   what was typed into the first register.

Both rise steeply above the two lines. The pattern holds within serious cases, within each period of reporting and within
most depth classes. In the top 20 metres most leaks sit in the pipe whatever the pressure.

The source depth is often written down after the visit. The result is a hint for the first visit and does not replace it.
In SQL it is the view `v_rock_or_pipe`.

## Questions for the data

Eleven are SQL in [`data_questions.yaml`](../config/data_questions.yaml) and one more looks for gauges that read zero for a month
while the well produces. Each has a treatment and an owner. The answers are on the
[proof page](https://which-well-first.vercel.app/proof.html#quality).

## Decisions, and what would change them

| Decision | Why | What would change it |
|---|---|---|
| Limits only for wells whose first casing shoe is at 1,500 ft or less | In shallow water the casing comes back to the platform, where every gap has a gauge. A subsea well shows only the innermost gap | A field that says platform or subsea |
| Pipe of 24 inches and more is not a pressure barrier | It is driven or drilled in to carry the well | A drawing that shows otherwise |
| The weakest section speaks for the whole string | Safe side, and depth by depth needs fluid weights that are not in the file | Fluid and cement data per well |
| The gap next to the tubing (A) has no limit here | The US file lists casing. Tubing and packers are not in it | Completion data |
| No allowance for wear or corrosion | Not in the file | A wall thickness log. It replaces the wall of the size table and the limit follows by itself |
| “No fix on file” is not called a violation | Permits to wait are not in the public register | A list of permits |
| Age is counted from the report date | It is the only date that every case has | The detection date for vent flows |
| Time to close starts with cases reported in 2003 | From 2000 to 2002 more than half of the serious cases were closed on the day they were reported, and since then 1 in 60. They were typed in when the work was done | An entry date next to the report date |
| A hundred or more closings on one day are a system load | 769 casing failures cannot be repaired on one day | A note from the register’s owner |

## Sentences are tested too

A number on the site comes from the pipeline. A sentence such as “a steel patch fails again more often than cement” is typed
by a person, so each of them has a test in [`test_claims.py`](../tests/test_claims.py). When new data stop supporting it, the
build fails.

## Read next

[The database, table by table](public_database.md) · [The simulated field](simulated_field.md) ·
[Methods used there](methods.md) · [Focal point playbook](wims_focal_point_playbook.md)
