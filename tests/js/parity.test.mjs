// The browser engine must give the same answers as Python and SQL on every real record.
//   node --test tests/js        (Node 22.13+; reads site/data/wells.sqlite.gz)
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';
import { gunzipSync } from 'node:zlib';
import { readGrade } from '../../site/assets/js/engine/grades.js';
import { annulusLimits, surfaceStrings } from '../../site/assets/js/engine/limits.js';
import { ratings } from '../../site/assets/js/engine/pipe.js';
import { score } from '../../site/assets/js/engine/priority.js';
import { shutInTests } from '../../site/assets/js/engine/shutin.js';

const file = join(mkdtempSync(join(tmpdir(), 'wells-')), 'wells.sqlite');
writeFileSync(file, gunzipSync(readFileSync(new URL('../../site/data/wells.sqlite.gz', import.meta.url))));
const db = new DatabaseSync(file, { readOnly: true });
const all = (sql) => db.prepare(sql).all();
const near = (a, b, tol = 1e-6) => (a === null && b === null) || Math.abs(a - b) <= tol * Math.max(1, Math.abs(b));

test('published API ratings are reproduced within rounding', () => {
  for (const [od, w, ksi, b, c] of [[7, 29, 110, 11220, 8530], [9.625, 53.5, 110, 10900, 7950], [13.375, 72, 80, 5380, 2670], [20, 133, 55, 3060, 1500]]) {
    const r = ratings(od, w, ksi * 1000);
    assert.ok(Math.abs(r.burst - b) <= 10 && Math.abs(r.collapse - c) <= 10, `${od} in ${w} lb/ft`);
  }
});

test('every spelling of a steel is read the same way', () => {
  const rows = all('SELECT a.steel_text, a.steel_code, a.decided_by, s.yield_psi FROM steel_alias a LEFT JOIN steel s USING (steel_code)');
  assert.ok(rows.length > 900);
  for (const r of rows) {
    const g = readGrade(r.steel_text);
    assert.deepEqual([g.code, g.yieldPsi, g.rule], [r.steel_code, r.yield_psi, r.decided_by], r.steel_text);
  }
});

test('every annulus limit matches the database view', () => {
  const sections = Map.groupBy(all(`SELECT s.well_id, s.od_in od, s.weight_ppf weight, s.steel_text grade, s.top_ft top, s.shoe_ft shoe, s.string_type = 'LINER' liner
    FROM casing_section s JOIN well w USING (well_id) WHERE w.is_shallow = 1 ORDER BY s.section_id`), (r) => r.well_id);
  const expected = Map.groupBy(all('SELECT well_id, name, limit_psi, governed_by, problem FROM v_annulus_limit'), (r) => r.well_id);
  let compared = 0;
  for (const [id, group] of sections) {
    const got = annulusLimits(surfaceStrings(group)), want = expected.get(id) ?? [];
    assert.equal(got.length, want.length, `well ${id}`);
    for (const w of want) {
      const g = got.find((x) => x.name === w.name);
      assert.ok(near(g.limit, w.limit_psi) && g.governedBy === w.governed_by, `well ${id} annulus ${w.name}`);
      compared += 1;
    }
  }
  assert.ok(compared > 6000, `${compared} compared`);
});

test('every shut-in test matches', () => {
  const days = Map.groupBy(all('SELECT well_id, reading_date date, annulus_psi annulus, tubing_psi tubing, temp_c temp, hours_on hours FROM daily_reading'), (r) => r.well_id);
  const want = all('SELECT * FROM shut_in_test ORDER BY well_id, start_date');
  const got = [...days].flatMap(([id, d]) => shutInTests(d).map((t) => ({ id, ...t })));
  assert.equal(got.length, want.length);
  for (const w of want) {
    const g = got.find((x) => x.id === w.well_id && x.start === w.start_date);
    assert.ok(g && g.verdict === w.verdict && g.days === w.days && near(g.lost, w.lost_share) && Number(g.toppedUp) === w.topped_up, `${w.well_id} ${w.start_date}`);
  }
});

test('every priority score matches', () => {
  const rows = all('SELECT * FROM v_priority');
  assert.ok(rows.length > 500);
  for (const r of rows) {
    const s = score({ days: r.days_open, kpa: r.shut_in_kpa, flow: r.flow_m3d, fluid: r.fluid, failures: r.casing_failures, openFailures: r.open_casing_failures });
    assert.ok(near(s.total, r.points, 1e-9), `case ${r.case_id}: ${s.total} vs ${r.points}`);
  }
});
