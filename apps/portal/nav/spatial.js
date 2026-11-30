// Spatial data of the SIWS yard pages: coordinate transforms and path geometry.
// Coordinates (docs/spatial-routing.md): ERP yard metres (x, y; location_geometry) ←→ WGS84 through the yard site
// (origin lat/lon and compass bearing of yard +x, local tangent plane, as ERP geometry.yard_to_geo) ←→ Web Mercator
// world pixels at the satellite zoom, which the SVG map draws in. Unity uses (x, 12, y) for the same yard metres.

const R = 6378137, RAD = Math.PI / 180;

export class Projection {
  constructor(site, zoom = 16) {
    this.site = site;
    this.scale = 256 * 2 ** zoom;
    this.metresPerPx = Math.cos(site.lat * RAD) * 2 * Math.PI * R / this.scale;
  }
  /** Yard metres → [lat, lon]. */
  geo(x, y) {
    const h = this.site.x_axis_bearing_deg * RAD;
    const east = x * Math.sin(h) - y * Math.cos(h), north = x * Math.cos(h) + y * Math.sin(h);
    return [this.site.lat + north / R / RAD, this.site.lon + east / (R * Math.cos(this.site.lat * RAD)) / RAD];
  }
  /** Yard metres → Mercator world pixels. */
  world(x, y) {
    const [lat, lon] = this.geo(x, y);
    return [(lon + 180) / 360 * this.scale, (1 - Math.asinh(Math.tan(lat * RAD)) / Math.PI) / 2 * this.scale];
  }
  /** Mercator world pixels → yard metres. */
  yard(px, py) {
    const h = this.site.x_axis_bearing_deg * RAD;
    const lon = px / this.scale * 360 - 180, lat = Math.atan(Math.sinh(Math.PI * (1 - 2 * py / this.scale))) / RAD;
    const north = (lat - this.site.lat) * RAD * R, east = (lon - this.site.lon) * RAD * R * Math.cos(this.site.lat * RAD);
    return [east * Math.sin(h) + north * Math.cos(h), -east * Math.cos(h) + north * Math.sin(h)];
  }
  /** Yard heading (deg from +x toward +y) → screen rotation (deg clockwise from screen +x) on the north-up map. */
  screenHeading(heading) {
    const a = this.world(0, 0), b = this.world(Math.cos(heading * RAD), Math.sin(heading * RAD));
    return Math.atan2(b[1] - a[1], b[0] - a[0]) / RAD;
  }
}

export const dist = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);

/** Cumulative lengths of a polyline: {at: [0, l1, l1+l2, …], total}. */
export function measure(path) {
  const at = [0];
  for (let i = 1; i < path.length; i++) at.push(at[i - 1] + dist(path[i - 1], path[i]));
  return {at, total: at[at.length - 1] || 0};
}

/** Point and heading (deg, yard) at a distance along a polyline (clamped). */
export function pointAt(path, distance, m = measure(path)) {
  if (path.length < 2) return {x: path[0]?.[0] ?? 0, y: path[0]?.[1] ?? 0, heading: 0, index: 0};
  const d = Math.max(0, Math.min(m.total, distance));
  let i = 1;
  while (i < path.length - 1 && m.at[i] < d) i++;
  const a = path[i - 1], b = path[i], span = m.at[i] - m.at[i - 1];
  const k = span ? (d - m.at[i - 1]) / span : 0;
  return {x: a[0] + (b[0] - a[0]) * k, y: a[1] + (b[1] - a[1]) * k, heading: (Math.atan2(b[1] - a[1], b[0] - a[0]) / RAD + 360) % 360, index: i - 1};
}

/** The part of a polyline between two distances. */
export function slice(path, from, to, m = measure(path)) {
  if (path.length < 2 || to <= from) return [];
  const a = pointAt(path, from, m), b = pointAt(path, to, m);
  const out = [[a.x, a.y]];
  for (let i = 1; i < path.length - 1; i++) if (m.at[i] > from && m.at[i] < to) out.push(path[i]);
  out.push([b.x, b.y]);
  return out;
}

/** Nearest point on a polyline: {distance along, offset from it}. */
export function locate(path, p, m = measure(path)) {
  let best = {along: 0, offset: Infinity};
  for (let i = 1; i < path.length; i++) {
    const a = path[i - 1], b = path[i], dx = b[0] - a[0], dy = b[1] - a[1], span = dx * dx + dy * dy;
    const t = span ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / span)) : 0;
    const offset = Math.hypot(p[0] - a[0] - dx * t, p[1] - a[1] - dy * t);
    if (offset < best.offset) best = {along: m.at[i - 1] + Math.sqrt(span) * t, offset};
  }
  return best;
}

/** Footprint corners (yard metres) of an ERP facility row (x, y, heading_deg, size_x_m, size_y_m). */
export function footprint(f) {
  const a = (f.heading_deg || 0) * RAD, c = Math.cos(a), s = Math.sin(a);
  return [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([u, v]) => {
    const dx = u * f.size_x_m / 2, dy = v * f.size_y_m / 2;
    return [f.x + dx * c - dy * s, f.y + dx * s + dy * c];
  });
}

/** Whether a yard point lies inside a convex polygon. */
export function inside(polygon, p) {
  let sign = 0;
  for (let i = 0; i < polygon.length; i++) {
    const a = polygon[i], b = polygon[(i + 1) % polygon.length];
    const cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]);
    if (cross !== 0) { if (sign && Math.sign(cross) !== sign) return false; sign = Math.sign(cross); }
  }
  return true;
}

/**
 * Greedy label placement without overlaps: items in priority order, each tries its candidate boxes (screen px)
 * and takes the first free one; returns the placed items with their box. Obstacles (markers) block too.
 */
export function placeLabels(items, obstacles = [], bounds = null) {
  const taken = obstacles.slice();
  const hit = b => taken.some(o => b.x0 < o.x1 && o.x0 < b.x1 && b.y0 < o.y1 && o.y0 < b.y1);
  const placed = [];
  for (const item of items) {
    for (const box of item.candidates) {
      if (bounds && (box.x0 < bounds.x0 || box.y0 < bounds.y0 || box.x1 > bounds.x1 || box.y1 > bounds.y1)) continue;
      if (hit(box)) continue;
      taken.push(box);
      placed.push({...item, box});
      break;
    }
  }
  return placed;
}
