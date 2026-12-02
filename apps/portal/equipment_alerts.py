"""Equipment alert centre: rules over the equipment measurements in InfluxDB, the alert lifecycle and its portal routes.

The detector reads the same `equipment` bucket the equipment monitor shows (apps/portal/equipment_feed.py) with one Flux
query per cycle, whatever the number of assets, so a real sensor writing the same measurement is checked by the same
rules. Four rules (RULES):

- overload  정격하중 초과   load above the rating: the ERP load chart at the present hook radius (crane_load_charts,
                            crane_kinematics), else the equipment rating (equipment_specs.capacity_t). Unrated equipment
                            is listed as not evaluated, never guessed.
- slew      비정상 선회     slew rate above SLEW_LIMIT_DEG_S, or any slew while the crane is under maintenance (정비).
- speed     비정상 속도     speed above the limit of its ERP equipment type (SPEED_LIMITS_KMH, else KIND_SPEED_KMH), or
                            travel while under maintenance.
- signal    신호 끊김       an asset silent for SIGNAL_GAP_S while other assets keep reporting; the whole feed silent
                            while collection is on is one alert on the feed itself.

Alerts are stored in a local SQLite file (SIWS_ALERTS_DB, default apps/portal/equipment-alerts.sqlite3, not in Git) with
one active alert per asset and rule. A non-conformance report is drafted from an alert and created with the existing ERP
API (POST /api/ncrs) under the caller's session; the alert keeps the NCR number.

Drills (관리자 이상 주입 훈련) alter the simulated samples of one asset for a short time before they are written, so the
whole path (InfluxDB → detector → alert → NCR draft) can be exercised; alerts raised during a drill are marked as such.

Portal wiring (apps/portal/portal.py, see docs/handoffs/equipment-alerts.md):
    ALERTS = equipment_alerts.install(EQUIPMENT_FEED, ERP_URL)      # once, before the collector starts
    if equipment_alerts.handle_get(self, ALERTS): return            # do_GET, after the host check
    if equipment_alerts.handle_post(self, ALERTS): return           # do_POST, after the origin check
    threading.Thread(target=ALERTS.run, args=(stop_collector,), daemon=True).start()   # __main__
"""
import http.client
import json
import logging
import math
import os
import re
import sqlite3
import time
from bisect import bisect_left, bisect_right
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from equipment_feed import DEMO_IDS

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))

# ------------------------------------------------------------------ rules and limits

INTERVAL_S = 5               # detector cycle
LOOKBACK_S = 120             # first cycle (and after a pause) reads this far back
ROSTER_S = 600               # an asset is expected to keep reporting for this long after its last sample
SIGNAL_GAP_S = 10            # the feed writes once a second: ten missed samples are a lost signal
SIGNAL_CRITICAL_S = 60
CONFIRM = 2                  # consecutive violating samples before an alert opens (one noisy sample is not an alert)
CLEAR_S = 15                 # compliant samples for this long after the last violation resolve an alert
REOPEN_S = 60                # a violation this soon after the alert resolved reopens it instead of a new alert
                             # (as does a repeat inside the same ERP crane assignment: one alert per job, n occurrences)
MAX_DT_S = 5                 # rates are computed only between samples at most this far apart
LOAD_RESOLUTION_T = 1.0      # the feed stores loads in whole tonnes; half of it is the rounding margin
SLEW_LIMIT_DEG_S = 6.0       # ≈ 1 rpm, the upper end of jib crane slewing speeds
MAINTENANCE_STATES = {'정비'}
SPEED_LIMITS_KMH = {'지브 크레인': 3.6, '골리앗 크레인': 5.0, '갠트리 크레인': 5.0, '트랜스포터': 10.0, '지게차': 15.0}
KIND_SPEED_KMH = {'crane': 5.0, 'heavy': 10.0, 'vehicle': 30.0}
FEED_ID = 'FEED'             # asset id of the alert for the whole feed going silent

RULES = {
    'overload': {'label': '정격하중 초과', 'unit': 't',
                 'basis': 'ERP 정격하중표의 현재 작업 반경 정격(붐 제원으로 반경 계산), 표가 없으면 장비 정격. '
                          f'하중은 1 t 단위 저장이라 {LOAD_RESOLUTION_T / 2:g} t 반올림 여유를 둔다. 110 % 이상은 위험.'},
    'slew': {'label': '비정상 선회', 'unit': '°/s',
             'basis': f'선회 속도 {SLEW_LIMIT_DEG_S:g}°/s(약 1 rpm) 초과, 또는 정비 중 선회. 1.5배 이상은 위험.'},
    'speed': {'label': '비정상 속도', 'unit': 'km/h',
              'basis': 'ERP 장비 유형별 제한(지브 3.6 · 골리앗·갠트리 5 · 트랜스포터 10 · 지게차 15 km/h, '
                       '미등록은 크레인 5 · 중장비 10 · 차량 30 km/h) 초과, 또는 정비 중 이동. 1.25배 이상은 위험.'},
    'signal': {'label': '신호 끊김', 'unit': '초',
               'basis': f'다른 장비가 수신되는 동안 {SIGNAL_GAP_S}초 이상 표본이 없음(1초 주기). '
                        f'{SIGNAL_CRITICAL_S}초 이상은 위험. 수집 중인데 전체 수신이 멈추면 피드 알림 하나로 표시.'},
}
SEVERITY_RANK = {'warning': 1, 'critical': 2}
NCR_DISPOSITIONS = ['재작업', '수리', '현상 사용', '폐기']
REFERENCE_ROUTES = ('equipment', 'equipment_specs', 'crane_kinematics', 'crane_load_charts', 'crane_assignments')
REFERENCE_TTL_S = 300
REFERENCE_RETRY_S = 30
DRILL_SECONDS = (10, 120, 40)  # min, max, default


def parse_time(value):
    """InfluxDB RFC 3339 time ('…Z', optional fraction up to nanoseconds) → epoch seconds."""
    value = re.sub(r'(\.\d{1,6})\d*', r'\1', value.replace('Z', '+00:00'))
    head, dot, rest = value.partition('.')
    if dot:   # Python 3.9 accepts only 3- or 6-digit fractions
        digits = re.match(r'\d*', rest).group(0)
        value = f'{head}.{digits.ljust(6, "0")}{rest[len(digits):]}'
    return datetime.fromisoformat(value).timestamp()


