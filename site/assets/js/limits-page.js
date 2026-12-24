// Look up a real well, or type in your own pipe. Both end in the same drawing and the same two tables.
import { mountBore, pipeName, steelName, toStrings } from './bore.js';
import { readGrade } from './engine/grades.js';
import { annulusLimits, surfaceStrings } from './engine/limits.js';
import { $, base, dec, el, inches, int, load, plural, psi } from './lib.js';

const api = (r) => `${r.slice(0, 2)}-${r.slice(2, 5)}-${r.slice(5)}`;
const cell = (text, cls) => el('td', { class: cls }, text);

function stringTable(strings) {
  return el('div', { class: 'scroll' }, el('table', {}, el('thead', {}, el('tr', {}, ...[['Pipe'], ['Weight, lb/ft', 'right'], ['Steel as written'], ['Read as'], ['Shoe, ft', 'right'], ['Bursts at, psi', 'right'], ['Crushed at, psi', 'right']].map(([t, c]) => el('th', { class: c, text: t })))),
    el('tbody', {}, ...strings.map((s) => el('tr', {}, cell(`${inches(s.od)} in`), cell(s.weight ? dec(s.weight, s.weight % 1 ? 1 : 0) : 'missing', 'right'), cell(s.text || 'missing'), cell(s.steel ? steelName(s.steel) : 'left to a person'), cell(s.shoe ? int(s.shoe) : '', 'right'), cell(s.burst ? int(s.burst) : s.problem, 'right'), cell(s.collapse ? int(s.collapse) : '', 'right'))))));
}
function gapTable(strings) {
  const gaps = annulusLimits(strings), show = (p, low) => (p ? el('td', { class: 'right' }, el('span', { class: low ? 'share h2' : '', text: int(p.psi) })) : cell('', 'right'));
  return el('div', { class: 'scroll' }, el('table', {}, el('thead', {}, el('tr', {}, ...[['Gap'], ['Between'], ['From the outer pipe', 'right'], ['From the pipe behind', 'right'], ['From the inner pipe', 'right'], ['Limit, psi', 'right']].map(([t, c]) => el('th', { class: c, text: t })))),
    el('tbody', {}, ...gaps.map((g) => {
      const part = (n) => g.parts?.find((p) => p.part === n), between = `${inches(strings[g.outer].od)} and ${inches(strings[g.inner].od)} in`;
      if (g.limit === null) return el('tr', {}, cell(g.name), cell(between), el('td', { colspan: 4 }, `No limit: ${g.problem}.`));
      return el('tr', {}, cell(g.name), cell(between), show(part('outer'), part('outer').psi === g.limit), show(part('next'), part('next')?.psi === g.limit), show(part('inner'), part('inner').psi === g.limit), el('td', { class: 'right' }, el('b', { text: int(g.limit) })));
    }))));
}

