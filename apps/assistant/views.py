"""Tool results as display blocks for the assistant widget: KPI tiles, bars, a Gantt chart and tables.

Each block is plain data; the widget draws it (no HTML from here). Blocks:

  {"type": "kpis",  "items": [{"label", "value", "note"?, "tone"?}]}
  {"type": "bars",  "title", "unit"?, "items": [{"label", "value", "max"?, "note"?, "tone"?}]}
  {"type": "gantt", "title", "start", "end", "today", "rows": [{"label", "bars": [{"start", "end", "label", "tone"}]}]}
  {"type": "table", "title", "columns": [{"key", "label", "align"?}], "rows": [{key: text}], "total"?, "tones"?: [tone]}
  {"type": "note",  "text", "tone"?}

tone: ok | warn | bad | info | plan (coming, outlined) | done (over, dimmed) | None. Dates are ISO days (YYYY-MM-DD).
"""
from collections import Counter
from datetime import date, datetime, timedelta

TITLES = {
    "hull_status": "호선 대일정·리스크",
    "block_status": "블록 위치·탑재",
    "yard_occupancy": "도크·안벽 점유",
    "facility_schedule": "시설 점유 일정",
    "crane_status": "크레인 작업 현황",
    "twin_replay": "공용 계획 재생",
    "erection_plan": "블록 탑재 계획",
    "erection_delay_impact": "탑재 지연 시뮬레이션",
}
RISK_TONE = {"위험": "bad", "주의": "warn", "정상": "ok", "인도 완료": "info"}
TABLE_LIMIT = 30


def day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def text(value):
    return "—" if value in (None, "") else str(value)


def pct(part, whole):
    return f"{round(part * 100 / whole)}%" if whole else "—"


def error_note(part):
    return {"type": "note", "text": part["error"], "tone": "bad"}


def table(title, columns, rows, total=None, tones=None):
    shown = rows[:TABLE_LIMIT]
    block = {"type": "table", "title": title, "columns": [{"key": key, "label": label, **({"align": align} if align else {})}
                                                          for key, label, align in columns],
             "rows": [{key: text(row.get(key)) for key, _, _ in columns} for row in shown]}
    if total is not None and total > len(shown):
        block["total"] = total
    if tones:
        block["tones"] = tones[:len(shown)]
    return block


def gantt(title, rows, today=None):
    """rows: [(label, [(start, end, bar label, tone)])]; the window spans every bar, at least two weeks around today."""
    today = today or datetime.now().date()
    spans = [(day(s), day(e) or day(s)) for _, bars in rows for s, e, _, _ in bars if day(s)]
    if not spans:
        return None
    start = min([s for s, _ in spans] + [today - timedelta(days=3)])
    end = max([e for _, e in spans] + [today + timedelta(days=10)])
    return {"type": "gantt", "title": title, "start": start.isoformat(), "end": end.isoformat(), "today": today.isoformat(),
            "rows": [{"label": label, "bars": [{"start": s, "end": e or s, "label": text(name), "tone": tone}
                                               for s, e, name, tone in bars if day(s)]} for label, bars in rows]}


def occupancy_tone(start, end, today):
    s, e = day(start), day(end) or day(start)
    if not s:
        return None
    return "plan" if s > today else "done" if e < today else "ok"


# ------------------------------------------------------------------ per tool

