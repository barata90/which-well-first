// The cross-section of a well, to scale: steel rings, and one gap that takes the pressure of the slider.
import { annulusLimits } from './engine/limits.js';
import { calm, el, heat, inches, int, psi, svg } from './lib.js';

const TAU = Math.PI * 2;
let CX = 230, CY = 230, R = 200;                  // set for every drawing from the width at hand

function outline(r, { crush = 0, at = -0.6 } = {}) {
  const pts = [];
  for (let i = 0; i <= 96; i++) {
    const t = (i / 96) * TAU, c = Math.cos(t - at) ** 2;
    const k = 1 - crush * (0.6 * c - 0.1 * (1 - c));
    pts.push(`${(CX + r * k * Math.cos(t)).toFixed(1)} ${(CY + r * k * Math.sin(t)).toFixed(1)}`);
  }
  return `M${pts.join('L')}Z`;
}
function split(ro, ri, at) {                      // a burst pipe: open at one side, lips bent outwards
  const pts = (r, dir) => {
    const out = [];
    for (let i = 0; i <= 80; i++) {
      const t = at + 0.17 + (i / 80) * (TAU - 0.34), near = Math.min(Math.abs(t - at), Math.abs(t - at - TAU));
      const k = 1 + 0.1 * Math.exp(-((near / 0.38) ** 2));
      out.push(`${(CX + r * k * Math.cos(t)).toFixed(1)} ${(CY + r * k * Math.sin(t)).toFixed(1)}`);
    }
    return dir ? out : out.reverse();
  };
  return `M${pts(ro, true).join('L')}L${pts(ri, false).join('L')}Z`;
}

export function toStrings(rows) {                 // compact row of the data files -> string object
  return rows.map(([od, shoe, wall, burst, collapse, problem, weight, text, steel]) => ({ od, shoe, wall, burst, collapse, problem, weight, text, steel }));
}

export function pipeName(s) { return `${inches(s.od)}-\u2060inch casing`; }      // word joiner: no line break inside "13⅜-inch"

