# The database, table by table

Written by `scripts/make_docs.py` from `sql/public/sqlite/schema.sql`. SQL Server has the same tables in the schema `pub`, plus a log of every change of points. The Access file has all of them except the raw pipe sections.

```mermaid
erDiagram
    casing_string ||--o{ annulus : "inner_string_id"
    casing_string ||--o{ annulus : "next_string_id"
    casing_string ||--o{ annulus : "outer_string_id"
    dq_rule ||--o{ dq_finding : "rule_id"
    resolution ||--o{ integrity_case : "resolution_code"
    source_file ||--o{ casing_section : "source_id"
    source_file ||--o{ dq_finding : "source_id"
    source_file ||--o{ integrity_case : "source_id"
    steel ||--o{ steel_alias : "steel_code"
    steel_alias ||--o{ casing_section : "steel_text"
    well ||--o{ annulus : "well_id"
    well ||--o{ casing_section : "well_id"
    well ||--o{ casing_string : "well_id"
    well ||--o{ daily_reading : "well_id"
    well ||--o{ dq_finding : "well_id"
    well ||--o{ integrity_case : "well_id"
    well ||--o{ shut_in_test : "well_id"
```

| Table | What one row is |
|---|---|
| [report_param](#report_param) | One row: the date every age is counted to, the deadline, and how age turns into points. |
| [source_file](#source_file) | One row per file: publisher, terms, checksum, and the balance of its rows. |
| [well](#well) | One row per well of each register, offshore and onshore. |
| [steel](#steel) | The steels that exist, with their yield strength. |
| [steel_alias](#steel_alias) | Every spelling found, the steel it stands for and the rule that decided it. |
| [casing_section](#casing_section) | Pipe as reported, repeats removed. |
| [casing_string](#casing_string) | One row per string that reaches the wellhead, with burst and collapse of its weakest section. |
| [annulus](#annulus) | The gap between two strings. Its limit is computed by a view and never typed in. |
| [daily_reading](#daily_reading) | Pressure in the gap and in the tubing, temperature and hours on, one row per well and day. |
| [shut_in_test](#shut_in_test) | The leak tests hidden in the daily readings, with their verdict. |
| [resolution](#resolution) | What a resolution code means, and whether it is a repair. |
| [integrity_case](#integrity_case) | One row per vent flow, gas migration or casing failure. |
| [priority_rule](#priority_rule) | The points of the ranking. A change is a row, not a release. |
| [dq_rule](#dq_rule) | The questions for the data, with treatment and owner. |
| [dq_finding](#dq_finding) | Every record that a question found, with its line in the source file. |

| View | What it answers |
|---|---|
| v_annulus_limit | The limit of every gap and the pipe that sets it. |
| v_open_case | Cases without a resolution, and how long they have waited. |
| v_priority | Open serious cases with their points, one column per reason. |
| v_missing_pipe_data | What stops a limit from being worked out: the call list. |
| v_fault_by_owner | Findings of the data questions per owner: the weekly page of the focal point. |

## report_param

One row: the date every age is counted to, the deadline, and how age turns into points.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| param_id | INTEGER | no | PK |  |
| as_of_date | TEXT | no |  |  |
| deadline_days | INTEGER | no |  |  |
| age_points | REAL | no |  |  |
| age_full_years | REAL | no |  |  |

## source_file

One row per file: publisher, terms, checksum, and the balance of its rows.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| source_id | INTEGER | no | PK |  |
| code | TEXT | no |  |  |
| title | TEXT | no |  |  |
| publisher | TEXT | no |  |  |
| page_url | TEXT | no |  |  |
| terms | TEXT | no |  |  |
| retrieved_on | TEXT | no |  |  |
| sha256 | TEXT | no |  |  |
| rows_received | INTEGER | no |  |  |
| rows_loaded | INTEGER | no |  |  |
| rows_repeated | INTEGER | no |  |  |
| rows_rejected | INTEGER | no |  |  |

## well

One row per well of each register, offshore and onshore.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| well_id | INTEGER | no | PK |  |
| register | TEXT | no |  |  |
| well_ref | TEXT | no |  | API number, Norwegian well name or Alberta licence number |
| setting | TEXT | no |  |  |
| area | TEXT | yes |  | offshore block, e.g. 'HI 85' |
| status | TEXT | yes |  | as written in the register |
| is_shallow | INTEGER | yes |  | offshore: casing comes back to the platform |
| drilled_on | TEXT | yes |  |  |

## steel

The steels that exist, with their yield strength.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| steel_code | TEXT | no | PK | 'Q-125' |
| yield_psi | INTEGER | no |  |  |

## steel_alias

Every spelling found, the steel it stands for and the rule that decided it.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| steel_text | TEXT | no | PK |  |
| steel_code | TEXT | yes | FK to steel.steel_code | NULL: a person has to look |
| decided_by | TEXT | no |  |  |

## casing_section

Pipe as reported, repeats removed.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| section_id | INTEGER | no | PK |  |
| well_id | INTEGER | no | FK to well.well_id |  |
| source_id | INTEGER | no | FK to source_file.source_id |  |
| source_row | INTEGER | no |  | line in the original file |
| string_type | TEXT | no |  |  |
| od_in | REAL | no |  |  |
| weight_ppf | REAL | no |  |  |
| steel_text | TEXT | no | FK to steel_alias.steel_text |  |
| top_ft | REAL | no |  |  |
| shoe_ft | REAL | no |  |  |
| reported_on | TEXT | no |  |  |

## casing_string

One row per string that reaches the wellhead, with burst and collapse of its weakest section.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| string_id | INTEGER | no | PK |  |
| well_id | INTEGER | no | FK to well.well_id |  |
| string_no | INTEGER | no |  | 1 = outermost |
| od_in | REAL | no |  |  |
| shoe_ft | REAL | no |  |  |
| sections | INTEGER | no |  |  |
| wall_in | REAL | yes |  |  |
| burst_psi | REAL | yes |  |  |
| collapse_psi | REAL | yes |  |  |
| problem | TEXT | yes |  | why there is no rating |

## annulus

The gap between two strings. Its limit is computed by a view and never typed in.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| annulus_id | INTEGER | no | PK |  |
| well_id | INTEGER | no | FK to well.well_id |  |
| name | TEXT | no |  |  |
| outer_string_id | INTEGER | no | FK to casing_string.string_id |  |
| inner_string_id | INTEGER | no | FK to casing_string.string_id |  |
| next_string_id | INTEGER | yes | FK to casing_string.string_id | the string outside the outer one, if there is one |

## daily_reading

Pressure in the gap and in the tubing, temperature and hours on, one row per well and day.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| well_id | INTEGER | no | PK FK to well.well_id |  |
| reading_date | TEXT | no | PK |  |
| annulus_psi | REAL | yes |  |  |
| tubing_psi | REAL | yes |  |  |
| temp_c | REAL | yes |  |  |
| hours_on | REAL | yes |  |  |

## shut_in_test

The leak tests hidden in the daily readings, with their verdict.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| test_id | INTEGER | no | PK |  |
| well_id | INTEGER | no | FK to well.well_id |  |
| start_date | TEXT | no |  |  |
| days | INTEGER | no |  |  |
| annulus_before_psi | REAL | no |  |  |
| annulus_low_psi | REAL | no |  |  |
| annulus_end_psi | REAL | no |  |  |
| lost_share | REAL | no |  |  |
| temp_before_c | REAL | no |  |  |
| temp_low_c | REAL | no |  |  |
| tubing_before_psi | REAL | yes |  |  |
| tubing_high_psi | REAL | yes |  |  |
| topped_up | INTEGER | no |  |  |
| verdict | TEXT | no |  |  |

## resolution

What a resolution code means, and whether it is a repair.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| resolution_code | TEXT | no | PK |  |
| meaning | TEXT | no |  |  |
| is_repair | INTEGER | no |  |  |

## integrity_case

One row per vent flow, gas migration or casing failure.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| case_id | INTEGER | no | PK |  |
| source_id | INTEGER | no | FK to source_file.source_id |  |
| source_row | INTEGER | no |  |  |
| well_id | INTEGER | no | FK to well.well_id |  |
| case_type | TEXT | no |  |  |
| severity | TEXT | no |  |  |
| fluid | TEXT | yes |  |  |
| flow_m3d | REAL | yes |  |  |
| shut_in_kpa | REAL | yes |  |  |
| depth_m | REAL | yes |  |  |
| failure_type | TEXT | yes |  |  |
| connection | TEXT | yes |  |  |
| detected_on | TEXT | yes |  |  |
| reported_on | TEXT | no |  |  |
| closed_on | TEXT | yes |  |  |
| resolution_code | TEXT | no | FK to resolution.resolution_code |  |

## priority_rule

The points of the ranking. A change is a row, not a release.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| factor | TEXT | no | PK |  |
| label | TEXT | no | PK |  |
| at_least | REAL | yes |  | for PRESSURE (kPa) and FLOW (m3/day) |
| points | REAL | no |  |  |

## dq_rule

The questions for the data, with treatment and owner.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| rule_id | TEXT | no | PK |  |
| question | TEXT | no |  | the check, as a question a colleague would ask |
| treatment | TEXT | no |  | what the analysis does about it |
| owner | TEXT | no |  |  |

## dq_finding

Every record that a question found, with its line in the source file.

| Column | Type | May be empty | Key | Note |
|---|---|---|---|---|
| finding_id | INTEGER | no | PK |  |
| rule_id | TEXT | no | FK to dq_rule.rule_id |  |
| well_id | INTEGER | yes | FK to well.well_id |  |
| source_id | INTEGER | no | FK to source_file.source_id |  |
| source_row | INTEGER | yes |  |  |
| detail | TEXT | no |  |  |
