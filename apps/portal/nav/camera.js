// Map camera of the SVG yard map. World content lives in local Mercator pixels (see spatial.js) under one <g>
// transform; screen-space markers and labels are projected each frame with toScreen(). Modes: overview (whole
// yard), route (fit the route), follow (damped tracking of a moving target), free (the user's own pan/zoom/pinch,
// which any manual gesture switches to). Fly-to eases centre and zoom (zoom in log space) and can be interrupted.

import {tween, damp, DURATION, EASE, onFrame} from './motion.js';

const MIN_Z = .05, MAX_Z = 12;

export class MapCamera {
  /** worlds: <g> groups in world coordinates; layers: their <svg> elements, panned by the compositor between re-bakes. */
  constructor(svg, worlds, layers = []) {
    this.svg = svg;
    this.worlds = [].concat(worlds);
    this.layers = [].concat(layers);
    this.baked = null;
    this.cx = 0; this.cy = 0; this.z = 1;
    this.mode = 'overview';
    this.listeners = new Set();
    this.cancelFly = null;
    this.followTarget = null;
    this.padding = {top: 0, right: 0, bottom: 0, left: 0};
    this.bindGestures();
    this.stopFollow = onFrame((now, dt) => this.followStep(dt));
  }

  get width() { return this.svg.clientWidth || 1; }
  get height() { return this.svg.clientHeight || 1; }
  /** Screen centre of the free area (padding for overlaid panels): where targets of fit/fly/follow land. */
  get focus() {
    const p = this.padding;
    return [p.left + (this.width - p.left - p.right) / 2, p.top + (this.height - p.top - p.bottom) / 2];
  }
  get centre() { return [this.width / 2, this.height / 2]; }

  // The projection itself ignores padding: (cx, cy) is at the middle of the canvas. Padding only moves targets.
  toScreen([wx, wy]) { const [fx, fy] = this.centre; return [fx + (wx - this.cx) * this.z, fy + (wy - this.cy) * this.z]; }
  toWorld([sx, sy]) { const [fx, fy] = this.centre; return [this.cx + (sx - fx) / this.z, this.cy + (sy - fy) / this.z]; }
  /** Camera centre that puts world point p at the focus of the free area at zoom z. */
  centreFor([px, py], z = this.z) {
    const [fx, fy] = this.focus, [mx, my] = this.centre;
    return [px - (fx - mx) / z, py - (fy - my) / z];
  }

  // Zoom is baked into the world group (crisp, non-scaling strokes); pans at the same zoom only translate the layer
  // element, which the compositor moves without repainting the satellite photo and footprints. Re-bake on zoom,
  // resize or a long drift.
  apply() {
    const [fx, fy] = this.centre, b = this.baked;
    const dx = b ? (b.cx - this.cx) * this.z : 0, dy = b ? (b.cy - this.cy) * this.z : 0;
    if (!this.layers.length || !b || b.z !== this.z || b.w !== this.width || b.h !== this.height || Math.hypot(dx, dy) > 900) {
      const matrix = `matrix(${this.z} 0 0 ${this.z} ${fx - this.cx * this.z} ${fy - this.cy * this.z})`;
      for (const world of this.worlds) world.setAttribute('transform', matrix);
      for (const layer of this.layers) layer.style.transform = '';
      this.baked = {cx: this.cx, cy: this.cy, z: this.z, w: this.width, h: this.height};
    } else {
      const shift = `translate3d(${dx.toFixed(2)}px, ${dy.toFixed(2)}px, 0)`;
      for (const layer of this.layers) layer.style.transform = shift;
    }
    for (const fn of this.listeners) fn(this);
  }
  onChange(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }

  setMode(mode) {
    if (this.mode === mode) return;
    this.mode = mode;
    if (mode !== 'follow') this.followTarget = null;
    this.svg.dataset.camera = mode;
    this.svg.dispatchEvent(new CustomEvent('camera-mode', {detail: mode}));
  }

  /** View {cx, cy, z} that shows world bounds inside the free area with a margin (px). */
  fitView(bounds, margin = 40, maxZ = 3) {
    const p = this.padding;
    const w = Math.max(40, this.width - p.left - p.right - 2 * margin), h = Math.max(40, this.height - p.top - p.bottom - 2 * margin);
    const z = Math.max(MIN_Z, Math.min(maxZ, w / Math.max(1, bounds.x1 - bounds.x0), h / Math.max(1, bounds.y1 - bounds.y0)));
    const [cx, cy] = this.centreFor([(bounds.x0 + bounds.x1) / 2, (bounds.y0 + bounds.y1) / 2], z);
    return {cx, cy, z};
  }

