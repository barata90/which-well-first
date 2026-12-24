// Points for an open serious case. Same steps as config/priority.yaml and the SQL view v_priority; the maxima can be moved.
export const DEFAULT = { age: 30, pressure: 25, flow: 20, fluid: 10, history: 15 };
const step = (v, steps) => (v === null || v === undefined ? 0 : steps.find(([from]) => v >= from)?.[1] ?? 0);
const LIQUID = ['CRUDE OIL', 'CONDENSATE', 'HYDROCARBON LIQUID', 'CRUDE BITUMEN'], WATER = ['SALINE', 'NON-SALINE', 'USABLE WATER', 'UNUSABLE WATER'];
const r1 = (x) => Math.round(x * 10) / 10;

// c: { days, kpa, flow, fluid, failures, openFailures }
export function score(c, w = DEFAULT) {
  const p = {
    age: r1(w.age * Math.min(1, Math.max(0, (c.days - 90) / 3652.5))),
    pressure: w.pressure * step(c.kpa, [[3000, 1], [1000, 0.6], [300, 0.3], [1, 0.1]]),
    flow: w.flow * step(c.flow, [[300, 1], [30, 0.5], [1, 0.2]]),
    fluid: w.fluid * (LIQUID.includes(c.fluid) ? 1 : WATER.includes(c.fluid) ? 0.6 : 0),
    history: w.history * (c.openFailures > 0 ? 1 : c.failures > 0 ? 0.6 : 0),
  };
  return { ...p, total: r1(p.age + p.pressure + p.flow + p.fluid + p.history) };
}