def iso(epoch):
    return None if epoch is None else datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def kst(epoch):
    return datetime.fromtimestamp(epoch, KST).strftime('%Y-%m-%d %H:%M:%S')


def fmt(value, digits=1):
    return f'{value:.{digits}f}'.rstrip('0').rstrip('.') if isinstance(value, float) else str(value)


# ------------------------------------------------------------------ ERP reference data (ratings, types, crane work)

class Reference:
    """ERP equipment data the rules need, read with a signed-in user's session (the portal holds no ERP account).

    Routes the session may not read stay empty and are reported as missing; nothing is filled in from guesses."""

    def __init__(self):
        self._lock = Lock()
        self.loaded_at = None
        self.missing = []
        self.names, self.specs, self.kinematics, self.charts, self.assignments = {}, {}, {}, {}, {}

    def load(self, rows, missing=(), now=None):
        names = {r['id']: r.get('name') or r['id'] for r in rows.get('equipment') or []}
        specs = {r['equipment']: r for r in rows.get('equipment_specs') or []}
        kinematics = {r['equipment']: r for r in rows.get('crane_kinematics') or []}
        charts = {}
        for r in rows.get('crane_load_charts') or []:
            charts.setdefault(r['equipment'], []).append((float(r['radius_m']), float(r['capacity_t'])))
        assignments = {}
        for r in rows.get('crane_assignments') or []:
            try:
                start = datetime.fromisoformat(str(r['work_day'])[:10]).replace(tzinfo=KST) + timedelta(hours=int(r['start_hour']))
                end = start + timedelta(hours=max(1, int(r['hours'])))
            except (KeyError, TypeError, ValueError):
                continue
            assignments.setdefault(r['equipment'], []).append((start.timestamp(), end.timestamp(), r))
        for jobs in assignments.values():
            jobs.sort(key=lambda job: job[0])
        with self._lock:
            self.names, self.specs, self.kinematics = names, specs, kinematics
            self.charts = {key: sorted(points) for key, points in charts.items()}
            self.assignments = assignments
            self.missing = sorted(missing)
            self.loaded_at = time.time() if now is None else now

    def name(self, asset_id):
        return self.names.get(asset_id, asset_id)

    def equipment_type(self, asset_id):
        return (self.specs.get(asset_id) or {}).get('equipment_type')

    def rated(self, asset_id, luff=None):
        """(rated t, basis text, hook radius m) at the crane's present boom angle, or (None, reason, None)."""
        chart, k = self.charts.get(asset_id), self.kinematics.get(asset_id)
        if chart and k and luff is not None:
            radius = float(k['boom_m']) * math.cos(math.radians(luff))
            capacity = 0.0
            for r, c in chart:
                if radius <= r + 1e-6:
                    capacity = c
                    break
            return capacity, f'정격하중표 · 반경 {radius:.1f} m', radius
        spec = self.specs.get(asset_id)
        if spec and spec.get('capacity_t') is not None:
            return float(spec['capacity_t']), '장비 정격(equipment_specs)', None
        return None, '정격 미등록', None

    def speed_limit(self, asset_id, kind):
        kind_type = self.equipment_type(asset_id)
        if kind_type in SPEED_LIMITS_KMH:
            return SPEED_LIMITS_KMH[kind_type], f'{kind_type} 제한'
        return KIND_SPEED_KMH.get(kind, KIND_SPEED_KMH['vehicle']), '장비 유형 미등록 · 종류 기본값'

    def work_at(self, asset_id, epoch):
        """The ERP crane assignment of the asset whose KST work window holds the moment, else None."""
        jobs = self.assignments.get(asset_id) or []
        index = bisect_right([job[0] for job in jobs], epoch) - 1
        if index >= 0 and epoch < jobs[index][1]:
            row = jobs[index][2]
            return {key: row.get(key) for key in ('id', 'hull', 'block', 'crane_work', 'work_area', 'work_day',
                                                  'start_hour', 'hours', 'lift_t')}
        return None

    def status(self, assets):
        """assets: {asset id: kind}. Load-carrying equipment (cranes, heavy) without a rating is listed as not checked."""
        lifting = [a for a, kind in assets.items() if kind in ('crane', 'heavy')]
        rated = [a for a in lifting if self.rated(a)[0] is not None]
        return {'loaded_at': iso(self.loaded_at), 'missing_routes': self.missing,
                'rated_assets': len(rated), 'unrated_assets': sorted(set(lifting) - set(rated))}


# ------------------------------------------------------------------ rule evaluation

class Finding(dict):
    """One rule violation: asset_id, kind, rule, severity, at (epoch), value, limit, unit, summary, detail, and for a lost
    signal optionally since (when it was lost) and ended_at (when samples came back)."""


