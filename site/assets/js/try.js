// Your own daily readings: read the file in the browser, find the shut-ins, judge the gap, hand back a table.
import { annulusVerdict, shutInTests } from './engine/shutin.js';
import { base, date, el, int, pct, plural, psi } from './lib.js';

const NAMES = { date: ['date', 'day', 'reading_date', 'dateprd', 'timestamp'], annulus: ['gap_psi', 'annulus_psi', 'annulus', 'casing_pressure', 'annulus_pressure', 'pressure_psi', 'cp', 'gap'], tubing: ['tubing_psi', 'thp_psi', 'whp_psi', 'tubing', 'thp', 'whp', 'tubing_pressure'],
  temp: ['temp_c', 'wellhead_temp_c', 'wht_c', 'temperature_c', 'temperature', 'temp', 'wht'], hours: ['hours_on', 'on_stream_hrs', 'hours', 'on_hours', 'uptime_hours'], well: ['well', 'well_name', 'annulus_id', 'tag'] };
const WORDS = { HEAT: ['Heat', 'The pressure leaves when the well cools. No test needed for now.'], 'TEST IT': ['Test it', 'The pressure stayed or came back while the well was cold. Book a bleed-down test.'], UNCLEAR: ['Not clear', 'It lost some pressure, but too little to be sure. Look again at the next shut-in.'], 'NO TEST': ['No answer yet', 'No shut-in was long, cold or loaded enough to tell.'] };

export function parseCsv(text) {
  const lines = text.replace(/^\ufeff/, '').split(/\r?\n/).filter((l) => l.trim()), sep = [';', '\t', ','].sort((a, b) => lines[0].split(b).length - lines[0].split(a).length)[0];
  const cut = (l) => { const out = []; let cur = '', q = false; for (const ch of l) { if (ch === '"') q = !q; else if (ch === sep && !q) { out.push(cur); cur = ''; } else cur += ch; } out.push(cur); return out.map((s) => s.trim()); };
  const head = cut(lines[0]).map((h) => h.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')), col = {};
  for (const [k, names] of Object.entries(NAMES)) col[k] = head.findIndex((h) => names.includes(h));
  const missing = ['date', 'annulus', 'temp', 'hours'].filter((k) => col[k] < 0);
  if (missing.length) throw new Error(`These columns were not found: ${missing.map((k) => ({ date: 'date', annulus: 'gap_psi', temp: 'temp_c', hours: 'hours_on' })[k]).join(', ')}. The first line of the file has to name them.`);
  const num = (s) => (s === undefined || s === '' ? null : Number(sep === ',' ? s : s.replace(',', '.')));
  const iso = (s) => { let m = s.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})/); if (m) return `${m[1]}-${m[2].padStart(2, '0')}-${m[3].padStart(2, '0')}`; m = s.match(/^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})/); return m ? `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}` : null; };
  const rows = [], bad = [];
  lines.slice(1).forEach((l, i) => {
    const c = cut(l), r = { well: col.well >= 0 ? c[col.well] : 'your well', date: iso(c[col.date] ?? ''), annulus: num(c[col.annulus]), tubing: col.tubing >= 0 ? num(c[col.tubing]) : null, temp: num(c[col.temp]), hours: num(c[col.hours]) };
    if (!r.date || r.hours === null || [r.annulus, r.temp, r.hours].some((v) => Number.isNaN(v))) bad.push(i + 2); else rows.push(r);
  });
  return { rows, bad };
}

