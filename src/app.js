import { GK, DEF, MID, FWD, DEFAULT_WEIGHTS, DEFAULT_HORIZON, FIXTURE_HORIZONS, SHRINK_K } from './config.js';
import { buildBoard } from './board.js';
import { compareRows, renderBanner, renderTabs, renderTable, renderWeights, setColumnLabel } from './ui.js';

const POSITIONS = [GK, DEF, MID, FWD];
const TIMEFRAMES = [
  { key: 'season', label: 'Season to date' },
  { key: 'last4', label: 'Last 4 GWs' },
  { key: 'last2', label: 'Last 2 GWs' },
];

const state = {
  payload: null,
  board: null,
  team: null,
  position: MID,
  weights: structuredClone(DEFAULT_WEIGHTS),
  horizon: DEFAULT_HORIZON,
  timeframe: 'season',
  shrinkK: SHRINK_K,
  hideUnavailable: true,
  minMinutes: 0,
  maxPrice: 17.0,
  sortKey: 'xp',
  showGuide: false,
  showTeam: false,
};

const el = (id) => document.getElementById(id);

async function loadJson(path) {
  // Cache-bust: the Pages CDN will otherwise serve stale JSON after a refresh.
  const response = await fetch(`${path}?v=${Date.now()}`);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function attachBoard(payload, board) {
  const byId = new Map((board.players || []).map((player) => [player.id, player]));
  for (const player of payload.players) {
    const extra = byId.get(player.id);
    if (!extra) continue;
    player.projections = extra.projections || null;
    player.minutesByBasis = extra.minutes_by_basis || null;
    player.boardXp = extra.xp;
    player.boardXpNext = extra.xp_next;
    player.boardMinutes = extra.expected_minutes;
  }
}

function baselinePoints(player, teamMatches) {
  return teamMatches > 0 ? player.total_points / teamMatches : 0;
}

function headlineXp(row) {
  const basis = state.timeframe;
  const horizon = String(state.horizon);
  const fromBoard = row.projections?.[basis]?.[horizon];
  const xp = fromBoard ?? row.boardXp ?? row.xp;
  const xpNext = row.projections?.[basis]?.['1'] ?? row.boardXpNext ?? xp;
  const expectedMinutes = row.minutesByBasis?.[basis] ?? row.boardMinutes ?? row.expectedMinutes;
  return { xp, xpNext, expectedMinutes };
}

function visibleRows() {
  const board = buildBoard(state.payload, state.position, state.weights[state.position], state.horizon, state.shrinkK);
  const teams = new Map(state.payload.teams.map((t) => [t.id, t.short_name]));
  const matches = state.payload.team_matches_played || {};
  const projected = board.map((row) => ({ ...row, ...headlineXp(row) }));

  // Outliers are measured against players who actually feature, at 3 SD not 2.
  // Measured on live data: xP is right-skewed, so 2 SD flagged 16 of 231 midfielders —
  // most of the visible board — which makes the badge meaningless. 3 SD flags 0-2.
  const playing = projected.filter((r) => r.expectedMinutes > 0).map((r) => r.xp);
  const mean = playing.reduce((a, b) => a + b, 0) / (playing.length || 1);
  const sd = Math.sqrt(playing.reduce((a, b) => a + (b - mean) ** 2, 0) / (playing.length || 1));
  const maxXp = Math.max(0.01, ...playing);

  return projected
    .map((row) => {
      const teamMatches = Number(matches[row.team] ?? 0);
      return {
        ...row,
        teamName: teams.get(row.team) ?? '?',
        bar: row.xp / maxXp,
        valuePerMillion: (row.xp / (state.horizon || 1)) / row.price,
        baseline: baselinePoints(row, teamMatches),
        isOutlier: sd > 0 && row.xp > mean + 3 * sd,
      };
    })
    .filter((row) => {
      if (state.hideUnavailable && row.status !== 'a') return false;
      if (row.expectedMinutes < state.minMinutes) return false;
      if (row.price > state.maxPrice) return false;
      // Last 2 / last 4 rescore from board.json projections. Without those, the
      // old behaviour was a filter on snapshot windows, which is all we can do.
      if (state.timeframe !== 'season' && !row.projections && !row[state.timeframe]) return false;
      return true;
    })
    .sort((a, b) => compareRows(a, b, state.sortKey));
}

function renderTeam(container, team) {
  container.replaceChildren();
  if (!team) {
    const p = document.createElement('p');
    p.className = 'note';
    p.textContent = 'Squad file is not available yet. It is written to data/team.json on the next refresh.';
    container.appendChild(p);
    return;
  }
  const heading = document.createElement('h2');
  heading.textContent = team.team_name || 'My team';
  container.appendChild(heading);

  const meta = document.createElement('p');
  meta.className = 'team-meta';
  const bits = [
    `Planning GW ${team.planning_gameweek}`,
    `Bank £${Number(team.bank).toFixed(1)}m`,
    `Team value £${Number(team.team_value).toFixed(1)}m`,
    `Free transfers (estimate) ${team.free_transfers_estimate}`,
  ];
  meta.textContent = bits.join(' · ');
  container.appendChild(meta);

  const estimate = document.createElement('p');
  estimate.className = 'note note-estimate';
  estimate.textContent = team.selling_price_note || 'Selling prices are estimates.';
  container.appendChild(estimate);

  const captain = team.captain;
  if (captain) {
    const cap = document.createElement('p');
    cap.className = 'team-meta';
    cap.textContent = `Suggested captain: ${captain.name} (${captain.team_short || '?'}) · next GW ${Number(captain.xp_next).toFixed(2)} xP · 5 GW ${Number(captain.xp).toFixed(2)} xP`;
    container.appendChild(cap);
  }

  container.appendChild(lineup('Suggested XI', team.suggested_xi, captain && captain.id));
  container.appendChild(lineup('Bench', team.suggested_bench, null));

  const transfers = document.createElement('h3');
  transfers.textContent = 'Out → In, by position';
  container.appendChild(transfers);
  const table = document.createElement('table');
  table.className = 'team-table';
  const head = document.createElement('thead');
  const hr = document.createElement('tr');
  for (const label of ['Pos', 'Out', 'In', 'Cost', 'xP Δ', 'Next Δ']) {
    const th = document.createElement('th');
    th.textContent = label;
    hr.appendChild(th);
  }
  head.appendChild(hr);
  table.appendChild(head);
  const body = document.createElement('tbody');
  const names = { 1: 'GK', 2: 'DEF', 3: 'MID', 4: 'FWD' };
  for (const position of ['1', '2', '3', '4']) {
    for (const row of (team.transfers && team.transfers[position]) || []) {
      const tr = document.createElement('tr');
      const cells = [
        names[position],
        `${row.out_name} (${row.out_team || '?'})`,
        `${row.in_name} (${row.in_team || '?'})`,
        Number(row.cost).toFixed(1),
        (row.xp_delta > 0 ? '+' : '') + Number(row.xp_delta).toFixed(2),
        (row.xp_next_delta > 0 ? '+' : '') + Number(row.xp_next_delta).toFixed(2),
      ];
      for (const value of cells) {
        const td = document.createElement('td');
        td.textContent = value;
        tr.appendChild(td);
      }
      body.appendChild(tr);
    }
  }
  if (!body.children.length) {
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.colSpan = 6;
    td.className = 'empty-message';
    td.textContent = 'No in-budget moves under the 3-per-club rule.';
    tr.appendChild(td);
    body.appendChild(tr);
  }
  table.appendChild(body);
  container.appendChild(table);
}

function lineup(title, players, captainId) {
  const wrap = document.createElement('section');
  const h = document.createElement('h3');
  h.textContent = title;
  wrap.appendChild(h);
  const list = document.createElement('div');
  list.className = 'lineup';
  for (const player of players || []) {
    const chip = document.createElement('span');
    chip.className = 'chip' + (player.id === captainId ? ' captain' : '');
    chip.textContent = `${player.name} ${player.team_short || ''}`.trim();
    list.appendChild(chip);
  }
  wrap.appendChild(list);
  return wrap;
}

function render() {
  renderTabs(el('tabs'), POSITIONS, state.position, (position) => {
    state.position = position;
    state.showGuide = false;
    state.showTeam = false;
    render();
  });

  // Extra tabs — renderTabs clears the nav, so append after it.
  if (!el('tabs').querySelector('[data-team]')) {
    const teamBtn = document.createElement('button');
    teamBtn.setAttribute('role', 'tab');
    teamBtn.dataset.team = '';
    teamBtn.textContent = 'My team';
    teamBtn.addEventListener('click', () => {
      state.showTeam = true;
      state.showGuide = false;
      render();
    });
    el('tabs').appendChild(teamBtn);
  }
  if (!el('tabs').querySelector('[data-guide]')) {
    const btn = document.createElement('button');
    btn.setAttribute('role', 'tab');
    btn.dataset.guide = '';
    btn.textContent = 'Guide';
    btn.addEventListener('click', () => {
      state.showGuide = true;
      state.showTeam = false;
      render();
    });
    el('tabs').appendChild(btn);
  }
  el('tabs').querySelector('[data-guide]').setAttribute('aria-selected', String(state.showGuide));
  el('tabs').querySelector('[data-team]').setAttribute('aria-selected', String(state.showTeam));
  if (state.showTeam || state.showGuide) {
    for (const button of el('tabs').querySelectorAll('[role="tab"]')) {
      if (!button.dataset.guide && !button.dataset.team) button.setAttribute('aria-selected', 'false');
    }
  }

  const showBoard = !state.showGuide && !state.showTeam;
  el('controls').hidden = !showBoard;
  el('board').hidden = !showBoard;
  el('guide-panel').hidden = !state.showGuide;
  el('team-panel').hidden = !state.showTeam;
  if (state.showTeam) {
    renderTeam(el('team-panel'), state.team);
    return;
  }
  if (state.showGuide) return;

  renderWeights(el('weights'), state.weights[state.position], (key, value) => {
    state.weights[state.position][key] = value;
    render();
  });
  // Produce a context-specific message when the table is empty so the user is
  // never looking at a blank page with no explanation.
  const TIMEFRAME_LABELS = { last4: 'Last 4 GWs', last2: 'Last 2 GWs' };
  const emptyMessage = state.timeframe !== 'season' && !state.board
    ? `No ${TIMEFRAME_LABELS[state.timeframe]} data yet — the pipeline needs two runs to generate window snapshots.`
    : 'No players match the current filters.';

  setColumnLabel('xp', state.horizon === 1 ? 'Next GW' : `xP (${state.horizon})`);
  renderTable(el('board-head'), el('board-body'), visibleRows(), state.sortKey, (key) => {
    state.sortKey = key;
    render();
  }, emptyMessage);
  el('footer-note').textContent =
    'xP is fixture-adjusted expected points over the selected horizon. ' +
    'Score is the old within-position percentile and is not comparable across tabs. ' +
    'This model has not been shown to predict better than simple heuristics — see the README.';
}

function wireControls() {
  const horizon = el('horizon');
  horizon.innerHTML = FIXTURE_HORIZONS.map((n) => `<option value="${n}">${n === 1 ? 'Next GW' : n + ' GWs'}</option>`).join('');
  horizon.value = String(state.horizon);
  horizon.addEventListener('change', () => { state.horizon = Number(horizon.value); render(); });

  const timeframe = el('timeframe');
  timeframe.innerHTML = TIMEFRAMES.map((t) => `<option value="${t.key}">${t.label}</option>`).join('');
  timeframe.addEventListener('change', () => { state.timeframe = timeframe.value; render(); });

  el('hide-unavailable').addEventListener('change', (event) => {
    state.hideUnavailable = event.target.checked;
    render();
  });

  el('min-minutes').addEventListener('input', (event) => {
    state.minMinutes = Number(event.target.value);
    el('min-minutes-value').textContent = event.target.value;
    render();
  });

  el('max-price').addEventListener('input', (event) => {
    state.maxPrice = Number(event.target.value) / 10;
    el('max-price-value').textContent = state.maxPrice.toFixed(1);
    render();
  });

  const shrinkK = el('shrink-k');
  shrinkK.value = String(state.shrinkK);
  el('shrink-k-value').textContent = String(state.shrinkK);
  shrinkK.addEventListener('input', (event) => {
    state.shrinkK = Number(event.target.value);
    el('shrink-k-value').textContent = event.target.value;
    render();
  });

  el('reset-weights').addEventListener('click', () => {
    state.weights[state.position] = { ...DEFAULT_WEIGHTS[state.position] };
    render();
  });
}

async function main() {
  try {
    state.payload = await loadJson('data/players.json');
  } catch (error) {
    renderBanner(el('status-banner'), null, error.message);
    return;
  }
  try {
    state.board = await loadJson('data/board.json');
    attachBoard(state.payload, state.board);
  } catch {
    state.board = null;
  }
  try {
    state.team = await loadJson('data/team.json');
  } catch {
    state.team = null;
  }
  renderBanner(el('status-banner'), state.payload, null);
  wireControls();
  render();
}

main();