class Detector:
    """Per-asset memory over the measurement stream (last sample, violation streaks, last sample time) and the rules.

    process() takes only samples newer than what it already saw, so overlapping query windows are harmless."""

    def __init__(self, reference):
        self.reference = reference
        self.last = {}            # asset -> last sample (with 't')
        self.kinds = {}           # asset -> kind
        self.streaks = {}         # (asset, rule) -> consecutive violating samples
        self.recovered = {}       # asset -> time of the first sample after a lost signal
        self.feed_seconds = deque()   # seconds with any sample (last ROSTER_S), to tell a lost signal from a pause

    def cursor(self, now):
        """Read from here: a little before the newest sample already seen (overlap is skipped), at most LOOKBACK_S
        back (first cycle, or after the feed was silent for a while)."""
        floor = now - LOOKBACK_S
        newest = max((s['t'] for s in self.last.values()), default=None)
        return floor if newest is None else max(floor, newest - MAX_DT_S)

    def last_seen(self, asset_id):
        sample = self.last.get(asset_id)
        return sample['t'] if sample else None

    def _feed_active_between(self, start, end):
        """Share of the seconds strictly between start and end with any sample in the feed."""
        if end - start <= 1:
            return 1.0
        seconds = list(self.feed_seconds)
        inside = bisect_left(seconds, end) - bisect_right(seconds, start)
        return inside / (end - start - 1)

    def _streak(self, asset_id, rule, violating):
        key = (asset_id, rule)
        self.streaks[key] = self.streaks.get(key, 0) + 1 if violating else 0
        return self.streaks[key] >= CONFIRM

    def process(self, samples, now):
        findings = []
        rows = []
        for sample in samples:
            try:
                t = parse_time(sample['observed_at'])
            except (KeyError, TypeError, ValueError):
                continue
            previous = self.last.get(sample['asset_id'])
            if previous is not None and t <= previous['t']:
                continue
            rows.append((t, sample))
        rows.sort(key=lambda row: (row[0], row[1]['asset_id']))
        for t in sorted({int(t) for t, _ in rows}):
            if not self.feed_seconds or t > self.feed_seconds[-1]:
                self.feed_seconds.append(t)
        while self.feed_seconds and self.feed_seconds[0] < now - ROSTER_S:
            self.feed_seconds.popleft()
        for t, sample in rows:
            asset_id, kind = sample['asset_id'], sample.get('kind') or 'vehicle'
            previous = self.last.get(asset_id)
            current = {**sample, 't': t}
            self.kinds[asset_id] = kind
            findings += self._check_sample(asset_id, kind, previous, current)
            self.last[asset_id] = current
        findings += self._check_silence(now)
        return findings

    def _finding(self, asset_id, kind, rule, at, value, limit, severity, summary, detail):
        return Finding(asset_id=asset_id, kind=kind, rule=rule, severity=severity, at=at, value=round(value, 2),
                       limit=None if limit is None else round(limit, 2), unit=RULES[rule]['unit'], summary=summary,
                       detail=detail)

    def _context(self, asset_id, sample, t):
        context = {'state': sample.get('state'), 'source': sample.get('source'), 'position': sample.get('position')}
        work = self.reference.work_at(asset_id, t)
        if work:
            context['work'] = work
        return context

    def _check_sample(self, asset_id, kind, previous, current):
        out, t, ref = [], current['t'], self.reference
        name = ref.name(asset_id)
        dt = t - previous['t'] if previous else None
        if dt is not None and dt > MAX_DT_S:
            for rule in RULES:   # a violation streak does not carry across missing samples
                self.streaks.pop((asset_id, rule), None)
        # Signal: a gap between two samples while the rest of the feed kept reporting (a pause of the whole feed is not).
        if dt is not None and dt > SIGNAL_GAP_S and self._feed_active_between(previous['t'], t) >= 0.5:
            self.recovered[asset_id] = t
            out.append(self._finding(
                asset_id, kind, 'signal', previous['t'] + SIGNAL_GAP_S, dt, SIGNAL_GAP_S,
                'critical' if dt >= SIGNAL_CRITICAL_S else 'warning',
                f'{name} 신호 {dt:.0f}초 끊김 후 복구',
                {'last_sample_at': iso(previous['t']), 'recovered_at': iso(t), **self._context(asset_id, current, t)}) |
                {'ended_at': t})
        maintenance = current.get('state') in MAINTENANCE_STATES
        # Rated load at the present hook radius.
        load = current.get('load')
        rated, basis, radius = ref.rated(asset_id, current.get('luff'))
        if load is not None and rated is not None:
            over = load - LOAD_RESOLUTION_T / 2 > rated + 1e-6
            if self._streak(asset_id, 'overload', over):
                ratio = load / rated if rated > 0 else math.inf
                out.append(self._finding(
                    asset_id, kind, 'overload', t, float(load), rated, 'critical' if ratio >= 1.1 else 'warning',
                    f'{name} 하중 {fmt(float(load))} t · 정격 {fmt(rated)} t' +
                    (f' ({ratio * 100:.0f}%)' if math.isfinite(ratio) else ' (정격 0 반경)'),
                    {'rated_basis': basis, 'radius_m': None if radius is None else round(radius, 1),
                     'ratio': None if not math.isfinite(ratio) else round(ratio, 3), **self._context(asset_id, current, t)}))
        # Slew rate (shortest way round) between consecutive samples.
        if previous and dt and dt <= MAX_DT_S and current.get('slew') is not None and previous.get('slew') is not None:
            turn = (current['slew'] - previous['slew'] + 540.0) % 360.0 - 180.0
            rate = abs(turn) / dt
            fast = rate > SLEW_LIMIT_DEG_S
            moving_in_service = maintenance and abs(turn) > 1.0
            if self._streak(asset_id, 'slew', fast or moving_in_service):
                severity = 'critical' if rate >= SLEW_LIMIT_DEG_S * 1.5 else 'warning'
                reason = '정비 중 선회' if moving_in_service and not fast else f'선회 {rate:.1f}°/s'
                out.append(self._finding(asset_id, kind, 'slew', t, rate, SLEW_LIMIT_DEG_S, severity,
                                         f'{name} {reason} · 기준 {SLEW_LIMIT_DEG_S:g}°/s',
                                         {'turn_deg': round(turn, 1), 'interval_s': round(dt, 1),
                                          'maintenance': moving_in_service, **self._context(asset_id, current, t)}))
        # Speed against the limit of the equipment type.
        speed = current.get('speed')
        if speed is not None:
            limit, limit_basis = ref.speed_limit(asset_id, kind)
            fast = speed > limit + 1e-6
            moving_in_service = maintenance and speed > 0.5
            if self._streak(asset_id, 'speed', fast or moving_in_service):
                severity = 'critical' if speed >= limit * 1.25 else 'warning'
                reason = '정비 중 이동' if moving_in_service and not fast else f'속도 {fmt(float(speed))} km/h'
                out.append(self._finding(asset_id, kind, 'speed', t, float(speed), limit, severity,
                                         f'{name} {reason} · 제한 {fmt(limit)} km/h',
                                         {'limit_basis': limit_basis, 'maintenance': moving_in_service,
                                          **self._context(asset_id, current, t)}))
        return out

    def _check_silence(self, now):
        """Assets silent for SIGNAL_GAP_S while the feed is live; the whole feed silent is checked by the centre."""
        out = []
        newest = max((s['t'] for s in self.last.values()), default=None)
        if newest is None or now - newest > SIGNAL_GAP_S:
            return out
        for asset_id, sample in self.last.items():
            silent = now - sample['t']
            if SIGNAL_GAP_S < silent <= ROSTER_S:
                out.append(self._finding(
                    asset_id, self.kinds.get(asset_id, 'vehicle'), 'signal', now, silent, SIGNAL_GAP_S,
                    'critical' if silent >= SIGNAL_CRITICAL_S else 'warning',
                    f'{self.reference.name(asset_id)} 신호 {silent:.0f}초째 없음',
                    {'last_sample_at': iso(sample['t']), **self._context(asset_id, sample, sample['t'])}) |
                    {'since': sample['t'] + SIGNAL_GAP_S})   # lost since, though only noticed now
        return out

    def feed_live(self, now):
        newest = max((s['t'] for s in self.last.values()), default=None)
        return newest is not None and now - newest <= SIGNAL_GAP_S


