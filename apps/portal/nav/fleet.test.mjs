// node apps/portal/nav/fleet.test.mjs — the port must reproduce the ERP vectors (apps/erp/shuttle_sim_vectors.py).
import {readFileSync} from 'node:fs';
import {Fleet} from './fleet.js';

const fixture = JSON.parse(readFileSync(new URL('../../../shared/contracts/fixtures/shuttle_sim_vectors.json', import.meta.url)));
const fleet = new Fleet(fixture.network, fixture.trips);
let failures = 0, checks = 0;
const close = (a, b) => (a === null || b === null || typeof a !== 'number') ? a === b : Math.abs(a - b) < 1e-3;
for (const sample of fixture.samples) {
  for (const expected of sample.states) {
    const got = fleet.state(expected.vehicle, sample.t);
    for (const [key, value] of Object.entries(expected)) {
      checks++;
      if (!close(got[key] ?? null, value)) { failures++; console.log(`t=${sample.t} ${expected.vehicle}.${key}: ${got[key]} != ${value}`); }
    }
  }
}
console.log(`fleet.js: ${checks - failures}/${checks} values match the ERP vectors`);
process.exit(failures ? 1 : 0);
