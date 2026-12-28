const state = {
  range: 'today', site: 'all', economicsMode: 'revenue', updatedAt: null,
  data: null,
};

const mockData = {
  kpi: { onlineVehicles: 1286, totalVehicles: 1538, dispatchablePower: 18.6, availableSoc: 67, bidirectionalEnergy: 42.8, energyDelta: 12.4, revenue: 18640, carbonReduction: 13.7 },
  power: { labels: ['00:00','02:00','04:00','06:00','08:00','10:00','12:00','14:00','16:00','18:00','20:00','22:00'], discharge: [2.3,1.4,1.1,2.7,5.4,7.8,6.1,8.6,7.2,5.3,4.1,3.2], charge: [9.6,8.2,7.9,8.8,5.9,4.2,6.8,3.4,4.8,7.2,9.1,10.2], baseline: [7.1,6.2,5.8,7.3,8.4,9.2,8.8,9.6,9.1,8.4,7.9,7.4] },
  fleet: [{ label: '充电中', value: 402, color: '#6692ff' }, { label: '放电中', value: 286, color: '#34d9f4' }, { label: '待机', value: 518, color: '#b9ef78' }, { label: '离线', value: 80, color: '#516775' }],
  sites: [
    { name: '东区·临港站', region: 'east', vehicles: 326, power: 4.8, capacity: 6.2, soc: 71, state: '运行中' },
    { name: '东区·张江站', region: 'east', vehicles: 288, power: 3.7, capacity: 4.8, soc: 64, state: '运行中' },
    { name: '西区·虹桥站', region: 'west', vehicles: 247, power: 2.9, capacity: 3.6, soc: 59, state: '运行中' },
    { name: '北区·嘉定站', region: 'north', vehicles: 219, power: 2.4, capacity: 3.1, soc: 66, state: '需关注' },
    { name: '北区·宝山站', region: 'north', vehicles: 206, power: 2.1, capacity: 2.9, soc: 68, state: '运行中' },
  ],
  alerts: [
    { severity: 'critical', title: '嘉定站 · 充电桩离线', meta: 'CHG-0412 · 4 分钟前' },
    { severity: 'warning', title: '张江站 · SOC 低于阈值', meta: 'V2G-0817 · 12 分钟前' },
    { severity: 'warning', title: '临港站 · 调度响应延迟', meta: 'DISPATCH-003 · 21 分钟前' },
  ],
  economics: { labels: ['00:00','04:00','08:00','12:00','16:00','20:00'], revenue: [210, 380, 760, 920, 830, 610], carbon: [0.8, 1.5, 3.4, 4.2, 3.8, 2.9] },
};

function money(v) { return `¥${Number(v).toLocaleString('zh-CN')}`; }
function setText(id, value) { document.getElementById(id).textContent = value; }
function showToast(text) { const el = document.getElementById('toast'); el.textContent = text; el.classList.add('show'); clearTimeout(showToast.timer); showToast.timer = setTimeout(() => el.classList.remove('show'), 2400); }

