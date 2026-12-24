// Free leak tests hidden in production data. Same rule and thresholds as src/wims/real/shutin.py.
export const RULE = { baseDays: 10, minBaseDays: 3, flowingHours: 20, offHours: 1, minBasePsi: 50, minCoolingC: 15, lostHeat: 0.5, lostHolds: 0.25, rebuildShare: 0.25, rebuildPsi: 30, oneDayJump: 0.6 };
const DAY = 86400000;
const ok = (x) => x !== null && x !== undefined && !Number.isNaN(x);
const median = (v) => { const s = v.filter(ok).sort((a, b) => a - b), m = s.length >> 1; return s.length ? (s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2) : NaN; };

function judge(base, during) {
  let at = 0;
  during.forEach((v, i) => { if (v < during[at]) at = i; });
  const low = during[at], after = during.slice(at), rise = Math.max(...after) - low;
  const out = { low, end: during.at(-1), lost: 1 - low / base, toppedUp: false };
  if (rise >= Math.max(RULE.rebuildShare * base, RULE.rebuildPsi)) {
    const jump = Math.max(...after.slice(1).map((v, i) => v - after[i]));
    if (jump >= RULE.oneDayJump * rise) out.toppedUp = true;
    else return { ...out, verdict: 'REBUILT' };
  }
  return { ...out, verdict: out.lost >= RULE.lostHeat ? 'HEAT' : out.lost < RULE.lostHolds ? 'STAYED' : 'UNCLEAR' };
}

// days: [{ date: 'yyyy-mm-dd', annulus, tubing, temp, hours }] for one annulus
export function shutInTests(days) {
  const seen = new Set();
  const d = days.map((r) => ({ ...r, t: Date.parse(r.date) })).sort((a, b) => a.t - b.t).filter((r) => !seen.has(r.t) && seen.add(r.t));
  const tests = [];
  for (let i = 0; i < d.length; i++) {
    if (!(d[i].hours < RULE.offHours) || (i && d[i - 1].hours < RULE.offHours)) continue;
    let j = i;
    while (j + 1 < d.length && d[j + 1].hours < RULE.offHours) j++;
    const run = d.slice(i, j + 1), during = run.filter((r) => ok(r.annulus));
    const before = d.filter((r) => r.t >= d[i].t - RULE.baseDays * DAY && r.t < d[i].t && r.hours >= RULE.flowingHours && ok(r.annulus));
    if (before.length < RULE.minBaseDays || !during.length) continue;
    const base = median(before.map((r) => r.annulus)), warm = median(before.map((r) => r.temp));
    const cold = Math.min(...during.map((r) => r.temp).filter(ok));
    if (base < RULE.minBasePsi || !(warm - cold >= RULE.minCoolingC)) continue;
    const tub = during.map((r) => r.tubing).filter(ok);
    tests.push({ start: d[i].date, days: run.length, before: base, tempBefore: warm, tempLow: cold, tubingBefore: median(before.map((r) => r.tubing)), tubingHigh: tub.length ? Math.max(...tub) : null, ...judge(base, during.map((r) => r.annulus)) });
  }
  return tests;
}

export function annulusVerdict(tests) {
  if (!tests.length) return 'NO TEST';
  if (tests.some((t) => t.verdict === 'STAYED' || t.verdict === 'REBUILT')) return 'TEST IT';
  return tests.some((t) => t.verdict === 'HEAT') ? 'HEAT' : 'UNCLEAR';
}
