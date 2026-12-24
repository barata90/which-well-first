// The tables and how they point at each other.
import { el, int, svg } from './lib.js';

const BOX = [ // name, column, row, what it holds
  ['steel', 0, 0, 'grade and strength'], ['steel_alias', 0, 1, 'every spelling found'], ['annulus', 0, 2, 'gap: outer, inner, next pipe'],
  ['casing_section', 1, 1, 'pipe as reported'], ['casing_string', 1, 2, 'pipe as rated'], ['report_param', 1, 3, 'as-of date, deadline'],
  ['source_file', 2, 0, 'file, date, fingerprint'], ['well', 2, 1, 'one row per well'], ['daily_reading', 2, 2, 'pressure, heat, hours'], ['priority_rule', 2, 3, 'points of the ranking'],
  ['integrity_case', 3, 1, 'leaks and failures'], ['shut_in_test', 3, 2, 'free tests, with verdict'], ['dq_finding', 3, 3, 'what is wrong, where'],
  ['resolution', 4, 0, 'how a case ended'], ['dq_rule', 4, 3, 'question, treatment, owner'],
];
const W = 196, H = 78, X = (c) => 2 + c * 238, Y = (r) => 2 + r * 132;

export function mountModel(host, counts) {
  const at = Object.fromEntries(BOX.map(([n, c, r]) => [n, { x: X(c), y: Y(r) }])), p = [];
  const link = (d) => p.push(svg('path', { d }));
  const right = (n) => `${at[n].x + W} ${at[n].y + H / 2}`, left = (n) => `${at[n].x} ${at[n].y + H / 2}`, top = (n, dx = W / 2) => `${at[n].x + dx} ${at[n].y}`, bottom = (n, dx = W / 2) => `${at[n].x + dx} ${at[n].y + H}`;
  link(`M${top('steel_alias')}L${bottom('steel')}`); link(`M${left('casing_section')}L${right('steel_alias')}`); link(`M${right('casing_section')}L${left('well')}`); link(`M${left('integrity_case')}L${right('well')}`);
  for (const dy of [-16, 0, 16]) link(`M${at.annulus.x + W} ${at.annulus.y + H / 2 + dy}H${at.casing_string.x}`);
  link(`M${at.casing_string.x + W} ${at.casing_string.y + H / 2}H${at.well.x - 21}V${at.well.y + H - 14}H${at.well.x}`); link(`M${top('daily_reading')}L${bottom('well')}`);
  link(`M${left('shut_in_test')}H${at.well.x + W + 21}V${at.well.y + H - 14}H${at.well.x + W}`); link(`M${at.dq_finding.x} ${at.dq_finding.y + H / 2}H${at.well.x + W + 21}V${at.shut_in_test.y + H / 2}`); link(`M${right('dq_finding')}L${left('dq_rule')}`);
  link(`M${top('casing_section')}V${at.source_file.y + H / 2}H${at.source_file.x}`); link(`M${top('integrity_case')}V${at.source_file.y + H / 2}H${at.source_file.x + W}`); link(`M${right('integrity_case')}H${at.resolution.x + W / 2}V${at.resolution.y + H}`);
  for (const [n, c, r, text] of BOX) p.push(svg('rect', { x: X(c), y: Y(r), width: W, height: H, rx: 3 }), svg('text', { x: X(c) + 12, y: Y(r) + 25, class: 't', text: n }), svg('text', { x: X(c) + 12, y: Y(r) + 45, class: 'quiet', text }), svg('text', { x: X(c) + 12, y: Y(r) + 65, text: counts[n] !== undefined ? `${int(counts[n])} ${counts[n] === 1 ? 'row' : 'rows'}` : '' }));
  host.replaceChildren(el('div', { class: 'scroll fig model' }, svg('svg', { viewBox: `0 0 ${X(4) + W + 4} ${Y(3) + H + 4}`, width: X(4) + W + 4, height: Y(3) + H + 4, style: 'min-width:900px;width:100%;height:auto', role: 'img', 'aria-label': 'Fifteen tables and their links' }, ...p)));
}
