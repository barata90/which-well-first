// The wall of spellings, and a box to try your own.
import { readGrade } from './engine/grades.js';
import { steelName } from './bore.js';
import { $$, el, int } from './lib.js';

export function mountSpellings(host, list, code) {
  const wall = el('p', { class: 'spellings', 'aria-label': `${list.length} spellings of ${code}` }, ...list.map((t) => el('span', { text: t })));
  const box = el('input', { type: 'text', id: 'grade-try', placeholder: 'for example HC Q 125 or N-8O', autocomplete: 'off', spellcheck: 'false' });
  const say = el('p', { class: 'readout', 'aria-live': 'polite', text: 'Try a messy one. The letter O instead of a zero is a favourite.' });
  box.addEventListener('input', () => {
    const text = box.value.trim().toUpperCase(), g = readGrade(text);
    $$('span', wall).forEach((s) => s.classList.toggle('hit', text !== '' && s.textContent === text));
    if (!text) say.textContent = 'Try a messy one. The letter O instead of a zero is a favourite.';
    else if (g.yieldPsi) say.replaceChildren(el('b', { text: `Read as ${steelName(g.code)}.` }), ` It starts to give at ${int(g.yieldPsi)} psi of stress. Decided by: ${g.rule}.`);
    else say.replaceChildren(el('b', { text: 'Not readable.' }), ' It goes to a person. The program never guesses a strength.');
  });
  host.replaceChildren(wall, el('div', { class: 'two gap-top', style: 'align-items:end' }, el('div', {}, el('label', { for: 'grade-try', text: 'Write a steel grade the way you have seen it' }), box), say));
}
