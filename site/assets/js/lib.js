// Small shared helpers: SVG, numbers, inches, heat colours, tooltips.
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'text') node.textContent = v;
    else if (v !== null && v !== undefined && v !== false) node.setAttribute(k, v === true ? '' : v);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}
export function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'text') node.textContent = v;
    else if (v !== null && v !== undefined) node.setAttribute(k, v);
  }
  node.append(...children.filter(Boolean));
  return node;
}

export const int = (x) => Math.round(x).toLocaleString('en-US');
export const dec = (x, d = 1) => x.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
export const pct = (x) => `${Math.round(x * 100)}%`;
export const psi = (x) => `${int(x)} psi`;
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
export const date = (iso, short = false) => { const [y, m, d] = iso.split('-').map(Number); return `${d} ${short ? MONTHS[m - 1].slice(0, 3) : MONTHS[m - 1]} ${y}`; };
export const plural = (n, one, many = `${one}s`) => `${int(n)} ${n === 1 ? one : many}`;
export const years = (days) => { const y = days / 365.25; return y < 1 ? plural(Math.max(1, Math.round(days / 30.44)), 'month') : `${dec(y, y < 10 ? 1 : 0)} years`; };

const EIGHTHS = ['', '⅛', '¼', '⅜', '½', '⅝', '¾', '⅞'];
export function inches(od) {
  const whole = Math.floor(od), e = (od - whole) * 8;
  return Math.abs(e - Math.round(e)) < 0.01 ? `${whole}${EIGHTHS[Math.round(e)]}` : String(od);
}

// share of the limit -> colour. White steel when calm, hot when close.
const STOPS = [[0, [244, 247, 248]], [0.5, [255, 224, 194]], [0.8, [255, 177, 99]], [1, [242, 106, 27]], [1.15, [181, 17, 47]]];
export function heat(share) {
  const s = Math.max(0, Math.min(1.15, share));
  const i = Math.max(1, STOPS.findIndex(([x]) => x >= s)), [a, ca] = STOPS[i - 1], [b, cb] = STOPS[i], t = (s - a) / (b - a);
  return `rgb(${ca.map((v, k) => Math.round(v + (cb[k] - v) * t)).join(',')})`;
}
export const heatClass = (share) => (share > 1 ? 'h4' : share > 0.8 ? 'h3' : share > 0.5 ? 'h2' : share > 0.25 ? 'h1' : 'h0');

export function tooltip(host) {
  const box = el('div', { class: 'tip', hidden: true, role: 'status' });
  host.append(box);
  return {
    show(x, y, html) {
      box.replaceChildren(...html);
      box.hidden = false;
      const w = host.clientWidth, half = Math.min(150, box.offsetWidth / 2);
      box.style.left = `${Math.max(half, Math.min(w - half, x))}px`;
      box.style.top = `${y}px`;
    },
    hide() { box.hidden = true; },
  };
}
export const line = (text, strong = false) => el(strong ? 'b' : 'div', { text, style: 'display:block' });

const cache = new Map();
export function load(path) {
  if (!cache.has(path)) cache.set(path, fetch(path).then((r) => { if (!r.ok) throw new Error(`${path}: ${r.status}`); return r.json(); }));
  return cache.get(path);
}
export const base = document.documentElement.dataset.base ?? '';

// draw again when the width changes
export function responsive(host, draw) {
  let last = 0;
  new ResizeObserver(() => { const w = Math.round(host.clientWidth); if (w && w !== last) { last = w; draw(w); } }).observe(host);
}
export const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
