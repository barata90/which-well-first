// The queue of open serious cases: one dot per well, and the ranked list with movable points.
import { DEFAULT, score } from './engine/priority.js';
import { date, dec, el, heatClass, int, line, plural, responsive, svg, tooltip, years } from './lib.js';

const F = ['ref', 'status', 'type', 'fluid', 'flow', 'kpa', 'days', 'failures', 'openFailures', 'reported', 'source'];
export const toCase = (row) => Object.fromEntries(F.map((k, i) => [k, row[i]]));
const ROCK = 22.6;                                 // kPa per metre: about what rock weighs, and the most it can hold back
const lower = (s) => (s ? s.toLowerCase() : 'not given');
const KIND = { 'VENT FLOW': 'Vent flow', 'GAS MIGRATION': 'Gas outside the casing', 'VENT FLOW AND GAS MIGRATION': 'Vent flow and gas outside the casing' };

export function mountQueue(host, cases) {
  const chart = el('div', { class: 'fig' });
  host.replaceChildren(chart);
  const tip = tooltip(chart), ranked = cases.map((c) => ({ ...c, points: score(c).total }));
  responsive(chart, (width) => {
    const max = 39, small = width < 620, d = small ? 4.6 : 7.4, x = (y) => (y / max) * (width - 6), per = max / Math.floor((width - 6) / d), bins = new Map();
    ranked.forEach((c) => { const b = Math.floor(c.days / 365.25 / per); bins.set(b, [...(bins.get(b) ?? []), c]); });
    const tallest = Math.max(...[...bins.values()].map((v) => v.length)), H = tallest * d + 96, floor = H - 34, parts = [];
    for (const [b, list] of bins) list.sort((p, q) => q.points - p.points).forEach((c, i) => {
      const cx = b * d + d / 2 + 2, cy = floor - 3 - i * d - d / 2, past = c.days > 90;
      parts.push(svg('circle', { cx, cy, r: d / 2 - 0.5, fill: !past ? '#90a2ad' : c.points >= 50 ? '#b5112f' : c.points >= 35 ? '#f26a1b' : '#ffb163',
        onpointerenter: () => tip.show(cx, cy, [line(`Waiting ${years(c.days)}`, true), line(`${KIND[c.type]}, ${lower(c.fluid)}`), line(`${c.kpa ? `${int(c.kpa)} kPa shut in` : 'no pressure on file'}, ${dec(c.points, 0)} points`)]), onpointerleave: () => tip.hide() }));
    });
    const dx = x(90 / 365.25);
    parts.push(svg('line', { x1: 0, x2: width, y1: floor, y2: floor, class: 'base' }), svg('line', { x1: dx + 2, x2: dx + 2, y1: 14, y2: floor, stroke: '#0d3b56', 'stroke-width': 2.5 }), svg('text', { x: dx + 12, y: 26, class: 'strong', text: 'The rule: fixed within 90 days' }));
    for (const v of small ? [0, 10, 20, 30] : [0, 5, 10, 15, 20, 25, 30, 35]) parts.push(svg('text', { x: Math.max(2, x(v)), y: H - 8, class: 'quiet', 'text-anchor': v ? 'middle' : 'start', text: v ? `${v}${v === 10 || !small ? ' years' : ''}` : small ? 'today' : 'reported today' }));
    const fresh = svg('svg', { viewBox: `0 0 ${width} ${H}`, width, height: H, role: 'img', 'aria-label': `${cases.length} open serious cases by years waiting` }, ...parts), old = chart.querySelector('svg');
    if (old) old.replaceWith(fresh); else chart.prepend(fresh);
  });
}

const WEIGHTS = [['age', 'Time past the deadline'], ['pressure', 'Pressure'], ['flow', 'Flow'], ['fluid', 'What comes out'], ['history', 'Earlier casing failure']];