# ------------------------------------------------------------------ alert store

SCHEMA = '''
CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY AUTOINCREMENT, asset_id TEXT NOT NULL, kind TEXT NOT NULL,
 rule TEXT NOT NULL, severity TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('active','resolved')),
 opened_at REAL NOT NULL, last_at REAL NOT NULL, resolved_at REAL, peak REAL, limit_value REAL, unit TEXT,
 summary TEXT NOT NULL, detail TEXT NOT NULL, drill INTEGER NOT NULL DEFAULT 0, occurrences INTEGER NOT NULL DEFAULT 1,
 ack_by TEXT, ack_name TEXT, ack_at REAL, ncr_id TEXT, ncr_by TEXT, ncr_at REAL);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_alert ON alerts(asset_id, rule) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS alerts_opened ON alerts(opened_at DESC);
CREATE INDEX IF NOT EXISTS alerts_key ON alerts(asset_id, rule, last_at DESC);
CREATE TABLE IF NOT EXISTS drills(id INTEGER PRIMARY KEY AUTOINCREMENT, asset_id TEXT NOT NULL, rule TEXT NOT NULL,
 started_at REAL NOT NULL, ends_at REAL NOT NULL, started_by TEXT NOT NULL, stopped_at REAL);
'''


def alert_number(alert_id):
    return f'ALR-{alert_id:06d}'


