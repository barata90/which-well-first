// Eight years of one gap in one line, with the shut-ins and the dead gauge marked.
import { base, date, el, int, line, load, psi, responsive, svg, tooltip } from './lib.js';

const DAY = 86400000;
export async function mountHistory(host, tests, onPick) {
  const readings = await load(`${base}data/readings.json`), wells = Object.keys(readings).filter((w) => w !== '15/9-F-5 AH');
  let well = '15/9-F-14 H';
  const picks = el('div', { class: 'picks', role: 'group', 'aria-label': 'Choose a well' }, ...wells.map((w) => el('button', { type: 'button', 'aria-pressed': String(w === well), onclick: () => { well = w; [...picks.children].forEach((b) => b.setAttribute('aria-pressed', String(b.textContent === w.replace('15/9-', '')))); draw(chart.clientWidth); } }, w.replace('15/9-', ''))));
  const chart = el('div', { class: 'fig' }), say = el('p', { class: 'readout', 'aria-live': 'polite' });
  host.replaceChildren(picks, chart, say);
  const tip = tooltip(chart);
  function draw(width) {
    const r = readings[well], n = r.day.length, H = 300, last = r.day[n - 1], x = (d) => (d / last) * width, hi = Math.max(...r.annulus.filter((v) => v !== null)), y = (v) => H - 34 - (v / hi) * (H - 70), parts = [];
    const from = Date.parse(r.from), at = (iso) => (Date.parse(iso) - from) / DAY, mine = tests.filter((t) => t.well === well);
    let zero = 0, zFrom = null, zTo = null, run = [];       // the longest stretch of producing days at exactly zero
    for (let i = 0; i <= n; i++) {
      if (i < n && r.hours[i] < 20) continue;
      if (i < n && r.annulus[i] === 0) { run.push(r.day[i]); continue; }
      if (run.length > zero) { zero = run.length; zFrom = run[0]; zTo = run.at(-1); }
      run = [];
    }
    if (zero < 100) { zero = 0; zFrom = null; zTo = null; }
    if (zero) {
      parts.push(svg('rect', { x: x(zFrom), y: 28, width: x(zTo) - x(zFrom), height: H - 62, class: 'off' }), svg('text', { x: x((zFrom + zTo) / 2), y: H / 2, 'text-anchor': 'middle', class: 'strong', text: 'No gauge here' }), svg('text', { x: x((zFrom + zTo) / 2), y: H / 2 + 22, 'text-anchor': 'middle', class: 'quiet', text: 'the file says zero' })); }
    for (const v of [0, Math.round(hi / 200) * 100, Math.round(hi / 100) * 100]) parts.push(svg('line', { x1: 0, x2: width, y1: y(v), y2: y(v), class: 'grid' }), svg('text', { x: 0, y: y(v) - 5, class: 'quiet', text: v ? psi(v) : '0' }));
    let path = '', prev = null;
    for (let i = 0; i < n; i++) { const v = r.annulus[i]; if (v === null || (zFrom !== null && r.day[i] >= zFrom && r.day[i] <= zTo)) { prev = null; continue; } path += `${prev !== null && r.day[i] - prev <= 4 ? 'L' : 'M'}${x(r.day[i]).toFixed(1)} ${y(v).toFixed(1)}`; prev = r.day[i]; }
    parts.push(svg('path', { d: path, fill: 'none', stroke: '#566b78', 'stroke-width': 1.6 }));
    for (const t of mine) { const cx = x(at(t.start)), hot = t.verdict !== 'HEAT'; parts.push(svg('path', { d: `M${cx} 14l6 -10h-12z`, fill: t.verdict === 'REBUILT' ? '#b5112f' : hot ? '#ffb163' : '#90a2ad', style: 'cursor:pointer', onclick: () => onPick?.(t), onpointerenter: () => tip.show(cx, 20, [line(date(t.start), true), line(`off for ${t.days} days, lost ${Math.round(Math.min(1, t.lost) * 100)}%`)]), onpointerleave: () => tip.hide() })); }
    const y0 = new Date(from).getUTCFullYear(), y1 = new Date(from + last * DAY).getUTCFullYear(), every = width < 560 && y1 - y0 > 4 ? 2 : 1;
    for (let q = y0 + 1; q <= y1; q += every) { const cx = x((Date.UTC(q, 0, 1) - from) / DAY); parts.push(svg('line', { x1: cx, x2: cx, y1: H - 34, y2: H - 27, class: 'base' }), svg('text', { x: cx, y: H - 8, 'text-anchor': cx < 20 ? 'start' : cx > width - 20 ? 'end' : 'middle', class: 'quiet', text: q })); }
    const fresh = svg('svg', { viewBox: `0 0 ${width} ${H}`, width, height: H, role: 'img', 'aria-label': `Gap pressure of well ${well}` }, ...parts), old = chart.querySelector('svg');
    if (old) old.replaceWith(fresh); else chart.prepend(fresh);
    say.textContent = `${int(n)} days of well ${well.replace('15/9-', '')}. The marks on top are its ${mine.length} shut-ins with a usable test; choose one to see the days around it.${zero ? ` For ${int(zero)} producing days in a row the gap reads exactly zero. The program treats that as a missing gauge.` : ''}`;
  }
  responsive(chart, draw);
}