function reasons(c, s) {
  const out = [];
  if (s.age > 0) out.push([s.age, `waiting ${years(c.days)}`]);
  if (s.pressure > 0) out.push([s.pressure, `${int(c.kpa)} kPa when shut in`]);
  if (s.flow > 0) out.push([s.flow, `${dec(c.flow, c.flow < 10 ? 1 : 0)} m³ a day`]);
  if (s.fluid > 0) out.push([s.fluid, `${lower(c.fluid)} at surface`]);
  if (s.history > 0) out.push([s.history, c.openFailures ? 'open casing failure in the same well' : 'casing failed here before']);
  return out.sort((a, b) => b[0] - a[0]).map((r) => r[1]);
}

function first(c, s) {                             // the first thing to do, in plain words
  if (c.status === 'Abandoned') return 'Call: is the fix done but never typed in?';
  if (!c.kpa && !c.flow) return 'Measure pressure and flow. Nothing is on file.';
  if (s.fluid >= 6) return 'Sample the fluid, then plan the repair.';
  if (c.openFailures) return 'Plan one visit for both faults.';
  if (c.source > 0 && c.kpa > ROCK * c.source) return `Look at the pipe first. Rock at ${int(c.source)} m cannot hold this pressure.`;
  if (c.source > 0) return `Source on file at ${int(c.source)} m. Plan the repair.`;
  return 'Find the source depth. It says which crew to send.';
}

export function mountList(host, cases, { rows = 10, filters = false } = {}) {
  const w = { ...DEFAULT };
  let shown = rows, text = '', kind = '';
  const body = el('tbody'), note = el('p', { class: 'caption', 'aria-live': 'polite' }), more = el('button', { type: 'button', class: 'button', onclick: () => { shown += 25; draw(); } }, 'Show 25 more');
  const sliders = el('div', { class: 'weights' }, ...WEIGHTS.map(([k, name]) => {
    const value = el('span', { class: 'num', text: w[k] });
    const input = el('input', { type: 'range', min: 0, max: 40, step: 1, value: w[k], id: `w-${k}`, oninput: (e) => { w[k] = Number(e.target.value); value.textContent = w[k]; draw(); } });
    return el('div', {}, el('label', { for: `w-${k}` }, el('span', { text: name }), value), input);
  }));
  const reset = el('button', { type: 'button', class: 'button plain', onclick: () => { Object.assign(w, DEFAULT); sliders.querySelectorAll('input').forEach((i) => { i.value = DEFAULT[i.id.slice(2)]; i.dispatchEvent(new Event('input')); }); } }, 'Put the points back');
  const tools = filters ? el('div', { class: 'two' }, el('div', {}, el('label', { for: 'f-text', text: 'Find a licence number' }), el('input', { type: 'search', id: 'f-text', oninput: (e) => { text = e.target.value.trim(); shown = rows; draw(); } })),
    el('div', {}, el('label', { for: 'f-kind', text: 'Show' }), el('select', { id: 'f-kind', onchange: (e) => { kind = e.target.value; shown = rows; draw(); } }, el('option', { value: '', text: 'All open serious cases' }), el('option', { value: 'live', text: 'Wells that are not abandoned' }), el('option', { value: 'abandoned', text: 'Wells marked abandoned' }), el('option', { value: 'blank', text: 'No pressure and no flow on file' })))) : null;
  const table = el('div', { class: 'scroll' }, el('table', { class: 'list' }, el('thead', {}, el('tr', {}, el('th', { text: 'Points', class: 'right' }), el('th', { text: 'Well licence' }), el('th', { text: 'Why it is here' }), el('th', { text: 'First step' }))), body));
  host.replaceChildren(...[sliders, el('div', {}, reset), tools, table, note, more].filter(Boolean));
  host.classList.add('stack');

  function draw() {
    const list = cases.filter((c) => (!text || c.ref.includes(text)) && (!kind || (kind === 'abandoned') === (c.status === 'Abandoned') || (kind === 'blank' && !c.kpa && !c.flow)) && (kind !== 'blank' || (!c.kpa && !c.flow)))
      .map((c) => ({ c, s: score(c, w) })).sort((a, b) => b.s.total - a.s.total || b.c.days - a.c.days);
    const top = Object.values(w).reduce((a, b) => a + b, 0) || 1;
    body.replaceChildren(...list.slice(0, shown).map(({ c, s }) => el('tr', {}, el('td', { class: 'right' }, el('span', { class: `share ${heatClass((s.total / top) * 1.5)}`, text: dec(s.total, 0) })), el('td', { class: 'nowrap num', text: c.ref }), el('td', { text: `${KIND[c.type]}: ${reasons(c, s).join(', ') || 'reported lately'}.` }), el('td', { text: first(c, s) }))));
    note.textContent = `${int(Math.min(shown, list.length))} of ${plural(list.length, 'case')} shown.`;
    more.hidden = !filters || shown >= list.length;
  }
  draw();
}

