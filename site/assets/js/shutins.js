// 71 shut-ins as dots, and the days around the chosen one as three curves.
import { date, dec, el, int, load, pct, plural, psi, responsive, svg, tooltip, line, base } from './lib.js';

const F = ['well', 'start', 'days', 'before', 'low', 'end', 'lost', 'tempBefore', 'tempLow', 'tubingBefore', 'tubingHigh', 'toppedUp', 'verdict'];
export const toTest = (row) => Object.fromEntries(F.map((k, i) => [k, row[i]]));
const WORD = { HEAT: 'It was heat.', UNCLEAR: 'Not clear enough to say.', REBUILT: 'Pressure came back while the well was cold.', STAYED: 'The pressure stayed. Book a test.' };
const FILL = { HEAT: '#90a2ad', UNCLEAR: '#ffb163', REBUILT: '#b5112f', STAYED: '#b5112f' };
const DAY = 86400000;

export function mountShutIns(host, rows, { first = ['15/9-F-12 H', '2009-09-27'], onlyWell = null } = {}) {
  const tests = rows.map(toTest).filter((t) => !onlyWell || t.well === onlyWell);
  let chosen = tests.find((t) => t.well === first[0] && t.start === first[1]) ?? tests[0], readings = null;
  const strip = el('div', { class: 'fig' }), chart = el('div', { class: 'fig' }), say = el('p', { class: 'readout', 'aria-live': 'polite' });
  host.replaceChildren(say, chart, strip);
  const tip = tooltip(strip);

  function drawStrip(width) {
    const names = [...new Set(tests.map((t) => t.well))], left = width < 560 ? 64 : 92, rowH = 40, H = names.length * rowH + 58, x = (v) => left + (v / 1) * (width - left - 14);
    const parts = [svg('text', { x: left, y: 16, class: 'strong', text: width < 560 ? 'Share of pressure lost while shut in' : 'Share of the gap’s pressure that was lost while the well was off. One dot is one shut-in.' })];
    for (const v of [0, 0.25, 0.5, 0.75, 1]) parts.push(svg('line', { x1: x(v), x2: x(v), y1: 28, y2: H - 28, class: 'grid' }), svg('text', { x: x(v), y: H - 8, class: 'quiet', 'text-anchor': v === 1 ? 'end' : 'middle', text: pct(v) }));
    names.forEach((n, i) => {
      const y = 28 + rowH * (i + 0.5);
      parts.push(svg('text', { x: 0, y: y + 5, text: n.replace('15/9-', '') }));
      const placed = [];
      tests.filter((t) => t.well === n).sort((a, b) => a.lost - b.lost).forEach((t) => {
        const cx = x(Math.min(1, t.lost));
        let k = 0;
        while (placed.some((p) => p.k === k && Math.abs(p.cx - cx) < 9)) k++;
        placed.push({ cx, k });
        const cy = y + (k % 2 ? 1 : -1) * Math.ceil(k / 2) * 4.2, on = t === chosen;
        parts.push(svg('circle', { cx, cy, r: on ? 8 : 5.5, fill: FILL[t.verdict], stroke: on ? '#0d3b56' : '#fff', 'stroke-width': on ? 3 : 1, style: 'cursor:pointer', tabindex: 0, role: 'button', 'aria-label': `${n}, ${date(t.start)}: lost ${pct(t.lost)}`,
          onclick: () => choose(t), onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose(t); } },
          onpointerenter: () => tip.show(cx, cy, [line(`${t.well.replace('15/9-', '')}, ${date(t.start, true)}`, true), line(`${psi(t.before)} before, ${psi(t.low)} at the lowest`), line(WORD[t.verdict])]), onpointerleave: () => tip.hide() }));
      });
    });
    const old = strip.querySelector('svg'), fresh = svg('svg', { viewBox: `0 0 ${width} ${H}`, width, height: H, role: 'group', 'aria-label': `${tests.length} shut-ins` }, ...parts);
    if (old) old.replaceWith(fresh); else strip.prepend(fresh);
  }

  function choose(t) { chosen = t; tip.hide(); drawStrip(strip.clientWidth); drawChart(chart.clientWidth); }

  function drawChart(width) {
    const t = chosen;
    say.replaceChildren(el('b', { text: `Well ${t.well.replace('15/9-', '')}, ${date(t.start)}: switched off for ${plural(t.days, 'day')}.` }),
      ` It cooled from ${Math.round(t.tempBefore)} to ${Math.round(t.tempLow)} °C, and the gap lost ${pct(Math.min(1, t.lost))} of its pressure. `, el('b', { text: WORD[t.verdict] }),
      t.toppedUp ? ' The jump in a single day is somebody topping the gap up.' : '', t.verdict === 'REBUILT' ? ' It sat flat for ten days and rose only in the last two before the restart. That looks like people getting ready, and one phone call settles it.' : '');
    if (!readings) return;
    const r = readings[t.well], start = (Date.parse(t.start) - Date.parse(r.from)) / DAY, a = start - 9, b = start + t.days + 8, idx = r.day.map((d, i) => [d, i]).filter(([d]) => d >= a && d <= b);
    const narrow = width < 620, left = narrow ? 0 : 200, right = 8, h = narrow ? 76 : 92, gapH = narrow ? 48 : 26, series = [['temp', 'Temperature', '°C'], ['tubing', 'Pressure in the tubing', 'psi'], ['annulus', 'Pressure in the gap', 'psi']];
    const x = (d) => left + ((d - a) / (b - a)) * (width - left - right), H = series.length * (h + gapH) + (narrow ? 28 : 30), parts = [];
    parts.push(svg('rect', { x: x(start - 0.5), y: 0, width: x(start + t.days - 0.5) - x(start - 0.5), height: H - 30, class: 'off' }), svg('text', { x: narrow ? x(start - 0.5) + 6 : (x(start - 0.5) + x(start + t.days - 0.5)) / 2, y: 17, 'text-anchor': narrow ? 'start' : 'middle', class: 'quiet', text: 'well off' }));
    series.forEach(([key, name, unit], k) => {
      const y0 = (narrow ? 46 : 26) + k * (h + gapH), vals = idx.map(([d, i]) => [d, r[key][i]]).filter(([, v]) => v !== null), hi = Math.max(...vals.map((v) => v[1]), 1), y = (v) => y0 + h - (v / hi) * (h - 8);
      const segs = []; vals.forEach(([d, v], i) => { segs.push(`${i && d - vals[i - 1][0] <= 3 ? 'L' : 'M'}${x(d).toFixed(1)} ${y(v).toFixed(1)}`); });
      const strong = key === 'annulus', col = strong ? '#f26a1b' : '#566b78';
      parts.push(svg('line', { x1: left, x2: width - right, y1: y0 + h, y2: y0 + h, class: 'grid' }), svg('path', { d: segs.join(''), fill: 'none', stroke: col, 'stroke-width': strong ? 4 : 2, 'stroke-linejoin': 'round' }));
      if (vals.length < 60) vals.forEach(([d, v]) => parts.push(svg('circle', { cx: x(d), cy: y(v), r: strong ? 4 : 2.6, fill: col })));
      const before = { temp: `${Math.round(t.tempBefore)} °C`, tubing: psi(t.tubingBefore), annulus: psi(t.before) }[key], during = { temp: `${Math.round(t.tempLow)} °C`, tubing: t.tubingHigh > t.tubingBefore ? psi(t.tubingHigh) : 'bled off', annulus: psi(t.low) }[key];
      const ty = narrow ? y0 - 6 : y0 + 34;
      parts.push(svg('text', { x: 0, y: ty, class: 'strong', text: name }));
      if (!narrow) parts.push(svg('text', { x: 0, y: ty + 21, class: 'quiet', text: `${before}, then ${during}` }));
    });
    const iso = (d) => new Date(Date.parse(r.from) + d * DAY).toISOString().slice(0, 10);
    parts.push(svg('text', { x: left, y: H - 8, class: 'quiet', text: date(iso(a), true) }), svg('text', { x: width - right, y: H - 8, class: 'quiet', 'text-anchor': 'end', text: date(iso(b), true) }));
    chart.replaceChildren(svg('svg', { viewBox: `0 0 ${width} ${H}`, width, height: H, role: 'img', 'aria-label': `Temperature, tubing pressure and gap pressure around ${date(t.start)}` }, ...parts));
  }
  responsive(strip, drawStrip);
  responsive(chart, drawChart);
  drawChart(host.clientWidth);
  load(`${base}data/readings.json`).then((d) => { readings = d; drawChart(chart.clientWidth || host.clientWidth); });
  return { choose: (well, start) => { const t = tests.find((x) => x.well === well && x.start === start); if (t) choose(t); } };
}