function buildLineChart(targetId, chart, series, colors, suffix = '') {
  const el = document.getElementById(targetId), w = 900, h = 245, p = { l: 38, r: 12, t: 14, b: 28 };
  const values = series.flatMap(s => s.values), max = Math.max(...values) * 1.18, min = Math.min(0, ...values), x = i => p.l + i * ((w - p.l - p.r) / (chart.labels.length - 1)), y = v => p.t + (h - p.t - p.b) * (1 - (v - min) / (max - min));
  const points = values => values.map((v, i) => `${x(i)},${y(v)}`).join(' ');
  const grid = [0, .25, .5, .75, 1].map(frac => { const yy = p.t + (h-p.t-p.b)*frac; return `<line class="grid" x1="${p.l}" x2="${w-p.r}" y1="${yy}" y2="${yy}"/><text x="0" y="${yy+4}">${(max*(1-frac)).toFixed(1)}${suffix}</text>`; }).join('');
  const labels = chart.labels.map((label, i) => `<text x="${x(i)}" y="${h-5}" text-anchor="middle">${label}</text>`).join('');
  const lines = series.map((s, idx) => { const area = `${p.l},${h-p.b} ${points(s.values)} ${x(s.values.length-1)},${h-p.b}`; return `<polygon class="area" fill="${colors[idx]}" points="${area}"/><polyline class="line" stroke="${colors[idx]}" points="${points(s.values)}"/>`; }).join('');
  el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${grid}<line class="axis" x1="${p.l}" x2="${w-p.r}" y1="${h-p.b}" y2="${h-p.b}"/>${lines}${labels}</svg>`;
}

function renderDonut(items) {
  const total = items.reduce((a, b) => a + b.value, 0), radius = 52, circumference = 2 * Math.PI * radius; let offset = 0;
  const arcs = items.map(item => { const dash = circumference * item.value / total; const arc = `<circle cx="77" cy="77" r="${radius}" fill="none" stroke="${item.color}" stroke-width="18" stroke-dasharray="${dash} ${circumference-dash}" stroke-dashoffset="${-offset}"/>`; offset += dash; return arc; }).join('');
  document.getElementById('fleetDonut').innerHTML = `<div class="donut"><svg viewBox="0 0 154 154"><circle cx="77" cy="77" r="${radius}" fill="none" stroke="rgba(255,255,255,.07)" stroke-width="18"/>${arcs}</svg><div class="center"><strong>${total.toLocaleString()}</strong><span>接入车辆</span></div></div>`;
  document.getElementById('fleetLegend').innerHTML = items.map(item => `<div><span><i style="background:${item.color}"></i>${item.label}</span><b>${item.value}</b></div>`).join('');
}

function render() {
  const d = state.data;
  const k = d.kpi; setText('onlineVehicles', k.onlineVehicles.toLocaleString()); setText('onlineRate', `${(k.onlineVehicles/k.totalVehicles*100).toFixed(1)}%`); setText('dispatchablePower', `${k.dispatchablePower.toFixed(1)} MW`); setText('availableSoc', `${k.availableSoc}%`); setText('bidirectionalEnergy', `${k.bidirectionalEnergy.toFixed(1)} MWh`); setText('energyDelta', `+${k.energyDelta}%`); setText('revenue', money(k.revenue)); setText('carbonReduction', `${k.carbonReduction.toFixed(1)} tCO₂e`);
  buildLineChart('powerChart', d.power, [{ values: d.power.discharge }, { values: d.power.charge }, { values: d.power.baseline }], ['#34d9f4','#b9ef78','#6692ff'], ' MW');
  renderDonut(d.fleet);
  const sites = state.site === 'all' ? d.sites : d.sites.filter(s => s.region === state.site); document.getElementById('siteTableBody').innerHTML = sites.map(s => `<tr><td>${s.name}</td><td>${s.vehicles}</td><td>${s.power.toFixed(1)} MW</td><td>${s.capacity.toFixed(1)} MW</td><td>${s.soc}%</td><td><span class="site-state ${s.state==='运行中'?'good':'warn'}">${s.state}</span></td></tr>`).join('');
  document.getElementById('alertCount').textContent = d.alerts.length; document.getElementById('alertList').innerHTML = d.alerts.map(a => `<div class="alert-item ${a.severity==='critical'?'critical':''}"><div class="alert-title"><strong>${a.title}</strong><span>${a.severity==='critical'?'严重':'提醒'}</span></div><div class="alert-meta">${a.meta}</div></div>`).join('');
  const econSeries = state.economicsMode === 'revenue' ? [d.economics.revenue] : [d.economics.carbon]; buildLineChart('economicsChart', d.economics, [{ values: econSeries[0] }], [state.economicsMode === 'revenue' ? '#ffc56b' : '#b9ef78'], state.economicsMode === 'revenue' ? ' ¥' : ' t');
  state.updatedAt = new Date(); setText('lastUpdated', `更新于 ${state.updatedAt.toLocaleTimeString('zh-CN', {hour:'2-digit', minute:'2-digit', second:'2-digit'})}`);
}

function bindEvents() {
  document.getElementById('rangeSelect').addEventListener('change', e => { state.range = e.target.value; showToast(`已切换统计周期：${e.target.options[e.target.selectedIndex].text}`); render(); });
  document.getElementById('siteSelect').addEventListener('change', e => { state.site = e.target.value; render(); });
  document.getElementById('refreshBtn').addEventListener('click', () => { showToast('已拉取最新车队遥测数据'); render(); });
  document.getElementById('ackAllBtn').addEventListener('click', () => { state.data.alerts = []; render(); showToast('告警已全部标记为已读'); });
  document.getElementById('fleetDetailBtn').addEventListener('click', () => showToast('车队详情接口待接入 /api/v1/fleet/vehicles'));
  document.querySelectorAll('#economicsToggle button').forEach(btn => btn.addEventListener('click', () => { document.querySelectorAll('#economicsToggle button').forEach(b => b.classList.remove('active')); btn.classList.add('active'); state.economicsMode = btn.dataset.mode; render(); }));
}

state.data = structuredClone(mockData); bindEvents(); render();