def hull_view(result, today):
    rows = result.get("rows") or []
    if not rows:
        return [{"type": "note", "text": "조건에 맞는 호선이 없습니다.", "tone": "info"}]
    if len(rows) == 1:
        r = rows[0]
        planned, accepted = r.get("erection_planned_count") or 0, r.get("erection_accepted_count") or 0
        blocks = [{"type": "kpis", "items": [
            {"label": "탑재 합격", "value": f"{accepted}/{planned}", "note": pct(accepted, planned), "tone": "info"},
            {"label": "리스크", "value": text(r.get("risk")), "tone": RISK_TONE.get(r.get("risk"))},
            {"label": "현재 단계", "value": text(r.get("lifecycle_status"))},
            {"label": "다음 마일스톤", "value": text(r.get("next_milestone"))},
        ]}]
        if planned:
            blocks.append({"type": "bars", "title": "블록 탑재 진척", "unit": "블록",
                           "items": [{"label": r["hull"], "value": accepted, "max": planned, "tone": RISK_TONE.get(r.get("risk"))}]})
        milestones = [{"m": name, "plan": r.get(key + "_day"), "actual": r.get(key + "_actual")}
                      for name, key in (("진수", "launch"), ("시운전", "trial"), ("인도", "delivery"))]
        tones = ["ok" if m["actual"] else "bad" if day(m["plan"]) and day(m["plan"]) < today else None for m in milestones]
        blocks.append(table("대일정 계획·실적", [("m", "마일스톤", None), ("plan", "계획", None), ("actual", "실적", None)],
                            milestones, tones=tones))
        details = [("도크", r.get("docks")), ("선석 순서", r.get("berth_sequence")),
                   ("마지막 이동", " ".join(filter(None, (r.get("actual_shift_day"), r.get("actual_shift_point")))))]
        blocks.append({"type": "kpis", "items": [{"label": k, "value": text(v)} for k, v in details]})
        if r.get("allocation_check") and r["allocation_check"] != "정상":
            blocks.append({"type": "note", "text": "배치 점검: " + r["allocation_check"], "tone": "warn"})
        return blocks
    risks = Counter(r.get("risk") for r in rows)
    blocks = [{"type": "kpis", "items": [
        {"label": "호선", "value": f"{result.get('total', len(rows))}척"},
        {"label": "위험", "value": str(risks.get("위험", 0)), "tone": "bad" if risks.get("위험") else None},
        {"label": "주의", "value": str(risks.get("주의", 0)), "tone": "warn" if risks.get("주의") else None},
        {"label": "정상", "value": str(risks.get("정상", 0)), "tone": "ok"},
    ]}]
    progress = [r for r in rows if r.get("erection_planned_count")]
    if progress:
        blocks.append({"type": "bars", "title": "호선별 탑재 합격 진척", "unit": "블록", "items": [
            {"label": r["hull"], "value": r.get("erection_accepted_count") or 0, "max": r["erection_planned_count"],
             "tone": RISK_TONE.get(r.get("risk"))} for r in progress]})
    blocks.append(table("호선 목록", [("hull", "호선", None), ("vessel_type", "선종", None), ("lifecycle_status", "단계", None),
                                    ("next_milestone", "다음 마일스톤", None), ("risk", "리스크", "center")],
                        rows, result.get("total"), [RISK_TONE.get(r.get("risk")) for r in rows]))
    return blocks


def erection_view(result, today):
    blocks = []
    plans, records = result.get("plans") or {}, result.get("records") or {}
    span = result.get("range") or {}
    plan_rows = plans.get("rows") or []
    record_rows = records.get("rows") or []
    erected = sum(1 for r in plan_rows if r.get("erected_day"))
    passed = sum(1 for r in record_rows if r.get("inspection") == "합격")
    late = [r for r in plan_rows if day(r.get("forecast")) and day(r.get("baseline")) and day(r["forecast"]) > day(r["baseline"])]
    blocks.append({"type": "kpis", "items": [
        {"label": "탑재 계획", "value": f"{plans.get('total', len(plan_rows))}건" if "error" not in plans else "—",
         "note": f"{span['from']} ~ {span['until']}" if span else "전체 기간"},
        {"label": "탑재 완료", "value": f"{erected}건", "tone": "ok" if erected else None},
        {"label": "검사 합격", "value": f"{passed}건", "tone": "ok" if passed else None},
        {"label": "기준 대비 지연", "value": f"{len(late)}건", "tone": "warn" if late else "ok"},
    ]})
    if "error" in plans:
        blocks.append(error_note(plans))
    elif plan_rows:
        per_day = Counter(str(r.get("forecast"))[:10] for r in plan_rows if r.get("forecast"))
        if len(per_day) > 1:
            blocks.append({"type": "bars", "title": "일별 탑재 전망", "unit": "블록",
                           "items": [{"label": d[5:], "value": n, "tone": "info"} for d, n in sorted(per_day.items())]})
        for r in plan_rows:
            f, b = day(r.get("forecast")), day(r.get("baseline"))
            r["slip"] = f"+{(f - b).days}일" if f and b and f > b else f"{(f - b).days}일" if f and b and f < b else "0일" if f and b else None
        one_hull = len({r.get("hull") for r in plan_rows}) == 1
        blocks.append(table("탑재 계획 (계획일, 실적 아님)", [("block", "블록", None)] + ([] if one_hull else [("hull", "호선", None)]) +
                            [("forecast", "전망", None), ("baseline", "기준", None), ("slip", "차이", "end"), ("erected_day", "탑재일", None)],
                            plan_rows, plans.get("total"),
                            ["ok" if r.get("erected_day") else "warn" if r in late else None for r in plan_rows]))
    if "error" in records:
        blocks.append(error_note(records))
    elif record_rows:
        blocks.append(table("탑재 검사 실적 (확정)", [("block", "블록", None), ("dock", "도크", None), ("erect_day", "탑재일", None),
                                                ("inspection", "검사", "center")],
                            record_rows, records.get("total"),
                            ["ok" if r.get("inspection") == "합격" else "warn" for r in record_rows]))
    if not plan_rows and not record_rows and "error" not in plans and "error" not in records:
        blocks.append({"type": "note", "text": "조회 범위에 탑재 계획과 검사 실적이 없습니다.", "tone": "info"})
    return blocks


