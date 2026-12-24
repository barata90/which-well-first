// Pressure ratings of casing from size, weight and steel. Same formulas and size table as src/wims/real/pipe.py.
const API_WALL = {
  '4.5|9.5': .205, '4.5|10.5': .224, '4.5|11.6': .25, '4.5|13.5': .29, '4.5|15.1': .337, '5|11.5': .22, '5|13': .253, '5|15': .296, '5|18': .362, '5|21.4': .437, '5|23.2': .478,
  '5.5|14': .244, '5.5|15.5': .275, '5.5|17': .304, '5.5|20': .361, '5.5|23': .415, '6.625|20': .288, '6.625|24': .352, '6.625|28': .417, '6.625|32': .475,
  '7|20': .272, '7|23': .317, '7|26': .362, '7|29': .408, '7|32': .453, '7|35': .498, '7|38': .54, '7.625|24': .3, '7.625|26.4': .328, '7.625|29.7': .375, '7.625|33.7': .43, '7.625|39': .5, '7.625|42.8': .562,
  '7.75|46.1': .595, '8.625|24': .264, '8.625|28': .304, '8.625|32': .352, '8.625|36': .4, '8.625|40': .45, '8.625|44': .5, '8.625|49': .557,
  '9.625|32.3': .312, '9.625|36': .352, '9.625|40': .395, '9.625|43.5': .435, '9.625|47': .472, '9.625|53.5': .545, '9.875|62.8': .625,
  '10.75|32.75': .279, '10.75|40.5': .35, '10.75|45.5': .4, '10.75|51': .45, '10.75|55.5': .495, '10.75|60.7': .545, '10.75|65.7': .595,
  '11.75|42': .333, '11.75|47': .375, '11.75|54': .435, '11.75|60': .489, '11.75|65': .534, '11.875|71.8': .582,
  '13.375|48': .33, '13.375|54.5': .38, '13.375|61': .43, '13.375|68': .48, '13.375|72': .514, '13.625|88.2': .625,
  '16|65': .375, '16|75': .438, '16|84': .495, '16|97': .575, '18.625|87.5': .435, '20|94': .438, '20|106.5': .5, '20|133': .635,
};
const round = (x, d) => Math.round(x * 10 ** d) / 10 ** d;

export function wallThickness(od, weight) {
  if (!(od > 0) || !(weight > 0)) return null;
  const listed = API_WALL[`${round(od, 3)}|${round(weight, 2)}`];
  if (listed) return listed;
  const inside = od * od - 4 * (weight * (od < 14 ? 0.985 : 1)) / 10.69;
  if (inside <= 0) return null;
  const wall = (od - Math.sqrt(inside)) / 2;
  return wall / od >= 0.01 && wall / od <= 0.16 ? wall : null;
}

export const burst = (od, wall, y) => 0.875 * 2 * y * wall / od;

export function collapse(od, wall, y) {
  const slim = od / wall;
  const a = 2.8762 + 0.10679e-5 * y + 0.21301e-10 * y ** 2 - 0.53132e-16 * y ** 3;
  const b = 0.026233 + 0.50609e-6 * y;
  const c = -465.93 + 0.030867 * y - 0.10483e-7 * y ** 2 + 0.36989e-13 * y ** 3;
  const r = 3 * (b / a) / (2 + b / a);
  const f = 46.95e6 * r ** 3 / (y * (r - b / a) * (1 - r) ** 2);
  const g = f * b / a;
  const yieldLimit = (Math.sqrt((a - 2) ** 2 + 8 * (b + c / y)) + (a - 2)) / (2 * (b + c / y));
  const plasticLimit = y * (a - f) / (c + y * (b - g));
  const transitionLimit = (2 + b / a) / (3 * b / a);
  if (slim <= yieldLimit) return 2 * y * (slim - 1) / slim ** 2;
  if (slim <= plasticLimit) return y * (a / slim - b) - c;
  if (slim <= transitionLimit) return y * (f / slim - g);
  return 46.95e6 / (slim * (slim - 1) ** 2);
}

export function ratings(od, weight, y) {
  const wall = wallThickness(od, weight);
  return wall === null || !y ? null : { wall, burst: burst(od, wall, y), collapse: collapse(od, wall, y) };
}