  jump(view) { this.cancel(); Object.assign(this, view); this.apply(); }

  flyTo(view, duration = DURATION.camera) {
    this.cancel();
    const from = {cx: this.cx, cy: this.cy, z: this.z};
    const lz0 = Math.log(from.z), lz1 = Math.log(Math.max(MIN_Z, Math.min(MAX_Z, view.z ?? from.z)));
    this.cancelFly = tween(duration, t => {
      this.cx = from.cx + ((view.cx ?? from.cx) - from.cx) * t;
      this.cy = from.cy + ((view.cy ?? from.cy) - from.cy) * t;
      this.z = Math.exp(lz0 + (lz1 - lz0) * t);
      this.apply();
    }, EASE.inOut, () => { this.cancelFly = null; });
  }

  cancel() { this.cancelFly?.(); this.cancelFly = null; }

  /** Track a world point (function returning [wx, wy] or null) with critically damped motion. */
  follow(target, z = null) {
    this.cancel();
    this.followTarget = target;
    this.followZoom = z;
    this.setMode('follow');
  }

  followStep(dt) {
    if (this.mode !== 'follow' || !this.followTarget || this.cancelFly) return;
    const target = this.followTarget();
    if (!target) return;
    if (this.followZoom && this.z !== this.followZoom) {
      // Ease the zoom, then hold it exactly: a constant zoom lets the follow pan run on the compositor.
      const lz = damp(Math.log(this.z), Math.log(this.followZoom), .5, dt);
      this.z = Math.abs(lz - Math.log(this.followZoom)) < .002 ? this.followZoom : Math.exp(lz);
    }
    const p = this.centreFor(target);
    const far = Math.hypot(p[0] - this.cx, p[1] - this.cy) * this.z > Math.max(this.width, this.height) * 1.5;
    this.cx = far ? p[0] : damp(this.cx, p[0], .25, dt);
    this.cy = far ? p[1] : damp(this.cy, p[1], .25, dt);
    this.apply();
  }

  zoomAt(factor, screen = this.focus) {
    const before = this.toWorld(screen);
    this.z = Math.max(MIN_Z, Math.min(MAX_Z, this.z * factor));
    const after = this.toWorld(screen);
    this.cx += before[0] - after[0];
    this.cy += before[1] - after[1];
    this.apply();
  }

  /** Manual gestures: drag pans, wheel and pinch zoom at the pointer; any of them switches to free mode. */
  bindGestures() {
    const pointers = new Map();
    let last = null, pinch = null, moved = 0;
    const local = e => { const r = this.svg.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    const manual = () => { this.cancel(); this.setMode('free'); };
    this.svg.addEventListener('pointerdown', e => {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      pointers.set(e.pointerId, local(e));
      last = local(e); moved = 0; pinch = null;
    });
    this.svg.addEventListener('pointermove', e => {
      if (!pointers.has(e.pointerId)) return;
      const p = local(e);
      pointers.set(e.pointerId, p);
      if (pointers.size === 2) {
        const [a, b] = [...pointers.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        if (pinch) { manual(); this.zoomAt(d / pinch, [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]); }
        pinch = d;
        return;
      }
      const dx = p[0] - last[0], dy = p[1] - last[1];
      moved += Math.abs(dx) + Math.abs(dy);
      if (moved > 4) {
        if (!this.svg.hasPointerCapture(e.pointerId)) this.svg.setPointerCapture(e.pointerId);
        manual();
        this.cx -= dx / this.z; this.cy -= dy / this.z;
        this.apply();
        this.svg.classList.add('dragging');
      }
      last = p;
    });
    const up = e => {
      pointers.delete(e.pointerId);
      if (!pointers.size) { pinch = null; this.svg.classList.remove('dragging'); }
      if (moved > 4) this.dragEnded = performance.now();
    };
    this.svg.addEventListener('pointerup', up);
    this.svg.addEventListener('pointercancel', up);
    this.svg.addEventListener('wheel', e => {
      e.preventDefault();
      manual();
      this.zoomAt(Math.exp(-e.deltaY * .0015), local(e));
    }, {passive: false});
  }

  /** True right after a drag ended: the click the browser fires next is not a selection. */
  wasDrag() { return performance.now() - (this.dragEnded ?? -1e9) < 250; }

  dispose() { this.cancel(); this.stopFollow(); this.listeners.clear(); }
}
