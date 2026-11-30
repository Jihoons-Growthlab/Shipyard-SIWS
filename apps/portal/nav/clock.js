// Simulation clock: the one time axis of the yard pages. Vehicles, the navigation session, the HUD and the
// timetable read `clock.minutes` (minutes after local midnight, Asia/Seoul) and never keep their own timers, so the
// same time always shows the same state. Live mode follows the wall clock; otherwise time advances by rate.

const DAY = 1440;

export function liveMinutes(timezone = 'Asia/Seoul', date = new Date()) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-GB', {timeZone: timezone, hour: '2-digit', minute: '2-digit',
    second: '2-digit', hourCycle: 'h23'}).formatToParts(date).map(p => [p.type, p.value]));
  return Number(parts.hour) * 60 + Number(parts.minute) + (Number(parts.second) + date.getMilliseconds() / 1000) / 60;
}

export const hhmm = (minutes, seconds = false) => {
  const total = Math.round(((minutes % DAY) + DAY) % DAY * (seconds ? 60 : 1));
  const m = seconds ? Math.floor(total / 60) : total;
  const text = String(Math.floor(m / 60) % 24).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0');
  return seconds ? text + ':' + String(total % 60).padStart(2, '0') : text;
};

export class SimulationClock {
  constructor(timezone = 'Asia/Seoul') {
    this.timezone = timezone;
    this.live = true;
    this.playing = true;
    this.rate = 1;
    this.minutes = liveMinutes(timezone);
    this.listeners = new Set();
  }

  /** Advances by a frame (dt seconds of wall time). */
  tick(dt) {
    if (!this.playing) return;
    this.minutes = this.live ? liveMinutes(this.timezone) : Math.min(DAY - 1e-6, this.minutes + dt * this.rate / 60);
    if (!this.live && this.minutes >= DAY - 1e-6) this.pause();
  }

  get state() { return {minutes: this.minutes, rate: this.rate, playing: this.playing, live: this.live}; }
  subscribe(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  emit() { for (const fn of this.listeners) fn(this.state); }

  play() { this.playing = true; this.emit(); }
  pause() { this.live = false; this.playing = false; this.emit(); }
  toggle() { this.playing ? this.pause() : this.play(); }
  setRate(rate) { this.rate = rate; if (rate !== 1) this.live = false; this.emit(); }
  seek(minutes) { this.live = false; this.minutes = Math.max(0, Math.min(DAY - 1e-6, minutes)); this.emit(); }
  goLive() { this.live = true; this.rate = 1; this.playing = true; this.minutes = liveMinutes(this.timezone); this.emit(); }
}
