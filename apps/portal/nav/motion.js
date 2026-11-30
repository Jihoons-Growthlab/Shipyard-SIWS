// Motion system of the SIWS navigation pages: one set of durations and easings (mirrored as CSS custom properties
// in shuttle.html), a frame ticker shared by everything that animates, tweens and frame-rate independent smoothing.
// Reduced motion (OS setting) shortens transitions to nothing and stops decorative loops; state still updates.

export const DURATION = {fast: 160, base: 260, slow: 420, camera: 900, reveal: 1100};
export const EASE = {
  out: t => 1 - (1 - t) ** 3,
  inOut: t => (t < .5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2),
  outBack: t => 1 + 2.2 * (t - 1) ** 3 + 1.2 * (t - 1) ** 2,
};

const query = typeof matchMedia === 'function' ? matchMedia('(prefers-reduced-motion: reduce)') : null;
export const reducedMotion = () => !!query?.matches;

// One requestAnimationFrame loop for the page: callbacks get (now ms, dt s). It stops when nothing listens or the
// tab is hidden (no work in background tabs) and resumes on the next add or when the tab shows again.
const listeners = new Set();
let frame = 0, last = 0;
function loop(now) {
  frame = 0;
  const dt = Math.min(.1, last ? (now - last) / 1000 : 0);
  last = now;
  for (const fn of [...listeners]) fn(now, dt);
  if (listeners.size && !document.hidden) frame = requestAnimationFrame(loop);
}
function wake() { if (!frame && listeners.size && !document.hidden) { last = 0; frame = requestAnimationFrame(loop); } }
if (typeof document !== 'undefined') document.addEventListener('visibilitychange', wake);
export function onFrame(fn) { listeners.add(fn); wake(); return () => listeners.delete(fn); }

/** Animates 0→1 over `duration` ms; returns a cancel function. Reduced motion jumps to the end. */
export function tween(duration, step, ease = EASE.out, done) {
  if (reducedMotion() || duration <= 0) { step(1); done?.(); return () => {}; }
  const start = performance.now();
  let stop = null;
  stop = onFrame(now => {
    const t = Math.min(1, (now - start) / duration);
    step(ease(t));
    if (t >= 1) { stop(); done?.(); }
  });
  return stop;
}

/** Frame-rate independent approach of `current` to `target` (half-life in seconds). */
export function damp(current, target, halfLife, dt) {
  return halfLife <= 0 ? target : target + (current - target) * 2 ** (-dt / halfLife);
}

/** Same for angles in degrees, along the shorter way round. */
export function dampAngle(current, target, halfLife, dt) {
  const delta = ((target - current + 540) % 360) - 180;
  return (current + delta - delta * 2 ** (-dt / Math.max(1e-6, halfLife)) + 360) % 360;
}
