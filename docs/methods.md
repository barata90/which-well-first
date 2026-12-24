# Methods and assumptions

All thresholds are in `config/wims_rules.yaml`. The values are illustrative defaults for a synthetic data set,
structured after public guidance; they are not an operator's well integrity standard.

## 1. Engineering rules

**MAWOP.** For each annulus the maximum allowable wellhead operating pressure is the lowest of 50% of the minimum
internal yield pressure (MIYP, burst) of the outer string, 80% of the MIYP of the next outer string and 75% of the
collapse rating of the inner string. This is the simplified fixed-platform definition associated with API RP 90;
the percentages are parameters. Implemented in `rules.calculate_mawop` and `wims.usp_CalculateMAWOP`, checked
against a hand calculation in `tests/test_rules.py`.

**Annulus pressure thresholds.** At or below 100 psi an annulus is a low-risk monitoring case; above 100 psi it needs
a diagnosis; above 80% of MAWOP the well is orange; above MAWOP it is red.

**24-hour bleed-down / build-up test.** SCP if the annulus cannot be bled to about 0 psi within 24 hours, or if it
rebuilds within 24 hours by more than max(10 psi, min(50 psi, 10% of the initial pressure)). No rebuild with liquid
or no returns is thermal; no rebuild with gas returns is inconclusive and is repeated after one quarter.

**Barrier test acceptance.** 400 cc/min liquid or 15 scf/min gas, the allowable SSSV leakage in API RP 14B. The same
values are assumed for tree and annulus valves in this data set. A passing test above 50% of acceptance opens a LOW
watch item.

**Barrier envelopes.** Following the two-barrier principle of ISO 16530-1 and NORSOK D-010: SCSSV and A-annulus SCP
(tubing or packer leak) belong to the primary envelope; christmas tree valves, annulus access valves and B/C-annulus
SCP (casing or cement) to the secondary envelope.

**Integrity category.** Ordered rules, first match wins (see the README table). The same logic exists in Python,
SQLite SQL and T-SQL; `tests/test_rules.py` and `scripts/sqlserver_integration.py` check parity for every month end.

## 2. Data quality

Rules are SQL queries over the stored data (`src/wims/quality.py`). Context-aware rules:

* **DQ04 unit error**: a manual value 4.5 to 12 times one neighbour and more than 3 times the other is suspected to
  be kPa typed as psi, unless a bleed was logged the same day at that pressure (a real peak that was bled).
* **DQ07 stuck transmitter**: gaps-and-islands over identical consecutive SCADA values (14 or more, non-zero).
* **DQ09 unlogged bleed**: a drop of more than 35% and 150 psi between readings with no logged bleed, no cooling of
  more than 5 degF and no tubing-head-pressure drop of more than 30%.

## 3. SCP screening from routine readings

Between consecutive readings (one day for SCADA, seven days for manual readings):

`dP = c + phi * P_prev + k * dT + delta * dTHP + e`

Exponential build-up towards a source pressure Ps with time constant tau gives `phi = -(1 - exp(-step / tau))` and
`c = -phi * Ps`. A logged bleed on the day of the earlier reading turns the pair into a post-bleed rebuild that starts
from the logged end-of-bleed pressure. Pairs with any other bleed in between are dropped; residuals beyond five
MAD-based standard deviations are trimmed once.

`P_prev` carries gauge noise, so ordinary least squares is biased towards `phi = -1` on a flat noisy series (errors
in variables) and would call every stable annulus a fast SCP. `P_prev` is therefore instrumented by the state one
step earlier, or by the logged end-of-bleed pressure for post-bleed pairs (just-identified instrumental variables).
The screen fits trailing windows (90 days SCADA, 182 days manual) at every month end, because the model assumes one
source regime inside a window. Signatures: REBUILD (Ps of at least 150 psi, tau of at most 365 days, t(phi) of -4
or lower, t(c) of 4 or higher) and, for A-annuli, COMMUNICATION (delta of at least 0.3 with t of 4 or higher: the
annulus follows tubing head pressure).

## 4. Reliability

* Elements enter observation at their age on the first day of the window (left truncation).
* A failure lies between the last passing test and the failing test (interval censoring).
* An element without a failure is censored at its **last passing test**, not at the report date. Censoring at the
  report date treats hidden failures as survival and biases sites with longer test intervals towards looking reliable.
* Failure rates use exposure up to the last test and exact (Garwood) Poisson intervals; the crude rate ratio uses
  the conditional binomial interval.
* Kaplan-Meier curves use the age at the failing test; the Weibull AFT model (lifelines) uses the interval and the
  entry age. `exp(coef)` is a time ratio. The 12-month failure probability of an element in service is
  `1 - S(a + 1) / S(a)` at its current age `a`.

## 5. Risk ranking

Consequence = 1 + offshore + manned facility + gas service + H2S (capped at 5). Likelihood = the highest applicable
level in the rule book (5: above MAWOP or both envelopes; 4: one envelope or projected SCP above MAWOP; 3: above 80%
of MAWOP, confirmed SCP within limits, a data-flagged SCP without a diagnosis, or a critical valve with a 12-month
failure probability of 25% or more; 2: overdue test, above 100 psi or watch item; 1: none). Score = L x C with bands
at 5, 10 and 15.

## 6. Synthetic data

`src/wims/generate.py` simulates 2024-2025 for 160 wells: daily temperature and tubing head pressure with shut-ins;
thermal annulus pressure; SCP as a first-order influx from a source (for the A-annulus the tubing); operator bleeds
with facility-dependent delays; 24-hour diagnostic tests; Weibull barrier element lifetimes with vendor and H2S time
ratios; periodic tests with late and missed cycles; repairs with lognormal durations; and injected data defects. The
true values are written to `data/ground_truth` and used only for validation. Validation over eight further seeds
is in `reports/validation/summary.md`.

## References

* API RP 90-1, *Annular Casing Pressure Management for Offshore Wells*, 2nd edition, American Petroleum Institute, 2021
  (formerly API RP 90, 2006).
* API RP 14B, *Design, Installation, Operation, Test, and Redesign of Subsurface Safety Valve Systems*, American
  Petroleum Institute.
* ISO 16530-1:2017, *Petroleum and natural gas industries: Well integrity, Part 1: Life cycle governance*.
* NORSOK D-010 Rev. 5, *Well integrity in drilling and well operations*, Standards Norway, 2021.
* US 30 CFR Part 250 Subpart E, casing pressure management requirements for the Outer Continental Shelf.
* Kaplan, E. L. and Meier, P. (1958). Nonparametric estimation from incomplete observations. *JASA* 53, 457-481.
* Davidson-Pilon, C. (2019). lifelines: survival analysis in Python. *Journal of Open Source Software* 4(40), 1317.
* Garwood, F. (1936). Fiducial limits for the Poisson distribution. *Biometrika* 28, 437-442.
