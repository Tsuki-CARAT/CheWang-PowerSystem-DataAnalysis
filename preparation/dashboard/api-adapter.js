/*
 * Canonical API adapter for p1p4.js.
 * The prototype currently runs with local mock values. Replace the mock provider
 * with these functions when FastAPI is available. Every response is an envelope
 * { data, meta }, and meta.placeholder must be surfaced in the UI.
 */
const API_BASE = '/api/v1';

async function apiGet(path, params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== undefined && value !== null && value !== ''));
  const response = await fetch(`${API_BASE}${path}${query.size ? `?${query}` : ''}`, { headers: { Accept: 'application/json' } });
  if (!response.ok) throw new Error(`API ${response.status}: ${path}`);
  return response.json();
}

function unwrap(envelope) {
  return envelope?.data ?? envelope;
}

export async function loadOverview(dt = '2026-09-07') {
  const [meta, kpi] = await Promise.all([
    apiGet('/meta/overview', { dt }),
    apiGet('/kpi', { dt, slot: 0, mode: 'history' }),
  ]);
  return { meta: unwrap(meta), kpi: unwrap(kpi), provenance: [meta.meta, kpi.meta] };
}

export async function loadHeatmap({ dt = '2026-09-07', slot = 0, metric = 'charge_load', mode = 'grid', source = 'history', bbox } = {}) {
  const response = await apiGet('/heatmap', { dt, slot, metric, mode, source, bbox });
  return { ...unwrap(response), provenance: response.meta };
}

export async function loadGrid(gridId, { dt = '2026-09-07', slot = 0 } = {}) {
  const response = await apiGet(`/grids/${encodeURIComponent(gridId)}`, { dt, slot });
  return { ...unwrap(response), provenance: response.meta };
}

export async function loadRankings({ dt = '2026-09-07', district, metric = 'energy_kwh' } = {}) {
  const [districts, streets, gaps] = await Promise.all([
    apiGet('/rankings/districts', { dt, metric, limit: 16 }),
    apiGet('/rankings/streets', { dt, district, metric, limit: 10 }),
    apiGet('/supply-demand/gaps', { dt, limit: 50 }),
  ]);
  return { districts: unwrap(districts).items ?? [], streets: unwrap(streets).items ?? [], gaps: unwrap(gaps).items ?? [], provenance: [districts.meta, streets.meta, gaps.meta] };
}

export async function loadTimeseries({ dt = '2026-09-07', scope = 'city', id, metrics = 'charge_load,veh' } = {}) {
  const response = await apiGet('/timeseries', { dt, scope, id, metrics });
  return { ...unwrap(response), provenance: response.meta };
}

export async function loadRealtime(gridId) {
  const response = await apiGet('/realtime/current', { grid_id: gridId });
  const data = unwrap(response);
  return { ...data, provenance: response.meta, stale: response.meta?.status === 'stale' };
}

export async function loadForecast({ dt = '2026-09-07', scope = 'city', id, horizon = 1 } = {}) {
  const response = await apiGet('/forecast/series', { dt, scope, id, horizon });
  const data = unwrap(response);
  return { ...data, provenance: response.meta, placeholder: Boolean(response.meta?.placeholder) };
}

export const canonicalFieldMap = {
  overview: { gridCount: 'meta.grid_count', pileGridCount: 'meta.pile_grid_count', stationCount: 'meta.station_count', pileCount: 'meta.pile_count' },
  kpi: { energyKwh: 'data.energy_kwh', avgLoadKw: 'data.avg_load_kw', peakLoadRatio: 'data.peak_load_ratio', peakSlot: 'data.peak_slot' },
  heatmap: { id: 'data.points[].id', lon: 'data.points[].lon', lat: 'data.points[].lat', value: 'data.points[].value', missing: 'data.points[].missing' },
  realtime: { windowStart: 'data.window_start', windowEnd: 'data.window_end', lastUpdate: 'data.last_update', realtime: 'data.realtime', offline: 'data.offline', delta: 'data.delta', alerts: 'data.alerts' },
  forecast: { points: 'data.points[]', metrics: 'data.metrics', baseline: 'data.baseline', alerts: 'data.alerts' },
};
