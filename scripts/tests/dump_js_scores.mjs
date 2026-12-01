import { readFileSync } from 'node:fs';
import { buildBoard } from '../../src/board.js';
import { GK, DEF, MID, FWD, DEFAULT_WEIGHTS, DEFAULT_HORIZON } from '../../src/config.js';

const payload = JSON.parse(readFileSync(new URL('../../tests/fixtures/players.sample.json', import.meta.url), 'utf8'));
const out = {};
for (const position of [GK, DEF, MID, FWD]) {
  out[position] = buildBoard(payload, position, DEFAULT_WEIGHTS[position], DEFAULT_HORIZON).map((row) => ({
    id: row.id,
    score: row.score,
    xp: row.xp,
    expectedMinutes: row.expectedMinutes,
  }));
}
process.stdout.write(JSON.stringify(out));
