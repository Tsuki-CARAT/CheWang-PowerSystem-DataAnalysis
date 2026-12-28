// The perimeter is a clock. Midnight is north, noon is south.
import { clock, fmt } from "./api.js";
const TAU = 2 * Math.PI;
function ringSize(w, h) {
  return [w * 0.505, h * 0.516, Math.min(w * 0.394, h * 0.745), h * 0.407];
}
export function ringHit(x, y, w, h, series) {
  if (!series?.length) return;
  const [cx, cy, a, b] = ringSize(w, h);
  const u = (x - cx) / a,
    v = (y - cy) / b;
  const r = Math.hypot(u, v);
  if (r < 0.973 || r > 1.112) return;
  const slot =
    1 + Math.floor((((Math.atan2(v, u) + TAU * 1.25) % TAU) / TAU) * 96);
  const load = series[slot - 1];
  if (load != null)
    return {
      x,
      y,
      slot,
      name: "全市负荷　" + clock(slot),
      readout: fmt(load) + " kW",
    };
}
export function dial(c, w, h, series, slot) {
  const [cx, cy, a, b] = ringSize(w, h);
  c.save();
  c.translate(cx, cy);
  const point = (i, r = 1) => [
    Math.sin((i * TAU) / 96) * a * r,
    -Math.cos((i * TAU) / 96) * b * r,
  ];
  for (const [r, color] of [
    [0.74, "#709de32e"],
    [0.966, "#85c1ed46"],
    [0.985, "#86bfed57"],
    [1, "#93c8fc78"],
    [1.102, "#85aee532"],
  ]) {
    c.beginPath();
    c.strokeStyle = color;
    c.lineWidth = r === 1 ? 1.3 : 0.85;
    c.ellipse(0, 0, a * r, b * r, 0, 0, TAU);
    c.stroke();
  }
  const peak = Math.max(1, ...series);
  const light = c.createLinearGradient(-a, 0, a, 0);
  light.addColorStop(0, "#ff7940");
  light.addColorStop(0.4, "#7093af");
  light.addColorStop(0.64, "#7093af");
  light.addColorStop(1, "#ffc367");
  const trace = new Path2D();
  for (let i = 0; i < 96; i++) {
    const v = series[i],
      f = (v || 0) / peak;
    const r = 1.009 + 0.079 * f;
    c.beginPath();
    c.moveTo(...point(i, 0.985));
    c.lineTo(...point(i, i % 4 ? 0.966 : 0.95));
    c.lineWidth = i % 4 ? 1 : 1.65;
    c.strokeStyle = i % 4 ? "#67a3d16e" : "#c6dffccc";
    c.stroke();
    if (v == null) continue;
    trace.lineTo(...point(i + 0.5, r));
    c.beginPath();
    c.moveTo(...point(i + 0.5, 1.011));
    c.lineTo(...point(i + 0.5, r));
    c.strokeStyle = f > 0.72 ? "#ff975b" : f > 0.42 ? "#ffc28e" : "#76a6ca";
    c.globalAlpha = 0.28 + f * 0.67;
    c.lineWidth = 4;
    c.stroke();
    c.globalAlpha = 1;
  }
  if (series.length === 96 && series.every((v) => v != null)) {
    trace.closePath();
    c.lineWidth = 1.3;
    c.strokeStyle = light;
    c.stroke(trace);
  }
  if (series.length) {
    c.font = "bold 13px Consolas";
    c.textAlign = "center";
    c.textBaseline = "middle";
    for (const i of [16, 32, 68, 76]) {
      const [x, y] = point(i, 1.17);
      c.fillStyle = "#b8cee5";
      c.fillText(clock(i + 1), x, y);
    }
    if (slot && series[slot - 1] != null) {
      const i = slot - 0.5;
      c.strokeStyle = "#fff5cc";
      c.lineWidth = 2;
      c.shadowColor = "#ff6725";
      c.shadowBlur = 8;
      c.beginPath();
      c.moveTo(...point(i, 0.94));
      c.lineTo(...point(i, 1.106));
      c.stroke();
      c.fillStyle = "#fff";
      c.beginPath();
      c.arc(...point(i, 1.093), 4, 0, TAU);
      c.fill();
    }
  }
  c.restore();
}

