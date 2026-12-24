// Free-text steel grade -> grade and yield strength. Same rules, in the same order, as src/wims/real/grades.py.
const KNOWN = [35, 40, 42, 46, 50, 52, 55, 56, 60, 65, 70, 75, 80, 85, 90, 95, 100, 105, 110, 115, 120, 125, 130, 135, 140, 150, 155];
const CONNECTIONS = [
  /\bXT ?-?\d?[- ]?\d*\s?GT?B?\b/g, /\bXT\d\S*/g, /\b(?:S|H|SQ[- ]?S|HDX?)[- ]?90\S*/g, /\b90 ?D?ME?\b/g, /\bW(?:EDGE|EDG)?[ -]?[56]\d\d\w*/g,
  /\bSLIJ[- ]?\w*/g, /\bMAC[- ]?(?:II|2|I)?\b/g, /\b(?:BU?RST|BURSTY|BUSRT|RUPTURE|RUP)\.? ?(?:DIS[CK]S?|DSK)?\S*(?: \d{4,5})?/g, /\bVAM ?\w*/g, /\bTSH\b.*$/g,
  /\bQT\/?MT\b/g, /\b\d+(?:\.\d+)?["¿'] ?/g, /\b10K\b/g, /\bDQ[- ]?S60D?\b/g, /\bWLSF\b/g, /\bSLSF\b/g, /\bPBR\b/g,
];
const API = { H: [40], J: [55], K: [55], M: [65], N: [80], L: [80], R: [95], S: [95, 80, 105, 135], T: [95], C: [75, 90, 95, 100, 110], P: [105, 110], Q: [125], V: [150], X: [42, 46, 50, 52, 56, 60, 65, 70, 80, 85] };
const TRADE = ['CR', 'TN', 'SM', 'VM', 'JFE', 'SD', 'NK'];

export function tidy(text) {
  let s = text.toUpperCase().replace(/\u00a0/g, ' ').trim();
  s = s.replace(/(?<=\d)O\b|(?<=[A-Z][- ])O(?=\d)/g, '0');
  for (const p of CONNECTIONS) s = s.replace(p, ' ');
  s = s.replace(/["'`=.,;:_/\\()+*#&]+/g, ' ').replace(/\s*-[\s-]*/g, '-');
  return s.replace(/\s+/g, ' ').replace(/^[ -]+|[ -]+$/g, '');
}

export function readGrade(text) {
  const raw = (text ?? '').trim();
  if (['', '0', '0.0', '00', 'N/A', 'NA', 'UNKNOWN', 'UNK', '?', '-'].includes(raw)) return { code: null, yieldPsi: null, rule: 'missing' };
  const s = tidy(raw);
  if (!s) return { code: null, yieldPsi: null, rule: 'no grade in the text' };
  for (const [, letters, number] of s.matchAll(/([A-Z]+)[- ]?(\d{2,3})(?!\d)/g)) {
    const letter = letters.at(-1), ksi = Number(number);
    if (API[letter]?.includes(ksi) && !TRADE.some((t) => letters.endsWith(t))) return { code: `${letter}-${ksi}`, yieldPsi: ksi * 1000, rule: 'API letter and number' };
  }
  if (/^(?:GR(?:ADE)?[- ]?)?B(?: SMLS)?$/.test(s)) return { code: 'B', yieldPsi: 35000, rule: 'line pipe grade B' };
  const hits = [...s.matchAll(/(?<!\d)(\d{2,3})(?!\d)/g)].map((m) => Number(m[1])).filter((n) => KNOWN.includes(n) && n >= 40);
  if (hits.length) { const top = Math.max(...hits); return { code: `PROP-${top}`, yieldPsi: top * 1000, rule: 'strength number in a trade name' }; }
  return { code: null, yieldPsi: null, rule: 'not readable' };
}