export function mountRepairs(host, rows) {
  const NAME = { 'CEMENT SQUEEZE': 'Cement squeezed in', 'CEMENTED LINER': 'Smaller pipe cemented inside', 'CASING REPLACED': 'Casing replaced', PACKER: 'Packers', 'BRIDGE PLUG': 'Bridge plug', 'CASING PATCH': 'Steel patch' };
  const chart = el('div', { class: 'fig' });
  host.replaceChildren(chart);
  responsive(chart, (width) => {
    const small = width < 640, left = small ? 0 : 300, rowH = small ? 58 : 44, H = rows.length * rowH + 34, max = 0.08, x = (v) => left + (v / max) * (width - left - 48), parts = [];
    for (const v of [0, 0.02, 0.04, 0.06, 0.08]) parts.push(svg('line', { x1: x(v), x2: x(v), y1: 0, y2: H - 30, class: 'grid' }), svg('text', { x: x(v), y: H - 8, class: 'quiet', 'text-anchor': v ? 'middle' : 'start', text: `${v * 100}%` }));
    rows.forEach((r, i) => {
      const y = i * rowH + (small ? 38 : rowH / 2), hot = r.within_5y > 0.04;
      parts.push(svg('text', { x: 0, y: small ? y - 16 : y + 5, class: 'strong', text: NAME[r.repair] }), svg('text', { x: small ? width : left - 16, y: small ? y - 16 : y + 5, class: 'quiet', 'text-anchor': 'end', text: `${int(r.repairs)}${small ? ' repairs' : ''}` }),
        svg('line', { x1: x(r.lo), x2: x(Math.min(max, r.hi)), y1: y, y2: y, stroke: hot ? '#f26a1b' : '#90a2ad', 'stroke-width': 4 }), svg('circle', { cx: x(r.within_5y), cy: y, r: 7.5, fill: hot ? '#b5112f' : '#0d3b56' }), svg('text', { x: x(Math.min(max, r.hi)) + 10, y: y + 5, text: `${dec(r.within_5y * 100)}%` }));
    });
    chart.replaceChildren(svg('svg', { viewBox: `0 0 ${width} ${H}`, width, height: H, role: 'img', 'aria-label': 'Share of repaired wells with another casing failure within five years, by repair' }, ...parts));
  });
}