export function mountBore(host, { wells = [], next = false, start = 0.42 } = {}) {
  let index = 0, well = null, gaps = [], gap = null, value = 0, width = 0;
  const draw = el('div', { class: 'draw fig' });
  const picks = el('div', { class: 'picks', role: 'group', 'aria-label': 'Choose the gap' });
  const range = el('input', { type: 'range', min: 0, max: 1000, step: 1, 'aria-label': 'Pressure in the gap' });
  const marks = el('div', { class: 'marks', 'aria-hidden': 'true' });
  const say = el('output', { 'aria-live': 'polite' });
  const place = el('p', { class: 'small soft' });
  const controls = el('div', { class: 'controls' }, range, marks, say);
  host.classList.add('bore');
  host.replaceChildren(draw, picks, controls, place);

  const failure = (g) => Math.min(...g.parts.filter((p) => p.part !== 'next').map((p) => p.rating));
  const top = () => failure(gap) * 1.07;

  function show(w) {
    well = w;
    gaps = annulusLimits(w.strings);
    const usable = gaps.filter((g) => g.limit !== null);
    gap = usable.find((g) => g.name === gap?.name) ?? usable[0] ?? null;
    controls.hidden = !gap;
    picks.replaceChildren(...gaps.map((g) => el('button', { type: 'button', 'aria-pressed': String(g === gap), disabled: g.limit === null, onclick: () => { gap = g; value = gap.limit * start; refresh(); } },
      `Gap ${g.name}: ${inches(w.strings[g.outer].od)} × ${inches(w.strings[g.inner].od)} in`)));
    picks.hidden = gaps.length < 2;
    place.replaceChildren(...(w.note ? [w.note] : []));
    if (next && wells.length > 1) place.append(' ', el('button', { type: 'button', class: 'button plain', onclick: () => { index = (index + 1) % wells.length; value = 0; show(wells[index]); rise(); } }, 'Show another real well'));
    if (gap) value = Math.min(value || gap.limit * start, top());
    refresh();
  }

  function refresh() {
    if (!width) width = Math.round(draw.clientWidth) || 600;
    [...picks.children].forEach((b, i) => b.setAttribute('aria-pressed', String(gaps[i] === gap)));
    render();
    if (!gap) { say.textContent = gaps.length ? `No limit can be given: ${gaps[0].problem}.` : 'One string on its own has no gap to watch.'; return; }
    range.value = (value / top()) * 1000;
    range.setAttribute('aria-valuetext', psi(value));
    const l = (gap.limit / top()) * 100;
    range.style.setProperty('--track', `linear-gradient(90deg, #e6edf0 0, #ffe0c2 ${l * 0.5}%, #ffb163 ${l * 0.8}%, #f26a1b ${l}%, #b5112f ${Math.min(99, l * 1.15)}%)`);
    const f = (failure(gap) / top()) * 100;
    marks.replaceChildren(el('span', { style: `left:calc(17px + (100% - 34px) * ${l / 100})` }, `limit ${int(gap.limit)}`),
      el('span', { style: `left:calc(17px + (100% - 34px) * ${f / 100}); transform:translateX(-88%)`, class: 'fail' }, `pipe fails ${int(failure(gap))}`));
    tell();
  }

  function tell() {
    const s = well.strings, outer = s[gap.outer], inner = s[gap.inner], behind = gap.next === null ? null : s[gap.next], share = value / gap.limit, fail = failure(gap);
    const b = (t) => el('b', { text: t });
    if (value >= fail) {
      if (inner.collapse <= outer.burst) say.replaceChildren(b(`At ${psi(inner.collapse)} the ${pipeName(inner)} is crushed.`), ' The gap pushes inwards as well as outwards. That is why the limit sits far below.');
      else if (behind && behind.burst < outer.burst) say.replaceChildren(b(`At ${psi(outer.burst)} the ${pipeName(outer)} bursts, and the ${pipeName(behind)} behind it goes too.`), ` That one holds only ${psi(behind.burst)}. This is why the limit is taken from the pipe behind.`);
      else say.replaceChildren(b(`At ${psi(outer.burst)} the ${pipeName(outer)} bursts.`), behind ? ` The ${pipeName(behind)} behind it can still hold ${psi(behind.burst)}.` : ' Nothing stands behind it but cement and rock.');
    } else if (share > 1) say.replaceChildren(b('Over the limit.'), ` ${psi(value)} in a gap that may hold ${psi(gap.limit)}. Bleed the pressure down and find the source today.`);
    else if (share > 0.8) say.replaceChildren(b('Close to the limit.'), ` ${psi(value)} of ${psi(gap.limit)}. Plan the bleed-down now, while there is time.`);
    else say.replaceChildren(b('Fine.'), ` ${psi(value)} in a gap that may hold ${psi(gap.limit)}. The weak spot is the ${gap.governedBy === 'inner casing collapse' ? `${pipeName(inner)} inside it` : gap.governedBy === 'next casing burst' ? `${pipeName(behind)} behind it` : `${pipeName(outer)} around it`}.`);
  }

  function render() {
    const wide = width >= 560;
    R = wide ? Math.min(236, (width - 262) / 2) : Math.min(210, (width - 28) / 2);
    CX = R + 14; CY = R + 14;
    const s = well.strings, k = (R * 2) / s[0].od, share = gap ? value / gap.limit : 0, failed = gap && value >= failure(gap);
    const crushed = failed && s[gap.inner].collapse <= s[gap.outer].burst, burst = failed && !crushed, domino = burst && gap.next !== null && s[gap.next].burst < s[gap.outer].burst;
    const parts = [];
    parts.push(svg('circle', { cx: CX, cy: CY, r: R + 11, class: 'cement' }));
    const at = -2.35;
    s.forEach((p, i) => {
      const ro = (p.od / 2) * k, ri = ro - Math.max(4.5, (p.wall || 0.4) * k), g = gaps.find((x) => x.outer === i);
      const isCrushed = crushed && i === gap.inner, isSplit = burst && (i === gap.outer || (domino && i === gap.next));
      const colour = g && g === gap ? heat(share) : i === s.length - 1 ? '#fff' : isSplit && !g ? heat(1.2) : domino && i === gap.next ? heat(1.2) : '#fff';
      const crush = isCrushed ? 0.9 : 0;
      if (isSplit) parts.push(svg('path', { d: outline(ri + 1), class: 'void', style: `fill:${heat(1.2)}` }), svg('path', { d: wedge(ro * 1.13, at), fill: heat(1.2) }), svg('path', { d: split(ro, ri, at), class: 'pipe over' }));
      else parts.push(svg('path', { d: outline(ro, { crush }), class: `pipe${isCrushed ? ' over' : ''}` }), svg('path', { d: outline(ri, { crush }), class: `void${g && g.limit !== null ? ' can' : ''}`, style: `fill:${colour}`, onclick: g && g.limit !== null ? () => { gap = g; value = g.limit * start; refresh(); } : null }));
    });
    const last = s.at(-1), hole = (last.od / 2 - (last.wall || 0.4)) * k;
    if (!crushed || gap.inner !== s.length - 1) {
      parts.push(svg('circle', { cx: CX, cy: CY, r: hole * 0.62, fill: 'none', stroke: '#90a2ad', 'stroke-dasharray': '3 6', 'stroke-width': 1.5 }));
      if (hole * 0.62 > 46) parts.push(svg('text', { x: CX, y: CY - 2, 'text-anchor': 'middle', class: 'quiet', text: 'oil and gas' }), svg('text', { x: CX, y: CY + 17, 'text-anchor': 'middle', class: 'quiet', text: 'come up here' }));
    }
    if (wide) label(parts, s, k);
    const H = R * 2 + 28, W = wide ? width : H;
    draw.replaceChildren(svg('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img', 'aria-label': `Cross-section of a well with ${s.length} casing strings` }, ...parts));
    if (!wide) draw.append(el('div', { class: 'names' }, gap ? el('b', { class: 'psi', text: psi(value) }) : '', ...s.map((p) => el('span', {}, `${inches(p.od)} in${p.steel ? `, ${steelName(p.steel)}` : ''}`))));
  }

  function label(parts, s, k) {
    const x = R * 2 + 62, n = s.length, step = Math.min(62, (R * 1.28) / n), top = CY - R * 0.93;
    s.forEach((p, i) => {
      const y = top + i * step, r = (p.od / 2) * k - 4, dy = Math.max(-r * 0.93, Math.min(r * 0.93, y - CY)), px = CX + Math.sqrt(Math.max(0, r * r - dy * dy));
      parts.push(svg('path', { class: 'leader', d: `M${px} ${CY + dy}L${Math.max(px + 10, x - 30)} ${y}H${x - 8}` }), svg('circle', { cx: px, cy: CY + dy, r: 3.5, fill: '#0d3b56' }),
        svg('text', { x, y: y + 5, class: 'strong', style: 'font-size:17px', text: pipeName(p) }), svg('text', { x, y: y + 24, class: 'quiet', text: p.burst ? `${p.steel ? steelName(p.steel) : 'steel'}, bursts at ${int(p.burst)}` : p.problem }));
    });
    if (!gap) return;
    const ro = (s[gap.outer].od / 2 - (s[gap.outer].wall || 0.4)) * k, ri = (s[gap.inner].od / 2) * k, r = (ro + ri) / 2, y = CY + R * 0.56, dy = Math.min(R * 0.56, r * 0.8), px = CX + Math.sqrt(r * r - dy * dy);
    parts.push(svg('path', { class: 'leader', d: `M${px} ${CY + dy}L${Math.max(px + 10, x - 30)} ${y}H${x - 8}` }), svg('circle', { cx: px, cy: CY + dy, r: 3.5, fill: '#0d3b56' }),
      svg('text', { x, y: y + 5, class: 'strong', style: 'font-size:17px', text: `Pressure in gap ${gap.name}` }), svg('text', { x: x - 2, y: y + 54, class: 'psi', text: psi(value) }));
  }

  function rise() {                                // one slow rise, so it is clear that the slider moves the pressure
    if (!gap) return;
    const goal = gap.limit * start;
    if (calm) { value = goal; refresh(); return; }
    const t0 = performance.now(), run = ++ticket;
    (function tick(t) {
      if (run !== ticket) return;
      const p = Math.min(1, (t - t0) / 1100);
      value = goal * (1 - (1 - p) ** 3);
      refresh();
      if (p < 1) requestAnimationFrame(tick);
    })(t0);
  }
  let ticket = 0;
  range.addEventListener('input', () => { ticket++; value = (range.value / 1000) * top(); refresh(); });
  new ResizeObserver(() => { const w = Math.round(draw.clientWidth); if (w && w !== width) { width = w; if (well) render(); } }).observe(draw);
  if (wells.length) { show(wells[0]); rise(); }
  return { show: (w) => { ticket++; value = 0; show(w); } };
}

const wedge = (r, at) => { const a = at - 0.17, b = at + 0.17; return `M${CX} ${CY}L${CX + r * Math.cos(a)} ${CY + r * Math.sin(a)}A${r} ${r} 0 0 1 ${CX + r * Math.cos(b)} ${CY + r * Math.sin(b)}Z`; };
export const steelName = (code) => (code.startsWith('PROP-') ? `${code.slice(5)}-grade steel` : `${code} steel`);