def occupancy_view(result, today):
    blocks = []
    docks, berths = result.get("docks") or {}, result.get("berths") or {}
    dock_rows, berth_rows = docks.get("rows") or [], berths.get("rows") or []
    now = lambda r: day(r.get("start_day")) and day(r["start_day"]) <= today <= (day(r.get("end_day")) or day(r["start_day"]))
    blocks.append({"type": "kpis", "items": [
        {"label": "도크 예약", "value": f"{docks.get('total', len(dock_rows))}건" if "error" not in docks else "—",
         "note": f"오늘 사용 {sum(1 for r in dock_rows if now(r))}"},
        {"label": "선석 배정", "value": f"{berths.get('total', len(berth_rows))}건" if "error" not in berths else "—",
         "note": f"오늘 접안 {sum(1 for r in berth_rows if now(r))}"},
        {"label": "기준", "value": result.get("day") or "호선 전체 기간"},
    ]})
    rows = []
    for title, part, key in (("도크", dock_rows, "dock"), ("선석", berth_rows, "berth")):
        grouped = {}
        for r in part:
            grouped.setdefault(r.get(key) or "미상", []).append(r)
        for place, items in sorted(grouped.items()):
            rows.append((f"{title} {place}", [(r.get("start_day"), r.get("end_day"), r.get("hull"),
                                              occupancy_tone(r.get("start_day"), r.get("end_day"), today)) for r in items]))
    chart = gantt("점유 일정", rows, today)
    if chart:
        blocks.append(chart)
    for name, part in (("docks", docks), ("berths", berths)):
        if "error" in part:
            blocks.append(error_note(part))
    if dock_rows:
        blocks.append(table("도크 예약", [("dock", "도크", None), ("hull", "호선", None), ("start_day", "시작", None),
                                       ("end_day", "종료", None), ("reason", "사유", None)], dock_rows, docks.get("total")))
    if berth_rows:
        blocks.append(table("선석 배정", [("berth", "선석", None), ("hull", "호선", None), ("start_day", "시작", None),
                                       ("end_day", "종료", None), ("berth_purpose", "목적", None)], berth_rows, berths.get("total")))
    if not dock_rows and not berth_rows and "error" not in docks and "error" not in berths:
        blocks.append({"type": "note", "text": "조회 범위에 도크 예약과 선석 배정이 없습니다.", "tone": "info"})
    return blocks