export function mountDepth(host, d) {
  const chart = el('div', { class: 'fig' });
  host.replaceChildren(chart);
  responsive(chart, (width) => {
    const left = 118, rows = d.counts.slice(0, 11), top = Math.max(...rows), H = 400, x = (c) => (c / top) * (width - left - 64), y = (m) => 8 + (m / 1000) * (H - 16), parts = [];
    rows.forEach((c, i) => {
      const a = d.edges[i], b = d.edges[i + 1], y0 = i === 0 ? 0 : Math.max(y(a), 30), h = i === 0 ? 24 : y(b) - y0 - 3, shallow = i === 0;
      parts.push(svg('rect', { x: left, y: y0, width: x(c), height: h, fill: shallow ? '#b5112f' : '#90a2ad' }), svg('text', { x: left - 12, y: y0 + h / 2 + 5, 'text-anchor': 'end', class: shallow ? 'strong' : 'quiet', text: shallow ? 'top 10 m' : `${a || 10}–${b} m` }), svg('text', { x: left + x(c) + 10, y: y0 + h / 2 + 5, class: shallow ? 'strong' : '', text: int(c) }));
    });
    parts.push(svg('line', { x1: left, x2: left, y1: 0, y2: H - 8, class: 'base' }));
    chart.replaceChildren(svg('svg', { viewBox: `0 0 ${width} ${H}`, width, height: H, role: 'img', 'aria-label': 'Casing failures by depth' }, ...parts));
  });
}

export function mountClose(host, rows) {
  const chart = el('div', { class: 'fig' });
  host.replaceChildren(chart);
  responsive(chart, (width) => {
    const left = 118, rowH = 42, H = rows.length * rowH + 4, max = Math.max(...rows.map((r) => r.median_days)), x = (v) => (v / max) * (width - left - 104);
    chart.replaceChildren(svg('svg', { viewBox: `0 0 ${width} ${H}`, width, height: H, role: 'img', 'aria-label': 'Median days to close a serious case, by period reported' }, ...rows.flatMap((r, i) => {
      const y = i * rowH + 4, last = i === rows.length - 1;
      return [svg('text', { x: 0, y: y + 22, class: last ? 'strong' : '', text: r.reported.replace('-', ' to ') }), svg('rect', { x: left, y, width: x(r.median_days), height: rowH - 10, fill: last ? '#f26a1b' : '#90a2ad' }), svg('text', { x: left + x(r.median_days) + 10, y: y + 22, class: last ? 'strong' : '', text: `${int(r.median_days)} days` })];
    }), svg('line', { x1: left, x2: left, y1: 0, y2: H, class: 'base' })));
  });
}

// Share of closed vent flows that sat in the pipe, by pressure per metre of depth
export function mountRock(host, d) {
  const chart = el('div', { class: 'fig' });
  host.replaceChildren(chart);
  responsive(chart, (width) => {
    const small = width < 620, H = small ? 350 : 380, top = small ? 84 : 64, floor = H - 58, n = d.classes.length, left = small ? 34 : 44, step = (width - left) / n, bar = Math.min(step - (small ? 8 : 18), 104);
    const y = (v) => floor - (v / 0.75) * (floor - top), at = (i) => left + step * (i + 0.5), parts = [];
    for (const v of [0.2, 0.4, 0.6]) parts.push(svg('line', { x1: left, x2: width, y1: y(v), y2: y(v), class: 'grid' }), svg('text', { x: 0, y: y(v) + 5, class: 'quiet', text: `${v * 100}%` }));
    d.classes.forEach((c, i) => {
      const over = c.from >= d.rock, between = c.from >= d.water && !over, range = small ? (c.to === null ? `>${c.from}` : i ? `${c.from}–${c.to}` : `0–${c.to}`) : c.to === null ? `above ${c.from}` : i ? `${c.from} to ${c.to}` : `up to ${c.to}`;
      parts.push(svg('rect', { x: at(i) - bar / 2, y: y(c.share), width: bar, height: floor - y(c.share), fill: over ? '#b5112f' : between ? '#f26a1b' : '#90a2ad' }),
        svg('line', { x1: at(i), x2: at(i), y1: y(c.lo), y2: y(c.hi), stroke: '#0d3b56', 'stroke-width': 1.5 }),
        svg('text', { x: at(i), y: y(c.hi) - 9, 'text-anchor': 'middle', class: 'strong', text: `${Math.round(c.share * 100)}%` }),
        svg('text', { x: at(i), y: floor + 21, 'text-anchor': 'middle', style: small ? 'font-size:12px' : '', text: range }), svg('text', { x: at(i), y: floor + 42, 'text-anchor': 'middle', class: 'quiet', style: small ? 'font-size:12px' : '', text: small ? int(c.cases) : `${int(c.cases)} cases` }));
    });
    const water = left + step * d.classes.findIndex((c) => c.from >= d.water), rock = left + step * d.classes.findIndex((c) => c.from >= d.rock);
    // on a phone the two names go on two rows, so they never touch
    for (const [x, words, row] of [[water, ['A column', 'of water'], 1], [rock, ['The weight', 'of the rock'], 0]]) {
      parts.push(svg('line', { x1: x, x2: x, y1: small ? 4 + row * 26 : 6, y2: floor, stroke: '#0d3b56', 'stroke-width': 2, 'stroke-dasharray': '5 5' }));
      (small ? [words.join(' ')] : words).forEach((text, i) => parts.push(svg('text', { x: x - 8, y: small ? 16 + row * 26 : 16 + i * 19, 'text-anchor': 'end', style: small ? 'font-size:14px' : '', text })));
    }
    parts.push(svg('line', { x1: left, x2: width, y1: floor, y2: floor, class: 'base' }));
    chart.replaceChildren(svg('svg', { viewBox: `0 0 ${width} ${H}`, width, height: H, role: 'img', 'aria-label': `Share of closed cases where the leak sat in the pipe, by pressure per metre of depth: ${d.classes.map((c) => `${c.to === null ? `above ${c.from}` : `${c.from} to ${c.to}`}: ${Math.round(c.share * 100)}%`).join(', ')}` }, ...parts));
  });
}

