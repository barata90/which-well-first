// One alarm for every well: drag it and count the wells it fails.
import { el, int, pct, responsive, svg } from './lib.js';

export function mountAlarm(host, limits) {
  const MAX = 6000, BIN = 200, n = limits.length;
  let alarm = 1000;
  const chart = el('div', { class: 'fig' });
  const range = el('input', { type: 'range', min: 200, max: 4000, step: 50, value: alarm, 'aria-label': 'One alarm for every well, psi' });
  const say = el('p', { class: 'readout', 'aria-live': 'polite' });
  host.replaceChildren(chart, el('div', { class: 'alarm-range' }, range), say);

  function draw(width) {
    const H = width < 560 ? 230 : 300, pad = { l: 0, r: 0, t: 34, b: 34 }, x = (v) => pad.l + (Math.min(v, MAX) / MAX) * (width - pad.l - pad.r);
    const bins = Array(MAX / BIN).fill(0);
    for (const v of limits) bins[Math.min(bins.length - 1, Math.floor(v / BIN))]++;
    const top = Math.max(...bins), y = (c) => H - pad.b - (c / top) * (H - pad.t - pad.b), w = x(BIN) - x(0);
    const parts = [];
    bins.forEach((c, i) => {
      const from = i * BIN, late = from + BIN <= alarm, part = !late && from < alarm, h = H - pad.b - y(c);
      parts.push(svg('rect', { x: x(from) + 1, y: y(c), width: Math.max(1, w - 2), height: h, fill: late ? '#b5112f' : '#90a2ad' }));
      if (part) parts.push(svg('rect', { x: x(from) + 1, y: y(c), width: Math.max(0, x(alarm) - x(from) - 1), height: h, fill: '#b5112f' }));
    });
    parts.push(svg('line', { x1: 0, x2: width, y1: H - pad.b, y2: H - pad.b, class: 'base' }));
    for (let v = 0; v <= MAX; v += width < 560 ? 2000 : 1000) parts.push(svg('text', { x: Math.max(0, Math.min(width, x(v))), y: H - 10, class: 'quiet', 'text-anchor': v === 0 ? 'start' : v === MAX ? 'end' : 'middle', text: v === MAX ? `${int(v)}+` : v === 0 ? '0 psi' : int(v) }));
    const flip = x(alarm) > width * 0.7;
    parts.push(svg('line', { x1: x(alarm), x2: x(alarm), y1: 12, y2: H - pad.b, stroke: '#0d3b56', 'stroke-width': 3 }), svg('text', { x: x(alarm) + (flip ? -10 : 10), y: 24, class: 'strong', 'text-anchor': flip ? 'end' : 'start', text: `alarm at ${int(alarm)} psi` }));
    chart.replaceChildren(svg('svg', { viewBox: `0 0 ${width} ${H}`, width, height: H, role: 'img', 'aria-label': `Histogram of the limits of ${int(n)} wells` }, ...parts));
    range.parentElement.style.cssText = `margin-left:calc(${(200 / MAX) * 100}% - 17px);width:calc(${(3800 / MAX) * 100}% + 34px)`;
    const late = limits.filter((v) => v < alarm).length, early = limits.filter((v) => v > 2 * alarm).length;
    say.replaceChildren(el('b', { text: `${int(late)} wells pass their own limit before the alarm rings.` }), ` For another ${int(early)} it rings at less than half of what the pipe can take. Together that is ${pct((late + early) / n)} of ${int(n)} wells.`);
  }
  let width = 0;
  range.addEventListener('input', () => { alarm = Number(range.value); draw(width); });
  responsive(chart, (w) => { width = w; draw(w); });
}
