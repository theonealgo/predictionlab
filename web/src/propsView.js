export function propsAvailabilityBadge(items = []) {
  const known = items.map(item => item?.count).filter(Number.isInteger);
  if (known.length) return `(${known.reduce((sum, value) => sum + value, 0)}${known.length < items.length ? '+' : ''} props)`;
  if (!items.length || items.some(item => !item || ['not_loaded', 'queued', 'building'].includes(item.status))) return 'Updating…';
  return 'N/A';
}

export function matchesPropSide(row, side = 'all') {
  if (side === 'all') return true;
  const selection = row.pick || row.recorded_side;
  if (selection) return String(selection).toUpperCase() === side;
  return (row.model_forecasts || []).some(forecast => String(forecast.side || '').toUpperCase() === side);
}

export function filterPropResults(items, { model = 'all', market = 'all', search = '', lineType = 'all', game = '', side = 'all' } = {}) {
  const query = search.trim().toLowerCase();
  return (items || []).filter((row) => {
    // "_saved" is the hub aggregate for graded picks with no model_id — not a real model_id on rows.
    const modelOk = model === 'all'
      || (model === '_saved' ? !row.model_id : row.model_id === model);
    return modelOk
      && (market === 'all' || row.prop_type === market)
      && (lineType === 'all' || row.line_type === lineType)
      && matchesPropSide(row, side)
      && (!game || row.game_id === game || String(row.event_id) === game || `${row.league}_${row.event_id}` === game)
      && (!query || String(row.player_name || '').toLowerCase().includes(query));
  });
}

export function modelPropCounts(rows) {
  const grouped = new Map();
  rows.forEach(row => {
    // A graded prop with no model id is not a model. It stays on the card list.
    if (!row.model_id) return;
    const key = `${row.league}:${row.model_id}:${row.prop_type}`;
    const result = grouped.get(key) || { league: row.league, model_id: row.model_id,
      model_name: row.model_name, prop_type: row.prop_type, recorded: 0,
      wins: 0, losses: 0, pushes: 0, pending: 0, voids: 0, unavailable: 0 };
    result.recorded += 1;
    const field = { Win: 'wins', Loss: 'losses', Push: 'pushes', Pending: 'pending', Void: 'voids', 'N/A': 'unavailable' }[row.result];
    if (field) result[field] += 1;
    grouped.set(key, result);
  });
  return [...grouped.values()].map(row => ({ ...row, decided: row.wins + row.losses,
    win_rate: row.wins + row.losses ? 100 * row.wins / (row.wins + row.losses) : null }))
    .sort((a, b) => `${a.league}:${a.prop_type}:${a.model_name}`.localeCompare(`${b.league}:${b.prop_type}:${b.model_name}`));
}

export function publishedPropCounts(rows) {
  const counts = new Map();
  (rows || []).forEach(row => {
    const grade = row.result === 'Win' || row.result === 'Loss' || row.result === 'Push'
      ? row.result
      : row.selection_result;
    const modelId = row.model_id || '';
    const propType = row.prop_type || 'unknown';
    const key = `${modelId}|${propType}`;
    const summary = counts.get(key) || {
      prop_type: propType,
      model_id: modelId,
      model_name: modelId ? (row.model_name || '') : '',
      wins: 0, losses: 0, pushes: 0, pending: 0,
    };
    const field = { Win: 'wins', Loss: 'losses', Push: 'pushes' }[grade];
    if (field) summary[field] += 1;
    else summary.pending += 1;
    counts.set(key, summary);
  });
  return [...counts.values()].sort((a, b) => (
    String(a.prop_type).localeCompare(String(b.prop_type))
    || String(a.model_name).localeCompare(String(b.model_name))
  )).map(summary => ({
    ...summary,
    decided: summary.wins + summary.losses,
    win_rate: summary.wins + summary.losses ? 100 * summary.wins / (summary.wins + summary.losses) : null,
  }));
}

export function propTypeCounts(rows) {
  const counts = new Map();
  rows.forEach(row => {
    const summary = counts.get(row.prop_type) || { prop_type: row.prop_type, recorded: 0, wins: 0, losses: 0, pushes: 0 };
    summary.recorded += 1;
    // Unassigned legacy grades must never become model results.
    if (row.model_id && row.result === 'Win') summary.wins += 1;
    if (row.model_id && row.result === 'Loss') summary.losses += 1;
    if (row.model_id && row.result === 'Push') summary.pushes += 1;
    counts.set(row.prop_type, summary);
  });
  return [...counts.values()].sort((a, b) => a.prop_type.localeCompare(b.prop_type)).map(summary => ({
    ...summary,
    win_rate: summary.wins + summary.losses ? 100 * summary.wins / (summary.wins + summary.losses) : null,
  }));
}

export function modelCounts(rows, models) {
  const list = rows || [];
  return (models || []).map(model => {
    const selected = list.filter(row => row.model_id === model.id);
    const grade = (row) => (
      row.result === 'Win' || row.result === 'Loss' || row.result === 'Push'
        ? row.result
        : row.selection_result
    );
    const wins = selected.filter(row => grade(row) === 'Win').length;
    const losses = selected.filter(row => grade(row) === 'Loss').length;
    const pushes = selected.filter(row => grade(row) === 'Push').length;
    // Items not loaded yet: keep the server total. A prop-type filter with no
    // rows is 0-0, not the unfiltered record.
    if (!list.length && (model.wins || model.losses || model.pushes)) {
      return { ...model, captured: (model.wins || 0) + (model.losses || 0) + (model.pushes || 0) };
    }
    return { ...model, captured: selected.length, wins, losses, pushes, decided: wins + losses,
      win_rate: wins + losses ? 100 * wins / (wins + losses) : null };
  });
}