def facility_view(result, today):
    rows = result.get("rows") or []
    if "error" in result:
        return [error_note(result)]
    current = [r for r in rows if occupancy_tone(r.get("start_day"), r.get("end_day"), today) == "ok"]
    upcoming = sorted((r for r in rows if day(r.get("start_day")) and day(r["start_day"]) > today), key=lambda r: r["start_day"])
    blocks = [{"type": "kpis", "items": [
        {"label": "지금", "value": ", ".join(r.get("hull") or "?" for r in current) or "비어 있음", "tone": "ok" if current else None},
        {"label": "다음", "value": f"{upcoming[0].get('hull')} · {upcoming[0]['start_day']}" if upcoming else "예정 없음"},
        {"label": "등록 일정", "value": f"{len(rows)}건"},
    ]}]
    lanes = {}
    for r in rows:
        lanes.setdefault(r.get("lane") or result.get("facility"), []).append(r)
    chart = gantt("점유 일정", [(lane, [(r.get("start_day"), r.get("end_day"), r.get("hull"),
                                      occupancy_tone(r.get("start_day"), r.get("end_day"), today)) for r in items])
                              for lane, items in sorted(lanes.items())], today)
    if chart:
        blocks.append(chart)
    if rows:
        blocks.append(table("점유 목록", [("lane", "위치", None), ("hull", "호선", None), ("start_day", "시작", None),
                                       ("end_day", "종료", None), ("purpose", "내용", None)], rows,
                            tones=[occupancy_tone(r.get("start_day"), r.get("end_day"), today) for r in rows]))
    else:
        blocks.append({"type": "note", "text": "이 시설에 등록된 도크 예약·선석 배정이 없습니다.", "tone": "info"})
    return blocks


CRANE_TONE = {"작업": "ok", "대기": None, "정비": "warn"}


def crane_view(result, today):
    cranes = result.get("cranes") or []
    if not cranes:
        return [{"type": "note", "text": "ERP 계획 모의에 해당 크레인이 없습니다(레일 지브 크레인만 모의합니다).", "tone": "info"}]
    states = Counter(c.get("state") or "미상" for c in cranes)
    blocks = [{"type": "kpis", "items": [{"label": "기준 시각", "value": text(result.get("time"))[11:16] or "—",
                                          "note": "ERP 계획 모의"}] +
               [{"label": s, "value": f"{n}대", "tone": CRANE_TONE.get(s)} for s, n in states.most_common(3)]}]
    loaded = [c for c in cranes if c.get("capacity_t") or c.get("rated_t")]
    if loaded:
        blocks.append({"type": "bars", "title": "인양 하중 / 정격", "unit": "t", "items": [
            {"label": c.get("id"), "value": round(c.get("load_t") or 0, 1), "max": c.get("rated_t") or c.get("capacity_t"),
             "note": c.get("state"), "tone": "bad" if c.get("rated_t") and (c.get("load_t") or 0) > c["rated_t"] else CRANE_TONE.get(c.get("state"))}
            for c in loaded]})
    blocks.append(table("크레인", [("id", "크레인", None), ("state", "상태", "center"), ("work", "작업", None), ("hull", "호선", None),
                                  ("load_t", "하중(t)", "end")], cranes, result.get("total"),
                        [CRANE_TONE.get(c.get("state")) for c in cranes]))
    return blocks


def block_view(result, today):
    blocks = []
    stock, erection = result.get("erp_blocks") or {}, result.get("twin_erection") or {}
    stock_rows = stock if isinstance(stock, list) else []   # block_status keeps the rows of each lookup
    plan_rows = erection if isinstance(erection, list) else []
    s = stock_rows[0] if stock_rows else {}
    p = plan_rows[0] if plan_rows else {}
    if s or p:
        blocks.append({"type": "kpis", "items": [
            {"label": "마지막 확인 위치", "value": text(s.get("location"))},
            {"label": "호선", "value": text(s.get("hull") or p.get("hull"))},
            {"label": "탑재 전망", "value": text(p.get("forecast")), "note": "기준 " + text(p.get("baseline")) if p else None},
            {"label": "탑재", "value": text(p.get("erected_day")) if p.get("erected_day") else "미탑재",
             "tone": "ok" if p.get("erected_day") else None},
        ]})
    if p:
        blocks.append(table("탑재 계획", [("zone", "구역", None), ("step", "순서", "end"), ("weight_t", "중량(t)", "end"),
                                       ("destination", "탑재 위치", None), ("predecessors", "선행", None)], plan_rows))
    for part in (stock, erection):
        if isinstance(part, dict) and "error" in part:
            blocks.append(error_note(part))
    return blocks or [{"type": "note", "text": "ERP에 해당 블록이 없습니다.", "tone": "info"}]


