// From pipe to the pressure each annulus may hold. Same rule as src/wims/real/limits.py (US notice NTL 2009-G01, API RP 90).
import { readGrade } from './grades.js';
import { ratings } from './pipe.js';

export const DRIVE_PIPE_OD = 24, SURFACE_TOP_FT = 500, MIN_CLEARANCE_IN = 0.75;
export const SHARES = { outer: 0.5, next: 0.8, inner: 0.75, last: 0.3 };

function rateSection({ od, weight, grade }) {
  const g = readGrade(grade);
  const missing = [['size', !od], ['weight', !weight], ['steel grade', g.rule === 'missing']].filter((x) => x[1]).map((x) => x[0]);
  if (missing.length) return { problem: `${missing.join(' and ')} missing` };
  if (g.yieldPsi === null) return { problem: 'steel grade not readable' };
  const r = ratings(od, weight, g.yieldPsi);
  return r ? { ...r, problem: null } : { problem: 'weight does not fit the size' };
}

// sections: [{ od, weight, grade, top = 0, shoe = 0, liner = false }] of one well -> strings, largest first
export function surfaceStrings(sections) {
  const use = sections.filter((s) => (s.top ?? 0) <= SURFACE_TOP_FT && s.od > 0 && s.od < DRIVE_PIPE_OD && !s.liner);
  const byOd = new Map();
  for (const s of use) byOd.set(s.od, [...(byOd.get(s.od) ?? []), s]);
  const strings = [...byOd].sort((a, b) => b[0] - a[0]).map(([od, group]) => {
    const rated = group.map(rateSection), good = rated.filter((r) => !r.problem);
    const weakest = good.reduce((m, r) => (m && m.burst <= r.burst ? m : r), null);
    return { od, shoe: Math.max(...group.map((g) => g.shoe ?? 0)), sections: group.length, wall: weakest?.wall ?? null, burst: weakest?.burst ?? null,
      collapse: good.length ? Math.min(...good.map((r) => r.collapse)) : null, problem: good.length ? null : rated[0].problem };
  });
  const merged = [];
  for (const x of strings) {
    const a = merged.at(-1);
    if (a && a.od - 2 * (a.wall || 0.4) - x.od < MIN_CLEARANCE_IN) {
      a.shoe = Math.max(a.shoe, x.shoe); a.sections += x.sections;
      if (a.burst && x.burst) { a.burst = Math.min(a.burst, x.burst); a.collapse = Math.min(a.collapse, x.collapse); }
      else if (x.burst) Object.assign(a, { wall: x.wall, burst: x.burst, collapse: x.collapse, problem: null });
    } else merged.push({ ...x });
  }
  return merged;
}

// one entry per gap, from the inside out: B, C, D ...
export function annulusLimits(strings) {
  const out = [];
  for (let k = 0; k < strings.length - 1; k++) {
    const outer = strings[k], inner = strings[k + 1], next = k ? strings[k - 1] : null;
    const problem = [outer, inner, next].find((s) => s?.problem)?.problem ?? null;
    const row = { name: 'BCDEFG'[strings.length - 2 - k], outer: k, inner: k + 1, next: next ? k - 1 : null, limit: null, governedBy: null, parts: null, problem };
    if (!problem) {
      row.parts = next
        ? [{ part: 'outer', why: 'outer casing burst', psi: SHARES.outer * outer.burst, rating: outer.burst, share: SHARES.outer }, { part: 'next', why: 'next casing burst', psi: SHARES.next * next.burst, rating: next.burst, share: SHARES.next },
          { part: 'inner', why: 'inner casing collapse', psi: SHARES.inner * inner.collapse, rating: inner.collapse, share: SHARES.inner }]
        : [{ part: 'outer', why: 'last casing burst', psi: SHARES.last * outer.burst, rating: outer.burst, share: SHARES.last }, { part: 'inner', why: 'inner casing collapse', psi: SHARES.inner * inner.collapse, rating: inner.collapse, share: SHARES.inner }];
      const low = row.parts.reduce((m, p) => (p.psi < m.psi ? p : m));
      row.limit = low.psi; row.governedBy = low.why;
    }
    out.push(row);
  }
  return out.reverse();
}