export function nightLand(c, atlas, project, scale) {
  c.save();
  c.lineJoin = "round";
  for (const off of [17, 14, 11, 8, 5, 2, 0]) {
    c.save();
    c.translate(0, off);
    project(c);
    const g = c.createLinearGradient(-5000, 4300, 2500, -5200);
    g.addColorStop(0, off ? "#153654" : "#1d3858");
    g.addColorStop(0.48, off ? "#0c2038" : "#122943");
    g.addColorStop(1, off ? "#234664" : "#30547a");
    c.fillStyle = g;
    c.lineWidth = (off === 0 ? 1.65 : off === 17 ? 1.7 : 1) / scale;
    c.strokeStyle =
      off === 0
        ? "#bde9fc"
        : off === 17
          ? "#64cfff"
          : off === 11
            ? "#538ab8"
            : "#254c73";
    if (off === 17 || off === 0) {
      c.shadowColor = off ? "#167fff" : "#48caff";
      c.shadowBlur = off ? 19 : 6;
    }
    c.fill(atlas.whole);
    c.stroke(atlas.whole);
    c.restore();
  }
  c.restore();
}
export function nightRoads(c, atlas, scale, zoom) {
  c.save();
  c.lineJoin = "round";
  c.lineCap = "round";
  for (const [k, color, width] of [
    ["local", zoom > 1.4 ? "#88c7f342" : "#8ebcef2c", 0.56],
    ["second", "#a3cef059", 0.64],
    ["major", "#9ddaff94", 0.87],
    ["freeway", "#ffd1a7c4", 1.12],
    ["suzhou", "#043064", 1.8],
    ["huangpu", "#02152f", 4.5],
    ["huangpu", "#52c4ff", 1.18],
  ]) {
    c.lineWidth = width / scale;
    c.strokeStyle = color;
    c.stroke(atlas[k]);
  }
  // Fine points of light at intervals on the primary road network.
  c.setLineDash([0.08 / scale, 7.3 / scale]);
  c.strokeStyle = "#ffe5ba";
  c.lineWidth = 1.55 / scale;
  c.stroke(atlas.freeway);
  c.restore();
}
export const nightPalette = [
  "#37aafa",
  "#32f0ec",
  "#fff398",
  "#ffb343",
  "#ff6719",
  "#ff3511",
];
export function pillar(c, x, y, width, height, color, t, on) {
  const b = width * 0.82;
  const left = x - b * 0.5;
  c.globalAlpha = on ? 0.95 : 0.095;
  c.fillStyle = color;
  c.fillRect(left, y - height, b, height);
  c.fillStyle = "rgba(38,10,23,.35)";
  c.fillRect(left, y - height, b * 0.32, height);
  c.fillStyle = "rgba(255,255,238,.32)";
  c.fillRect(left + b * 0.71, y - height, b * 0.22, height);
  if (t > 0.65) {
    c.fillStyle = "#ffcc48";
    c.fillRect(left, y - height, b, Math.min(4, height * 0.1));
  }
  c.fillStyle = t > 0.48 ? "#fff2b5" : "#c3ffff";
  c.fillRect(left, y - height, b, 1.05);
}
export function peakLeader(c, peak, expanded) {
  const x = peak.x,
    y = peak.y - peak.height;
  const sx = expanded ? 214 : 178,
    sy = expanded ? 151 : 125;
  if (x < sx + 30 || y < 72) return;
  c.save();
  c.beginPath();
  c.moveTo(sx, sy);
  c.lineTo(Math.min(x - 38, sx + 85), sy);
  c.lineTo(x, y - 22);
  c.lineTo(x, y);
  c.lineWidth = 3;
  c.strokeStyle = "#0716269c";
  c.stroke();
  c.lineWidth = 1.35;
  c.strokeStyle = "#ffd494";
  c.stroke();
  c.fillStyle = "#ffe5bc";
  c.fillRect(sx - 2, sy - 2, 5, 5);
  c.shadowColor = "#ff5608";
  c.shadowBlur = 11;
  c.beginPath();
  c.arc(x, y, 8, 0, TAU);
  c.lineWidth = 1.7;
  c.strokeStyle = "#fff4cd";
  c.stroke();
  c.beginPath();
  c.arc(x, y, 3, 0, TAU);
  c.fill();
  c.restore();
}