class Store:
    """SQLite alert store. Each detector cycle writes once per distinct (asset, rule), not once per sample."""

    def __init__(self, path):
        self.path = str(path)
        self._lock = Lock()
        with self._connect() as db:
            db.executescript(SCHEMA)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        return _Closing(db)

    # -- detector side

    def apply(self, findings, drills=()):
        """Fold one cycle's findings into the alerts: update the active alert of each (asset, rule), reopen one that
        resolved moments ago, or open a new one. Findings already recorded (re-read samples) are skipped."""
        groups = {}
        for f in findings:
            g = groups.get((f['asset_id'], f['rule']))
            if g is None:
                groups[(f['asset_id'], f['rule'])] = {**f, 'first': f.get('since', f['at']), 'peak_finding': f}
                continue
            g['first'] = min(g['first'], f.get('since', f['at']))
            if f['at'] >= g['at']:
                g.update({key: f[key] for key in ('at', 'summary', 'detail') if key in f})
                g['ended_at'] = f.get('ended_at')
            if f['value'] >= g['peak_finding']['value']:
                g['peak_finding'] = f
            if SEVERITY_RANK[f['severity']] > SEVERITY_RANK[g['severity']]:
                g['severity'] = f['severity']
        opened = []
        with self._lock, self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for (asset_id, rule), g in groups.items():
                peak = g['peak_finding']
                drill = any(d['asset_id'] == asset_id and d['rule'] == rule and
                            d['started_at'] - SIGNAL_GAP_S <= g['at'] and g['first'] <= (d['stopped_at'] or d['ends_at']) + CLEAR_S
                            for d in drills)
                active = db.execute("SELECT * FROM alerts WHERE asset_id=? AND rule=? AND status='active'",
                                    (asset_id, rule)).fetchone()
                if active:
                    severity = max(active['severity'], g['severity'], key=SEVERITY_RANK.get)
                    resolved = g.get('ended_at') if rule == 'signal' else None
                    # A higher peak rewrites the summary; so does a lost signal coming back (its final length).
                    better = peak['value'] > (active['peak'] or 0) or resolved is not None
                    words = g if resolved is not None else peak
                    db.execute('''UPDATE alerts SET last_at=MAX(last_at, ?), severity=?, peak=MAX(COALESCE(peak, 0), ?),
                        summary=CASE WHEN ? THEN ? ELSE summary END, detail=CASE WHEN ? THEN ? ELSE detail END,
                        drill=MAX(drill, ?), status=CASE WHEN ? IS NULL THEN status ELSE 'resolved' END,
                        resolved_at=COALESCE(?, resolved_at) WHERE id=?''',
                               (g['at'], severity, peak['value'], better, words['summary'], better,
                                json.dumps(words['detail'], ensure_ascii=False), int(drill), resolved, resolved, active['id']))
                    continue
                latest = db.execute('SELECT * FROM alerts WHERE asset_id=? AND rule=? ORDER BY last_at DESC LIMIT 1',
                                    (asset_id, rule)).fetchone()
                if latest and g['at'] <= latest['last_at']:
                    continue   # samples already folded into an earlier alert
                work = (g['detail'].get('work') or {}).get('id')
                same_job = latest and work and (json.loads(latest['detail'] or '{}').get('work') or {}).get('id') == work
                if latest and latest['resolved_at'] is not None and not latest['ncr_id'] and \
                        (g['first'] - latest['resolved_at'] <= REOPEN_S or same_job):
                    status = 'resolved' if g.get('ended_at') else 'active'
                    better = peak['value'] > (latest['peak'] or 0)
                    db.execute('''UPDATE alerts SET status=?, resolved_at=?, last_at=?, peak=MAX(COALESCE(peak, 0), ?),
                        severity=?, drill=MAX(drill, ?), occurrences=occurrences + 1, summary=CASE WHEN ? THEN ? ELSE summary END,
                        detail=CASE WHEN ? THEN ? ELSE detail END WHERE id=?''',
                               (status, g.get('ended_at'), g['at'], peak['value'],
                                max(latest['severity'], g['severity'], key=SEVERITY_RANK.get), int(drill),
                                better, peak['summary'], better, json.dumps(peak['detail'], ensure_ascii=False),
                                latest['id']))
                    continue
                cursor = db.execute('''INSERT INTO alerts(asset_id, kind, rule, severity, status, opened_at, last_at,
                    resolved_at, peak, limit_value, unit, summary, detail, drill) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (asset_id, g['kind'], rule, g['severity'], 'resolved' if g.get('ended_at') else 'active', g['first'],
                     g['at'], g.get('ended_at'), peak['value'], peak['limit'], peak['unit'], peak['summary'],
                     json.dumps(peak['detail'], ensure_ascii=False), int(drill)))
                opened.append(cursor.lastrowid)
            db.execute('COMMIT')
        return opened

    def resolve(self, detector, now, feed_live, collecting):
        """Resolve active alerts whose condition has cleared: compliant samples for CLEAR_S after the last violation,
        a sample after a lost signal, or the feed reporting again (or collection stopped on purpose)."""
        with self._lock, self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for row in db.execute("SELECT * FROM alerts WHERE status='active'").fetchall():
                resolved_at = None
                if row['asset_id'] == FEED_ID:
                    if feed_live or not collecting:
                        resolved_at = now
                elif row['rule'] == 'signal':
                    seen = detector.last_seen(row['asset_id'])
                    if seen is not None and now - seen <= SIGNAL_GAP_S and seen > row['last_at'] - SIGNAL_GAP_S:
                        recovered = detector.recovered.get(row['asset_id'])
                        resolved_at = recovered if recovered and recovered >= row['opened_at'] else seen
                else:
                    seen = detector.last_seen(row['asset_id'])
                    if seen is not None and seen >= row['last_at'] + CLEAR_S:
                        resolved_at = row['last_at'] + 1
                if resolved_at is not None:
                    db.execute("UPDATE alerts SET status='resolved', resolved_at=? WHERE id=?", (resolved_at, row['id']))
            db.execute('COMMIT')

    # -- people side

    def list(self, status='all', limit=200):
        where = {'active': "WHERE status='active'", 'resolved': "WHERE status='resolved'"}.get(status, '')
        with self._connect() as db:
            rows = db.execute(f'''SELECT * FROM alerts {where}
                ORDER BY status='active' DESC, opened_at DESC, id DESC LIMIT ?''', (limit,)).fetchall()
        return [self.view(row) for row in rows]

    def summary(self, now):
        start = datetime.fromtimestamp(now, KST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        with self._connect() as db:
            row = db.execute('''SELECT
                SUM(status='active' AND severity='critical') AS critical,
                SUM(status='active' AND severity='warning') AS warning,
                SUM(status='active' AND ack_at IS NULL) AS unacked,
                SUM(opened_at >= ?) AS today,
                SUM(opened_at >= ? AND ncr_id IS NOT NULL) AS ncr_today,
                COUNT(*) AS total FROM alerts''', (start, start)).fetchone()
        return {key: row[key] or 0 for key in row.keys()}

    def get(self, alert_id):
        with self._connect() as db:
            row = db.execute('SELECT * FROM alerts WHERE id=?', (alert_id,)).fetchone()
        return self.view(row) if row else None

    def acknowledge(self, alert_id, account, now):
        with self._lock, self._connect() as db:
            db.execute('UPDATE alerts SET ack_by=?, ack_name=?, ack_at=? WHERE id=? AND ack_at IS NULL',
                       (account.get('id'), account.get('name') or account.get('id'), now, alert_id))
        return self.get(alert_id)

    def link_ncr(self, alert_id, ncr_id, account, now):
        with self._lock, self._connect() as db:
            cursor = db.execute('UPDATE alerts SET ncr_id=?, ncr_by=?, ncr_at=? WHERE id=? AND ncr_id IS NULL',
                                (ncr_id, account.get('id'), now, alert_id))
        return cursor.rowcount == 1

    @staticmethod
    def view(row):
        item = dict(row)
        item['detail'] = json.loads(item['detail'] or '{}')
        item['number'] = alert_number(item['id'])
        item['label'] = RULES[item['rule']]['label']
        item['drill'] = bool(item['drill'])
        end = item['resolved_at'] if item['resolved_at'] is not None else item['last_at']
        item['duration_s'] = max(0, round(end - item['opened_at']))
        for key in ('opened_at', 'last_at', 'resolved_at', 'ack_at', 'ncr_at'):
            item[key] = iso(item[key])
        item['limit'] = item.pop('limit_value')
        return item

    # -- drills

    def drills(self, now, active_only=True):
        with self._connect() as db:
            query = 'SELECT * FROM drills WHERE stopped_at IS NULL AND ends_at > ? ORDER BY id' if active_only else \
                'SELECT * FROM drills WHERE started_at > ? ORDER BY id'
            return [dict(r) for r in db.execute(query, (now if active_only else now - 3600,))]

    def start_drill(self, asset_id, rule, seconds, account, now):
        with self._lock, self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            busy = db.execute('SELECT 1 FROM drills WHERE asset_id=? AND stopped_at IS NULL AND ends_at > ?',
                              (asset_id, now)).fetchone()
            if busy:
                db.execute('ROLLBACK')
                return None
            cursor = db.execute('INSERT INTO drills(asset_id, rule, started_at, ends_at, started_by) VALUES(?,?,?,?,?)',
                                (asset_id, rule, now, now + seconds, account.get('id') or '?'))
            db.execute('COMMIT')
            return cursor.lastrowid

    def stop_drill(self, drill_id, now):
        with self._lock, self._connect() as db:
            cursor = db.execute('UPDATE drills SET stopped_at=? WHERE id=? AND stopped_at IS NULL AND ends_at > ?',
                                (now, drill_id, now))
        return cursor.rowcount == 1


class _Closing:
    """sqlite3 connection as a context manager that closes (sqlite3's own only ends the transaction)."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self.db

    def __exit__(self, kind, error, trace):
        if kind is not None and self.db.in_transaction:
            self.db.execute('ROLLBACK')
        self.db.close()


# ------------------------------------------------------------------ drills (injected into the simulated samples)

def drill_sample(sample, drill, reference):
    """The simulated sample of one second as the drill alters it; None drops it (lost signal)."""
    asset_id, kind, second, position, state, speed, load, hook, *jib = sample
    rule = drill['rule']
    if rule == 'signal':
        return None
    if rule == 'overload':
        rated, _, _ = reference.rated(asset_id, jib[1] if len(jib) > 1 else None)
        if rated is None:
            return sample
        load = math.ceil(max(rated, 1.0) * 1.2) + 1
        state = '인양' if kind == 'crane' else state
    elif rule == 'speed':
        limit, _ = reference.speed_limit(asset_id, kind)
        target = limit * 1.4
        # Rail cranes of the ERP plan are stored in m/min (equipment_feed.read_samples converts them back to km/h).
        speed = math.ceil(target / 0.06) if kind == 'crane' and asset_id not in DEMO_IDS else math.ceil(target)
    elif rule == 'slew' and len(jib) >= 2:
        jib = [(jib[0] + (25.0 if second % 2 else -25.0)) % 360.0, jib[1]]
    return (asset_id, kind, second, position, state, speed, load, hook, *jib)


def drill_rules(asset_id, kind, sample, reference):
    """Rules a drill can exercise on this asset: overload needs a rating, slew needs a slewing jib."""
    rules = ['speed', 'signal']
    if reference.rated(asset_id, sample.get('luff') if sample else None)[0] is not None:
        rules.insert(0, 'overload')
    if sample and sample.get('slew') is not None:
        rules.insert(1 if rules[0] == 'overload' else 0, 'slew')
    return rules


# ------------------------------------------------------------------ the centre (detector loop + feed wiring)

class AlertCenter:
    def __init__(self, feed, erp_url, path=None, source=None, clock=time.time):
        self.feed = feed
        self.erp = urlsplit(erp_url)
        self.reference = Reference()
        self.detector = Detector(self.reference)
        self.store = Store(path or os.getenv('SIWS_ALERTS_DB', str(ROOT / 'equipment-alerts.sqlite3')))
        self.source = source or self.read_influx
        self.clock = clock
        self._lock = Lock()
        self._detect = Lock()       # detector memory: the detector thread writes, requests read snapshots
        self._ncr_busy = set()
        self.collecting_since = None
        self._drills = []           # cached active drills (applied every second by the collector thread)
        self.status = {'running': False, 'last_run': None, 'last_error': None, 'last_sample_at': None, 'samples': 0}
        self.reference_read_at = -1e9
        self.refresh_drills()

    # -- measurement source

    def read_influx(self, start):
        stamp = datetime.fromtimestamp(math.floor(start), timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        flux = f'''from(bucket: "equipment")
          |> range(start: {stamp})
          |> filter(fn: (r) => r._measurement == "equipment")
          |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
          |> keep(columns: ["_time", "asset_id", "kind", "source", "position", "state", "speed", "load", "hook", "slew", "luff"])
        '''
        return self.feed.read_samples(flux)

    # -- one detector cycle

    def tick(self, now=None):
        now = self.clock() if now is None else now
        with self._detect:
            cursor = self.detector.cursor(now)
        samples = self.source(cursor)
        collecting = self.feed.collection_status()
        if not collecting:
            self.collecting_since = None
        elif self.collecting_since is None:
            self.collecting_since = now
        self.reference_from_feed()
        with self._detect:
            findings = self.detector.process(samples, now)
            feed_live = self.detector.feed_live(now)
            newest = max((s['t'] for s in self.detector.last.values()), default=None)
        # The whole feed silent although collection has been on for a while (a fresh start gets SIGNAL_GAP_S).
        if collecting and now - self.collecting_since > SIGNAL_GAP_S and not feed_live and \
                newest is not None and now - newest <= ROSTER_S:
            silent = now - newest
            findings.append(Finding(asset_id=FEED_ID, kind='system', rule='signal',
                                    severity='critical' if silent >= SIGNAL_CRITICAL_S else 'warning', at=now,
                                    value=round(silent, 1), limit=SIGNAL_GAP_S, unit=RULES['signal']['unit'],
                                    summary=f'장비 계측 전체 수신 {silent:.0f}초째 없음 (수집 중)',
                                    detail={'last_sample_at': iso(newest), 'assets': len(self.detector.last)}))
        drills = self.store.drills(now, active_only=False)
        self.store.apply(findings, drills)
        with self._detect:
            self.store.resolve(self.detector, now, feed_live, collecting)
        self.refresh_drills(now)
        with self._lock:
            self.status.update(last_run=iso(now), last_error=None, last_sample_at=iso(newest),
                               samples=self.status['samples'] + len(samples))
        return findings

    def reference_from_feed(self):
        """Until a signed-in visit reads the ERP reference, use the crane plan the equipment monitor already read for the
        collector (equipment, ratings, boom data, assignments; it carries no load chart, so ratings are the equipment's)."""
        if self.reference.loaded_at is not None:
            return
        plan = self.feed.crane_plan() if hasattr(self.feed, 'crane_plan') else None
        if plan:
            self.reference.load(plan, missing=['crane_load_charts'])

    def run(self, stop):
        with self._lock:
            self.status['running'] = True
        failed = False
        try:
            while not stop.is_set():
                started = time.monotonic()
                try:
                    self.tick()
                    if failed:
                        logging.info('Equipment alert detector recovered')
                    failed = False
                except (OSError, ValueError, sqlite3.Error) as error:
                    if not failed:
                        logging.exception('Equipment alert detector failed')
                    failed = True
                    with self._lock:
                        self.status.update(last_error=_reason(error), last_run=iso(self.clock()))
                stop.wait(max(0.5, INTERVAL_S - (time.monotonic() - started)))
        finally:
            with self._lock:
                self.status['running'] = False

    # -- drills

    def refresh_drills(self, now=None):
        drills = self.store.drills(self.clock() if now is None else now)
        with self._lock:
            self._drills = drills

    def wrap_feed(self):
        """Pass the simulated samples through the active drills before the feed writes them."""
        write = self.feed.write
        center = self

        def write_with_drills(samples):
            with center._lock:
                drills = {d['asset_id']: d for d in center._drills}
            if drills:
                now = center.clock()
                altered = []
                for sample in samples:
                    drill = drills.get(sample[0])
                    if drill and drill['started_at'] <= now < drill['ends_at']:
                        sample = drill_sample(sample, drill, center.reference)
                    if sample is not None:
                        altered.append(sample)
                samples = altered
            return write(samples)

        self.feed.write = write_with_drills

    # -- ERP access with the caller's session

    def erp_request(self, method, path, authorization, body=None):
        connection_type = http.client.HTTPSConnection if self.erp.scheme == 'https' else http.client.HTTPConnection
        connection = connection_type(self.erp.hostname, self.erp.port, timeout=8)
        headers = {'Authorization': authorization}
        if body is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(body, ensure_ascii=False).encode()
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            payload = response.read()
            try:
                data = json.loads(payload) if payload else None
            except ValueError:
                data = None
            return response.status, data
        finally:
            connection.close()

    def refresh_reference(self, authorization, force=False):
        """ERP ratings, types and crane work, read with the caller's session at most every REFERENCE_TTL_S."""
        if not force and time.monotonic() - self.reference_read_at < REFERENCE_TTL_S:
            return
        rows, missing = {}, []
        try:
            for route in REFERENCE_ROUTES:
                status, data = self.erp_request('GET', '/api/' + route, authorization)
                if status == 200 and isinstance(data, list):
                    rows[route] = data
                elif status in (401, 403, 404):
                    missing.append(route)
                else:
                    raise OSError(f'ERP {route} {status}')
        except (OSError, http.client.HTTPException):
            self.reference_read_at = time.monotonic() - REFERENCE_TTL_S + REFERENCE_RETRY_S   # retry later, not every poll
            return
        if not rows and not missing:
            return
        self.reference.load(rows, missing)
        self.reference_read_at = time.monotonic()

    # -- NCR draft

    def ncr_draft(self, alert):
        work = alert['detail'].get('work') or {}
        opened = parse_time(alert['opened_at'])
        rule = RULES[alert['rule']]
        lines = [f"[설비 이상 자동 감지] {self.reference.name(alert['asset_id'])}({alert['asset_id']}) {rule['label']}"]
        when = f"발생 {kst(opened)} KST"
        if alert['resolved_at']:
            when += f", 해소 {kst(parse_time(alert['resolved_at']))} KST (지속 {_duration(alert['duration_s'])})"
        else:
            when += ', 진행 중'
        lines.append('- ' + when)
        measured = f"- 측정 최대 {fmt(alert['peak'])} {alert['unit']}"
        if alert['limit'] is not None:
            measured += f", 기준 {fmt(alert['limit'])} {alert['unit']}"
        basis = alert['detail'].get('rated_basis') or alert['detail'].get('limit_basis')
        if basis:
            measured += f' ({basis})'
        lines.append(measured)
        if work:
            lines.append(f"- 작업: 크레인 배정 {work.get('id')} · {work.get('hull') or '-'} · {work.get('crane_work') or '-'}"
                         + (f" · 블록 {work['block']}" if work.get('block') else '')
                         + (f" · 계획 인양 {fmt(float(work['lift_t']))} t" if work.get('lift_t') is not None else ''))
        if alert['detail'].get('state'):
            lines.append(f"- 감지 시 상태: {alert['detail']['state']}")
        source = alert['detail'].get('source') or 'simulation'
        lines.append(f"- 근거: 장비 계측(source={source}) · 포털 알림 {alert['number']}"
                     + (' · 이상 주입 훈련 중 발생' if alert['drill'] else ''))
        lines.append('※ 모의 계측 기반 초안입니다. 현장 확인 후 발행하세요.' if source == 'simulation'
                     else '※ 자동 감지 초안입니다. 현장 확인 후 발행하세요.')
        description = '\n'.join(lines)[:1000]
        raised = min(datetime.fromtimestamp(opened, KST).date(), datetime.now(KST).date())
        return {
            'hull': work.get('hull') or '', 'block': work.get('block') or '',
            'hull_basis': f"크레인 배정 {work['id']}(감지 시각의 작업)" if work else '감지 시각에 ERP 크레인 배정이 없어 호선을 직접 고릅니다.',
            'description': description, 'cause': '', 'disposition': '수리', 'raised_day': raised.isoformat(),
            'dispositions': NCR_DISPOSITIONS,
        }

    def snapshot(self, now):
        """(last sample by asset, kind by asset, feed live) copied under the detector lock."""
        with self._detect:
            return dict(self.detector.last), dict(self.detector.kinds), self.detector.feed_live(now)

    def payload(self, account, status, limit):
        now = self.clock()
        last, kinds, feed_live = self.snapshot(now)
        assets = sorted(last)
        with self._lock:
            detector = dict(self.status)
        detector.update(collecting=self.feed.collection_status(), assets=len(assets), interval_s=INTERVAL_S,
                        feed_live=feed_live)
        can_drill = account.get('group_id') == 'ADMIN'
        drill_assets = []
        if can_drill:
            for asset_id in assets:
                kind = kinds.get(asset_id, 'vehicle')
                drill_assets.append({'asset_id': asset_id, 'name': self.reference.name(asset_id), 'kind': kind,
                                     'rules': drill_rules(asset_id, kind, last[asset_id], self.reference)})
        drills = [{**d, 'started_at': iso(d['started_at']), 'ends_at': iso(d['ends_at']),
                   'name': self.reference.name(d['asset_id']), 'label': RULES[d['rule']]['label']}
                  for d in self.store.drills(now)]
        return {
            'now': iso(now), 'alerts': self.store.list(status, limit), 'summary': self.store.summary(now),
            'detector': detector, 'reference': self.reference.status({a: kinds.get(a, 'vehicle') for a in assets}),
            'names': {a: self.reference.name(a) for a in assets},
            'rules': [{'rule': key, **value} for key, value in RULES.items()],
            'drills': {'can_manage': can_drill, 'active': drills, 'assets': drill_assets,
                       'seconds': {'min': DRILL_SECONDS[0], 'max': DRILL_SECONDS[1], 'default': DRILL_SECONDS[2]}},
            'can_write_ncr': 'ncrs' in (account.get('actions') or []),
        }


def _duration(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f'{seconds}초'
    if seconds < 3600:
        return f'{seconds // 60}분 {seconds % 60}초'
    return f'{seconds // 3600}시간 {seconds % 3600 // 60}분'


def _reason(error):
    text = str(error) or type(error).__name__
    return 'InfluxDB 토큰이 설정되지 않았습니다.' if 'SIWS_INFLUX_TOKEN' in text else f'계측 조회 실패: {text[:160]}'


def install(feed, erp_url, path=None):
    """Create the alert centre for the portal process and route the simulated samples through its drills."""
    center = AlertCenter(feed, erp_url, path)
    center.wrap_feed()
    return center


# ------------------------------------------------------------------ portal routes

PAGE = ROOT / 'equipment-alerts.html'
ALERT_PATH = re.compile(r'^/equipment/alerts/(\d{1,9})/(ack|ncr|ncr-draft)$')


def handle_get(handler, center):
    """GET routes of the alert centre; False when the path is not one of them."""
    parts = urlsplit(handler.path)
    path = parts.path
    if path in ('/equipment/alerts', '/equipment/alerts/'):
        handler.send(200, PAGE.read_bytes(), 'text/html')
        return True
    if path == '/equipment/alerts/data':
        account = handler.equipment_account()
        if account is None:
            return True
        center.refresh_reference(handler.headers.get('Authorization', ''))
        query = parse_qs(parts.query)
        status = (query.get('status') or ['all'])[0]
        try:
            limit = min(500, max(1, int((query.get('limit') or ['200'])[0])))
        except ValueError:
            limit = 200
        handler.send(200, center.payload(account, status if status in ('active', 'resolved') else 'all', limit))
        return True
    match = ALERT_PATH.match(path)
    if match and match.group(2) == 'ncr-draft':
        account = handler.equipment_account()
        if account is None:
            return True
        center.refresh_reference(handler.headers.get('Authorization', ''))
        alert = center.store.get(int(match.group(1)))
        if alert is None:
            handler.send(404, {'error': '알림을 찾을 수 없습니다.'})
        else:
            handler.send(200, {'alert': alert, 'draft': center.ncr_draft(alert),
                               'can_write_ncr': 'ncrs' in (account.get('actions') or [])})
        return True
    return False


def read_json(handler, limit=16384):
    try:
        length = int(handler.headers.get('Content-Length', '0'))
    except ValueError:
        length = 0
    if length == 0:
        return {}
    if not 0 < length <= limit or handler.headers.get_content_type() != 'application/json':
        return None
    try:
        data = json.loads(handler.rfile.read(length))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def handle_post(handler, center):
    """POST routes of the alert centre (the portal already checked host and origin); False for other paths."""
    path = urlsplit(handler.path).path
    match = ALERT_PATH.match(path)
    if match and match.group(2) in ('ack', 'ncr'):
        return _alert_post(handler, center, int(match.group(1)), match.group(2)) or True
    if path in ('/equipment/alerts/drills', '/equipment/alerts/drills/stop'):
        return _drill_post(handler, center, path.endswith('/stop')) or True
    return False


def _alert_post(handler, center, alert_id, action):
    data = read_json(handler)
    if data is None:
        return handler.send(400, {'error': '유효한 JSON 요청이 필요합니다.'})
    account = handler.equipment_account()
    if account is None:
        return
    alert = center.store.get(alert_id)
    if alert is None:
        return handler.send(404, {'error': '알림을 찾을 수 없습니다.'})
    if action == 'ack':
        return handler.send(200, {'alert': center.store.acknowledge(alert_id, account, center.clock())})
    if 'ncrs' not in (account.get('actions') or []):
        return handler.send(403, {'error': 'ERP 부적합(NCR) 등록 권한이 없습니다.'})
    if alert['ncr_id']:
        return handler.send(409, {'error': f"이미 {alert['ncr_id']}로 등록했습니다.", 'ncr': alert['ncr_id']})
    fields = ('hull', 'block', 'description', 'cause', 'disposition', 'raised_day')
    if set(data) - set(fields) or any(not isinstance(data.get(key, ''), str) for key in fields):
        return handler.send(400, {'error': 'NCR 입력 항목을 확인하세요.'})
    body = {key: data.get(key, '').strip() for key in fields}
    if not body['hull'] or not body['description'] or not body['raised_day']:
        return handler.send(400, {'error': '호선, 내용, 발행일을 입력하세요.'})
    with center._lock:
        if alert_id in center._ncr_busy:
            return handler.send(409, {'error': '같은 알림의 NCR을 등록하는 중입니다.'})
        center._ncr_busy.add(alert_id)
    try:
        # The existing ERP write API: number, validation and permissions stay in the ERP.
        status, result = center.erp_request('POST', '/api/ncrs', handler.headers.get('Authorization', ''),
                                            {**body, 'id': '', 'point': ''})
        if status != 201 or not isinstance(result, dict) or not result.get('id'):
            message = (result or {}).get('error') if isinstance(result, dict) else None
            return handler.send(status if 400 <= status < 500 else 502,
                                {'error': message or f'ERP NCR 등록에 실패했습니다 ({status}).'})
        center.store.link_ncr(alert_id, result['id'], account, center.clock())
        center.store.acknowledge(alert_id, account, center.clock())   # issuing the NCR is an acknowledgement
        return handler.send(201, {'ncr': result['id'], 'alert': center.store.get(alert_id)})
    except (OSError, http.client.HTTPException):
        return handler.send(503, {'error': 'ERP 서버에 연결할 수 없습니다.'})
    finally:
        with center._lock:
            center._ncr_busy.discard(alert_id)


def _drill_post(handler, center, stop):
    data = read_json(handler)
    if data is None:
        return handler.send(400, {'error': '유효한 JSON 요청이 필요합니다.'})
    account = handler.equipment_account()
    if account is None:
        return
    if account.get('group_id') != 'ADMIN':
        return handler.send(403, {'error': '관리자만 이상 주입 훈련을 실행할 수 있습니다.'})
    now = center.clock()
    if stop:
        drill_id = data.get('id')
        if type(drill_id) is not int or not center.store.stop_drill(drill_id, now):
            return handler.send(404, {'error': '진행 중인 훈련이 없습니다.'})
        center.refresh_drills(now)
        return handler.send(200, {'stopped': drill_id})
    asset_id, rule, seconds = data.get('asset_id'), data.get('rule'), data.get('seconds', DRILL_SECONDS[2])
    if not center.feed.collection_status():
        return handler.send(409, {'error': '장비 모니터링에서 수집을 시작한 뒤 훈련하세요.'})
    last, kinds, _ = center.snapshot(now)
    sample = last.get(asset_id) if isinstance(asset_id, str) else None
    if sample is None:
        return handler.send(400, {'error': '최근 계측이 있는 장비를 고르세요.'})
    kind = kinds.get(asset_id, 'vehicle')
    if rule not in drill_rules(asset_id, kind, sample, center.reference):
        return handler.send(400, {'error': '이 장비에서 훈련할 수 없는 항목입니다.'})
    if type(seconds) is not int or not DRILL_SECONDS[0] <= seconds <= DRILL_SECONDS[1]:
        return handler.send(400, {'error': f'훈련 시간은 {DRILL_SECONDS[0]}~{DRILL_SECONDS[1]}초입니다.'})
    drill_id = center.store.start_drill(asset_id, rule, seconds, account, now)
    if drill_id is None:
        return handler.send(409, {'error': '이 장비에 진행 중인 훈련이 있습니다.'})
    center.refresh_drills(now)
    return handler.send(201, {'drill': drill_id, 'ends_at': iso(now + seconds)})