def replay_view(result, today):
    clock = result.get("clock") or {}
    blocks = [{"type": "kpis", "items": [
        {"label": "상태", "value": "재생 중" if clock.get("playing") else "정지", "tone": "ok" if clock.get("playing") else None},
        {"label": "재생 시각", "value": text(clock.get("time"))},
        {"label": "작업", "value": text(clock.get("work_kind"))},
        {"label": "배속", "value": f"×{clock['speed']}" if clock.get("speed") else "—"},
    ]}, {"type": "note", "text": result.get("status", ""), "tone": "info"}]
    activity = [a for a in result.get("activity") or [] if isinstance(a, dict)]
    if activity:
        keys = [k for k in activity[0] if not isinstance(activity[0][k], (dict, list))][:5]
        blocks.append(table("진행 중인 작업", [(k, k, None) for k in keys], activity))
    return blocks


def delay_view(result, today):
    """Erection what-if: scenario totals, launch margin per hull, then the moved blocks with the reason."""
    s = result.get("summary") or {}
    hulls, changes = result.get("hulls") or [], result.get("changes") or []
    risky = [h for h in hulls if h.get("launch_risk")]
    blocks = [{"type": "kpis", "items": [
        {"label": "다시 배정", "value": f"{s.get('changed_blocks', 0)}블록",
         "note": f"크레인만 변경 {s.get('crane_changed_blocks', 0)}", "tone": "warn" if s.get("changed_blocks") else "ok"},
        {"label": "최대 지연", "value": f"+{s.get('max_shift_days', 0)}일", "tone": "warn" if s.get("max_shift_days") else "ok"},
        {"label": "진수 위험", "value": f"{len(risky)}척", "tone": "bad" if risky else "ok"},
        {"label": "도크 예약 초과", "value": f"{s.get('dock_overruns', 0)}블록", "tone": "bad" if s.get("dock_overruns") else "ok"},
    ]}]
    if hulls:
        rows = [{**h, "last": f"{text(h.get('last_before'))} → {text(h.get('last_after'))}",
                 "margin": f"{text(h.get('margin_before'))}일 → {text(h.get('margin_after'))}일" if h.get("launch_day") else "—"}
                for h in hulls]
        blocks.append(table("호선별 진수 영향", [("hull", "호선", None), ("last", "마지막 탑재", None), ("launch_day", "진수 예정", None),
                                           ("margin", "진수 여유", "end"), ("risk", "판정", "center")], rows,
                            tones=["bad" if h in risky else "warn" if h.get("margin_after") != h.get("margin_before") else "ok"
                                   for h in hulls]))
    if changes:
        rows = [{**c, "shift": "미정" if c.get("change") == "unplaceable" else f"+{c.get('shift_days', 0)}일",
                 "days": f"{text(c.get('baseline_day'))} → {text(c.get('day'))}"} for c in changes]
        blocks.append(table("다시 배정된 블록 (큰 지연 순)", [("block", "블록", None), ("days", "기준 → 시나리오", None),
                                                       ("shift", "변화", "end"), ("explanation", "이유", None)],
                            rows, result.get("total_changes"),
                            ["bad" if c.get("change") == "unplaceable" else "warn" for c in changes]))
    else:
        blocks.append({"type": "note", "text": "이 지연으로 움직여야 하는 블록이 없습니다. 계획에 여유가 있습니다.", "tone": "ok"})
    blocks.append({"type": "note", "text": "가정 계산입니다. ERP 계획은 바뀌지 않았습니다.", "tone": "info"})
    return blocks


PRESENTERS = {"erection_delay_impact": delay_view, "hull_status": hull_view, "erection_plan": erection_view, "yard_occupancy": occupancy_view,
              "facility_schedule": facility_view, "crane_status": crane_view, "block_status": block_view,
              "twin_replay": replay_view}


def present(name, result, today=None):
    """Display blocks for one tool result (an error result becomes a single note)."""
    today = today or datetime.now().date()
    if not isinstance(result, dict):
        return []
    if set(result) <= {"error", "sources"} and "error" in result:
        return [error_note(result)]
    presenter = PRESENTERS.get(name)
    return [block for block in presenter(result, today) if block] if presenter else []


def view(name, result, today=None):
    return {"tool": name, "title": TITLES.get(name, name), "blocks": present(name, result, today)}
