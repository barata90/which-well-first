import { mountHistory } from '../history.js';
import { load } from '../lib.js';
import { mountShutIns, toTest } from '../shutins.js';
import { mountTry } from '../try.js';
mountTry(document.getElementById('own'));
const d = await load('data/home.json'), host = document.getElementById('shutins');
const view = mountShutIns(host, d.tests, { first: ['15/9-F-15 D', '2016-01-05'] });
mountHistory(document.getElementById('history'), d.tests.map(toTest), (t) => { view.choose(t.well, t.start); host.scrollIntoView({ block: 'start' }); });
