// The real database, in the browser. sql.js runs SQLite compiled to WebAssembly; nothing is sent anywhere.
import { base, el, int, plural } from './lib.js';

const QUESTIONS = [
  ['Which well first?', `-- Points are added up in a view, from rules kept in a table
SELECT well_ref, days_open, shut_in_kpa, flow_m3d, fluid, points
FROM v_priority
ORDER BY points DESC, days_open DESC
LIMIT 15;`],
  ['How much may each gap of one well hold?', `SELECT w.area, l.name AS gap, l.outer_od_in, l.inner_od_in,
       ROUND(l.limit_psi) AS limit_psi, l.governed_by
FROM v_annulus_limit l
JOIN well w ON w.well_id = l.well_id
WHERE w.well_ref = '1771141184'
ORDER BY l.name;`],
  ['How is one steel written?', `SELECT steel_text, decided_by, COUNT(s.section_id) AS times_used
FROM steel_alias a
JOIN casing_section s USING (steel_text)
WHERE a.steel_code = 'X-80'
GROUP BY steel_text, decided_by
ORDER BY times_used DESC;`],
  ['Which wells are in both Alberta registers?', `-- A vent flow and a casing failure in the same well: which came first?
WITH v AS (SELECT well_id, MIN(reported_on) AS vent FROM integrity_case
           WHERE case_type <> 'CASING FAILURE' AND resolution_code <> 'ENTRY ERROR' GROUP BY well_id),
     f AS (SELECT well_id, MIN(detected_on) AS failure FROM integrity_case
           WHERE case_type = 'CASING FAILURE' AND resolution_code <> 'ENTRY ERROR' GROUP BY well_id)
SELECT CASE WHEN vent < failure THEN 'vent flow first' WHEN vent > failure THEN 'casing failure first'
            ELSE 'same day' END AS what_came_first,
       COUNT(*) AS wells
FROM v JOIN f USING (well_id)
GROUP BY 1
ORDER BY wells DESC;`],
  ['Did the leak sit in the rock or in the pipe?', `-- What the pressure hinted at, and what the closed cases turned out to be
SELECT reading, COUNT(*) AS closed_cases,
       ROUND(100.0 * AVG(resolution_code IN ('CASING FAILURE', 'WELLHEAD SEAL')), 1) AS percent_in_the_pipe
FROM v_rock_or_pipe
WHERE closed_on IS NOT NULL
GROUP BY reading
ORDER BY percent_in_the_pipe;`],
  ['What does the pipe behind decide?', `SELECT name AS gap, governed_by, COUNT(*) AS gaps,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY name), 1) AS percent
FROM v_annulus_limit
WHERE limit_psi IS NOT NULL
GROUP BY name, governed_by
ORDER BY name, gaps DESC;`],
  ['On which day did the system close cases by itself?', `SELECT s.title, c.closed_on, COUNT(*) AS closed_that_day
FROM integrity_case c
JOIN source_file s USING (source_id)
WHERE c.closed_on IS NOT NULL
GROUP BY s.title, c.closed_on
HAVING COUNT(*) >= 100
ORDER BY closed_that_day DESC;`],
  ['What is wrong with the data, and who fixes it?', `SELECT r.rule_id, r.question, COUNT(f.finding_id) AS found, r.owner
FROM dq_rule r
LEFT JOIN dq_finding f USING (rule_id)
GROUP BY r.rule_id
ORDER BY found DESC;`],
];

let opening;
async function open() {
  if (!opening) opening = (async () => {
    if (!window.initSqlJs) await new Promise((ok, no) => document.head.append(el('script', { src: `${base}assets/vendor/sql-wasm.js`, onload: ok, onerror: no })));
    const [SQL, packed] = await Promise.all([window.initSqlJs({ locateFile: (f) => `${base}assets/vendor/${f}` }), fetch(`${base}data/wells.sqlite.gz`)]);
    let bytes = new Uint8Array(await packed.arrayBuffer());
    if (bytes[0] === 0x1f && bytes[1] === 0x8b) bytes = new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
    return new SQL.Database(bytes);
  })();
  return opening;
}

export function mountSql(host) {
  let current = 0;
  const area = el('textarea', { id: 'query', spellcheck: 'false', 'aria-label': 'SQL' }), status = el('p', { class: 'caption', role: 'status' }), out = el('div', { class: 'scroll' });
  const asks = el('ul', { class: 'asks' }, ...QUESTIONS.map(([q], i) => el('li', {}, el('button', { type: 'button', 'aria-pressed': String(i === 0), onclick: () => { current = i; choose(); run(); } }, q))));
  host.replaceChildren(el('div', { class: 'sql' }, el('div', { class: 'stack' }, el('h2', { class: 'plain', text: 'Ask one of these' }), asks), el('div', { class: 'stack' }, el('label', { for: 'query', text: 'Or write your own' }), area, el('div', { class: 'buttons' }, el('button', { type: 'button', class: 'button solid', onclick: run }, 'Run')), status, out)));
  area.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) run(); });
  function choose() { area.value = QUESTIONS[current][1]; [...asks.children].forEach((li, i) => li.firstChild.setAttribute('aria-pressed', String(i === current))); }
  async function run() {
    status.textContent = opening ? 'Running.' : 'Opening the database, 4 MB. This happens once.';
    try {
      const db = await open(), t0 = performance.now(), sets = db.exec(area.value), ms = performance.now() - t0;
      if (!sets.length) { status.textContent = 'Done. No rows to show.'; out.replaceChildren(); return; }
      const { columns, values } = sets.at(-1), numeric = columns.map((c, k) => !/_ref$/.test(c) && values.some((v) => typeof v[k] === 'number') && values.every((v) => v[k] === null || typeof v[k] === 'number'));
      status.textContent = `${plural(values.length, 'row')} in ${ms < 10 ? ms.toFixed(1) : int(ms)} ms${values.length > 200 ? ', the first 200 are shown' : ''}.`;
      out.replaceChildren(el('table', {}, el('thead', {}, el('tr', {}, ...columns.map((c, k) => el('th', { class: numeric[k] ? 'right' : '', text: c })))), el('tbody', {}, ...values.slice(0, 200).map((v) => el('tr', {}, ...v.map((x, k) => el('td', { class: numeric[k] ? 'right' : '', text: x === null ? '' : numeric[k] ? x.toLocaleString('en-US', { maximumFractionDigits: 2 }) : x })))))));
    } catch (e) { status.textContent = `The database answered: ${e.message}`; out.replaceChildren(); }
  }
  choose();
  return { run };
}