export function mountTry(host) {
  const file = el('input', { type: 'file', accept: '.csv,.txt,.tsv,text/csv', id: 'csv', hidden: true, onchange: () => file.files[0]?.text().then((t) => run(t, file.files[0].name)) });
  const drop = el('div', { style: 'padding:36px 24px;border:2px dashed var(--steel);border-radius:4px;background:#fff' }, el('p', {}, el('b', { text: 'Drop a CSV file here.' }), ' One line per day with date, gap_psi, tubing_psi, temp_c and hours_on. Add a well column if the file holds more than one.'),
    el('div', { class: 'buttons', style: 'margin-top:18px' }, el('button', { type: 'button', class: 'button solid', onclick: () => file.click() }, 'Choose a file'), el('button', { type: 'button', class: 'button', onclick: () => fetch(`${base}files/sample-daily-readings.csv`).then((r) => r.text()).then((t) => run(t, 'the sample file, North Sea well F-15 D')) }, 'Use the sample file'), el('a', { class: 'button plain', href: `${base}files/sample-daily-readings.csv`, download: '' }, 'Download the sample')), file);
  drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.style.borderColor = 'var(--ink)'; });
  drop.addEventListener('dragleave', () => { drop.style.borderColor = 'var(--steel)'; });
  drop.addEventListener('drop', (e) => { e.preventDefault(); drop.style.borderColor = 'var(--steel)'; const f = e.dataTransfer.files[0]; f?.text().then((t) => run(t, f.name)); });
  const out = el('div', { class: 'stack', 'aria-live': 'polite' });
  host.replaceChildren(drop, out);
  host.classList.add('stack');

  function run(text, name) {
    let data;
    try { data = parseCsv(text); } catch (e) { out.replaceChildren(el('p', {}, el('b', { text: 'The file could not be read. ' }), e.message)); return; }
    const wells = Map.groupBy(data.rows, (r) => r.well), result = [...wells].map(([well, days]) => ({ well, days: days.length, tests: shutInTests(days) }));
    const lines = result.flatMap((r) => r.tests.map((t) => [r.well, t.start, t.days, Math.round(t.before), Math.round(t.low), Math.round(t.lost * 100), t.toppedUp ? 'yes' : 'no', t.verdict]));
    const csv = ['well,shut_in_from,days_off,gap_psi_before,gap_psi_lowest,lost_percent,topped_up,verdict', ...lines.map((l) => l.join(','))].join('\n');
    out.replaceChildren(el('h3', { text: `Read ${plural(data.rows.length, 'day')} from ${name}` }), data.bad.length ? el('p', { text: `${plural(data.bad.length, 'line')} could not be read and ${data.bad.length === 1 ? 'was' : 'were'} left out: ${data.bad.slice(0, 8).join(', ')}${data.bad.length > 8 ? ' and more' : ''}.` }) : '',
      el('div', { class: 'scroll' }, el('table', {}, el('thead', {}, el('tr', {}, el('th', { text: 'Well' }), el('th', { class: 'right', text: 'Shut-ins' }), el('th', { text: 'Answer' }), el('th', { text: 'What it means' }))),
        el('tbody', {}, ...result.map((r) => { const v = annulusVerdict(r.tests), odd = r.tests.filter((t) => t.verdict === 'REBUILT' || t.verdict === 'STAYED'); return el('tr', {}, el('td', { text: r.well }), el('td', { class: 'right', text: r.tests.length }), el('td', {}, el('span', { class: `share ${{ HEAT: 'h0', 'TEST IT': 'h4', UNCLEAR: 'h2', 'NO TEST': 'h0' }[v]}`, style: 'text-align:left', text: WORDS[v][0] })), el('td', { text: `${WORDS[v][1]}${odd.length ? ` See ${odd.slice(0, 3).map((t) => date(t.start, true)).join(', ')}.` : ''}` })); })))),
      lines.length ? el('details', {}, el('summary', { text: `All ${plural(lines.length, 'shut-in')}` }), el('div', { class: 'scroll' }, el('table', {}, el('thead', {}, el('tr', {}, ...['Well', 'Off from', 'Days', 'Before, psi', 'Lowest, psi', 'Lost', 'Topped up', 'Verdict'].map((h, i) => el('th', { class: i > 1 && i < 6 ? 'right' : '', text: h })))), el('tbody', {}, ...lines.map((l) => el('tr', {}, ...l.map((v, i) => el('td', { class: i > 1 && i < 6 ? 'right' : '', text: i === 1 ? date(v, true) : i === 5 ? `${v}%` : i === 3 || i === 4 ? int(v) : i === 7 ? v.toLowerCase() : v })))))))) : '',
      lines.length ? el('p', {}, el('button', { type: 'button', class: 'button', onclick: () => { const a = el('a', { href: URL.createObjectURL(new Blob([csv], { type: 'text/csv' })), download: 'shut-in-tests.csv' }); a.click(); } }, 'Download the result')) : '');
  }
}