// Patch against cement at four depths
export function mountPatch(host, rows) {
  const chart = el('div', { class: 'fig' });
  host.replaceChildren(chart);
  responsive(chart, (width) => {
    const small = width < 640, left = small ? 0 : 190, rowH = small ? 92 : 68, H = rows.length * rowH + 40, max = 0.16, x = (v) => left + (Math.min(v, max) / max) * (width - left - 52), parts = [];
    for (const v of [0, 0.05, 0.1, 0.15]) parts.push(svg('line', { x1: x(v), x2: x(v), y1: 0, y2: H - 34, class: 'grid' }), svg('text', { x: x(v), y: H - 10, class: 'quiet', 'text-anchor': v ? 'middle' : 'start', text: `${v * 100}%` }));
    rows.forEach((r, i) => {
      const y = i * rowH + (small ? 28 : 0), name = r.from_m === 0 ? 'top 10 m' : r.to_m > 5000 ? 'below 1,000 m' : `${int(r.from_m)} to ${int(r.to_m)} m`;
      parts.push(svg('text', { x: 0, y: small ? y - 8 : y + rowH / 2 + 4, class: 'strong', text: name }));
      [[r.patch, 'Steel patch', '#b5112f', '#f26a1b'], [r.cement, 'Cement', '#0d3b56', '#90a2ad']].forEach(([g, what, dot, bar], j) => {
        const yy = y + 20 + j * 26;
        parts.push(svg('line', { x1: x(g.lo), x2: x(g.hi), y1: yy, y2: yy, stroke: bar, 'stroke-width': 4 }), svg('circle', { cx: x(g.within_5y), cy: yy, r: 7, fill: dot }), svg('text', { x: x(g.hi) + 10, y: yy + 5, text: `${i ? '' : `${what}, `}${dec(g.within_5y * 100)}%` }));
      });
    });
    chart.replaceChildren(svg('svg', { viewBox: `0 0 ${width} ${H}`, width, height: H, role: 'img', 'aria-label': `Another casing failure within five years, steel patch against cement: ${rows.map((r) => `${r.from_m} to ${r.to_m} m: ${dec(r.patch.within_5y * 100)}% against ${dec(r.cement.within_5y * 100)}%`).join('; ')}` }, ...parts));
  });
}