export async function mountExplorer(host) {
  const box = el('input', { type: 'search', id: 'find', placeholder: 'for example Ship Shoal, Vermilion 264 or 17-706-40826', autocomplete: 'off' }), hits = el('div', { class: 'picks', role: 'group', 'aria-label': 'Wells found' });
  const count = el('p', { class: 'caption', 'aria-live': 'polite', text: 'Loading the wells.' }), drawing = el('div'), title = el('h3'), tables = el('div', { class: 'stack' });
  host.replaceChildren(el('div', { class: 'two', style: 'align-items:end' }, el('div', {}, el('label', { for: 'find', text: 'Find a well by offshore area, block or API number' }), box), el('div', { class: 'buttons' }, el('button', { type: 'button', class: 'button', onclick: () => pick(list[Math.floor(Math.random() * list.length)]) }, 'Pick one at random'))), count, hits, el('div', { class: 'gap-top stack' }, title, drawing), el('div', { class: 'gap-top' }, tables));
  const { wells } = await load(`${base}data/wells.json`);
  const all = wells.map(([ref, place, rows]) => ({ ref, place, rows, key: `${place.toLowerCase()} ${ref}` }));
  let list = all;
  const bore = mountBore(drawing);
  function pick(w) {
    if (!w) return;
    const strings = toStrings(w.rows), limits = annulusLimits(strings).filter((g) => g.limit !== null);
    title.textContent = `${w.place}, API ${api(w.ref)}`;
    bore.show({ strings, note: limits.length ? `${plural(limits.length, 'gap')} with a limit, from ${psi(Math.min(...limits.map((g) => g.limit)))} to ${psi(Math.max(...limits.map((g) => g.limit)))}.` : '' });
    tables.replaceChildren(el('h3', { text: 'The pipe on record' }), stringTable(strings), el('p', { class: 'caption', text: 'Where a string has several sections, the weakest one is shown, because pressure finds it first.' }), el('h3', { style: 'margin-top:40px', text: 'Where each limit comes from' }), gapTable(strings), el('p', { class: 'caption', text: 'The lowest of the three numbers is the limit.' }));
    [...hits.children].forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.ref === w.ref)));
  }
  function find() {
    const q = box.value.trim().toLowerCase(), digits = q.replace(/\D/g, '');
    list = !q ? all : all.filter((w) => w.key.includes(q) || (/^[\d\s-]+$/.test(q) && w.ref.includes(digits)));
    count.textContent = !q ? `${int(all.length)} wells to look at.` : list.length ? `${plural(list.length, 'well')} found${list.length > 8 ? ', the first eight are shown' : ''}.` : 'No well matches. Try an area such as High Island, or part of an API number.';
    hits.replaceChildren(...(q ? list.slice(0, 8) : []).map((w) => el('button', { type: 'button', 'data-ref': w.ref, 'aria-pressed': 'false', onclick: () => pick(w) }, `${w.place}, ${api(w.ref)}`)));
    if (q && list.length) pick(list[0]);
  }
  box.addEventListener('input', find);
  find();
  pick(all.find((w) => w.ref === '1771141184') ?? all[0]);
}

const START = [[13.375, 68, 'K-55'], [9.625, 47, 'L 80'], [7, 29, 'P-110']];
export function mountCalculator(host) {
  let rows = START.map((r) => [...r]);
  const form = el('div', { class: 'stack' }), drawing = el('div'), out = el('div', { class: 'stack' }), bore = mountBore(drawing);
  host.replaceChildren(el('div', { class: 'two wide-right' }, el('div', { class: 'stack' }, form, el('div', { class: 'buttons' }, el('button', { type: 'button', class: 'button', onclick: () => { const last = rows.at(-1)?.[0] ?? 9.625; rows.push([last > 7.625 ? 7.625 : 5.5, last > 7.625 ? 29.7 : 17, 'L-80']); build(); } }, 'Add a pipe'), el('button', { type: 'button', class: 'button plain', onclick: () => { rows = START.map((r) => [...r]); build(); } }, 'Start over'))), drawing), out);

  function build() {
    const input = (type, value, name, i, k, extra = {}) => el('input', { type, value, 'aria-label': `${name}, pipe ${i + 1}`, ...extra, oninput: (e) => { rows[i][k] = type === 'number' ? Number(e.target.value) : e.target.value; update(); } });
    form.replaceChildren(el('table', {}, el('thead', {}, el('tr', {}, el('th', { text: 'Size, in' }), el('th', { text: 'Weight, lb/ft' }), el('th', { text: 'Steel' }), el('th', {}, el('span', { class: 'skip', text: 'Remove' })))),
      el('tbody', {}, ...rows.map((r, i) => el('tr', {}, el('td', {}, input('number', r[0], 'Size', i, 0, { step: 0.125, min: 4, max: 23 })), el('td', {}, input('number', r[1], 'Weight', i, 1, { step: 0.5, min: 5, max: 400 })), el('td', {}, input('text', r[2], 'Steel', i, 2, { spellcheck: 'false' })), el('td', {}, rows.length > 2 ? el('button', { type: 'button', class: 'button plain', 'aria-label': `Remove pipe ${i + 1}`, onclick: () => { rows.splice(i, 1); build(); } }, 'Remove') : ''))))));
    update();
  }
  function update() {
    const sections = rows.map(([od, weight, grade]) => ({ od, weight, grade })), strings = surfaceStrings(sections).map((s) => { const r = rows.find((x) => x[0] === s.od) ?? []; return { ...s, weight: r[1], text: r[2], steel: readGrade(r[2]).code }; });
    if (strings.length < 2) { out.replaceChildren(el('p', { text: 'Give at least two pipes of different size. There has to be a gap between them.' })); return; }
    bore.show({ strings, note: 'Your pipe, drawn to scale. Nothing you type leaves this page.' });
    out.replaceChildren(gapTable(strings));
  }
  build();
}
