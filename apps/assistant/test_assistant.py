"""Assistant checks without ERP or Ollama: display blocks and the button-picked lookup path.

    apps/assistant/.venv/bin/python -m unittest discover -s apps/assistant -p 'test_*.py'
"""
import asyncio
import unittest
from datetime import date

import server
from views import present, view

TODAY = date(2026, 11, 26)


def kinds(blocks):
    return [b["type"] for b in blocks]


class ViewTests(unittest.TestCase):
    def test_single_hull_has_kpis_progress_and_milestones(self):
        result = {"rows": [{"hull": "SN2051", "erection_planned_count": 40, "erection_accepted_count": 10, "risk": "위험",
                            "lifecycle_status": "진수 예정", "next_milestone": "진수 2026-12-01", "launch_day": "2026-12-01",
                            "trial_day": "2027-02-01", "delivery_day": "2027-03-01", "allocation_check": "진수 후 선석 미배정"}],
                  "total": 1}
        blocks = present("hull_status", result, TODAY)
        self.assertEqual(kinds(blocks), ["kpis", "bars", "table", "kpis", "note"])
        self.assertEqual(blocks[0]["items"][0]["value"], "10/40")
        self.assertEqual(blocks[0]["items"][0]["note"], "25%")
        self.assertEqual(blocks[0]["items"][1]["tone"], "bad")
        self.assertEqual(blocks[1]["items"][0], {"label": "SN2051", "value": 10, "max": 40, "tone": "bad"})

    def test_many_hulls_count_risks(self):
        rows = [{"hull": f"SN20{i}", "risk": r, "erection_planned_count": 10, "erection_accepted_count": i}
                for i, r in enumerate(["위험", "주의", "정상", "정상"])]
        blocks = present("hull_status", {"rows": rows, "total": 4}, TODAY)
        self.assertEqual([i["value"] for i in blocks[0]["items"]], ["4척", "1", "1", "2"])
        self.assertEqual(len(blocks[1]["items"]), 4)
        self.assertEqual(blocks[2]["tones"], ["bad", "warn", "ok", "ok"])

    def test_erection_plan_marks_slip_and_counts(self):
        result = {"plans": {"rows": [
            {"block": "SN2051-B101", "hull": "SN2051", "baseline": "2026-11-20", "forecast": "2026-11-24", "erected_day": None},
            {"block": "SN2051-B102", "hull": "SN2051", "baseline": "2026-11-25", "forecast": "2026-11-25", "erected_day": "2026-11-25"}],
            "total": 2}, "records": {"rows": [{"block": "SN2051-B102", "dock": "D1", "erect_day": "2026-11-25", "inspection": "합격"}],
                                     "total": 1}, "range": {"from": "2026-11-23", "until": "2026-11-29"}}
        blocks = present("erection_plan", result, TODAY)
        self.assertEqual(kinds(blocks), ["kpis", "bars", "table", "table"])
        self.assertEqual([i["value"] for i in blocks[0]["items"]], ["2건", "1건", "1건", "1건"])
        self.assertEqual(blocks[2]["rows"][0]["slip"], "+4일")
        self.assertEqual(blocks[2]["tones"], ["warn", "ok"])

    def test_occupancy_gantt_spans_bars_and_today(self):
        result = {"docks": {"rows": [{"dock": "D1", "hull": "SN2051", "start_day": "2026-11-01", "end_day": "2026-12-20"}], "total": 1},
                  "berths": {"rows": [{"berth": "PB-NW1", "hull": "SN2050", "start_day": "2026-12-01", "end_day": "2026-12-30"}], "total": 1},
                  "day": None}
        blocks = present("yard_occupancy", result, TODAY)
        chart = next(b for b in blocks if b["type"] == "gantt")
        self.assertEqual((chart["start"], chart["end"], chart["today"]), ("2026-11-01", "2026-12-30", "2026-11-26"))
        self.assertEqual([r["label"] for r in chart["rows"]], ["도크 D1", "선석 PB-NW1"])
        self.assertEqual([r["bars"][0]["tone"] for r in chart["rows"]], ["ok", "plan"])

    def test_error_result_is_a_note(self):
        self.assertEqual(present("crane_status", {"error": "이 ERP 항목의 조회 권한이 없습니다."}, TODAY),
                         [{"type": "note", "text": "이 ERP 항목의 조회 권한이 없습니다.", "tone": "bad"}])

    def test_block_status_uses_lookup_rows(self):
        result = {"erp_blocks": [{"id": "SN2051-B101", "hull": "SN2051", "location": "PE-1"}],
                  "twin_erection": [{"block": "SN2051-B101", "hull": "SN2051", "forecast": "2026-12-01", "baseline": "2026-11-30"}]}
        blocks = present("block_status", result, TODAY)
        self.assertEqual(blocks[0]["items"][0]["value"], "PE-1")
        self.assertEqual(blocks[0]["items"][3]["value"], "미탑재")

    def test_view_title(self):
        self.assertEqual(view("crane_status", {"cranes": []}, TODAY)["title"], "크레인 작업 현황")


class RunTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

        async def fake_erp(route, params=None):
            self.calls.append((route, params))
            if route == "dock_bookings":
                return {"rows": [{"hull": "SN2051", "dock": "GY-DOCK2", "start_day": "2026-11-01", "end_day": "2026-12-01",
                                  "reason": "건조"}], "total": 1}
            if route == "berth_occupancy":
                return [{"hull": "SN2050", "berth": "PB-NW1", "berth_name": "피어 북서측 1선석", "quay": "GY-PIER",
                         "start_day": "2026-11-20", "end_day": "2026-12-10", "berth_purpose": "안벽 의장"},
                        {"hull": "SN2052", "berth": "FLEET-BERTH", "quay": "FLEET-Q", "start_day": "2026-11-20",
                         "end_day": "2026-12-10", "berth_purpose": "안벽 의장"}]
            raise AssertionError(route)

        self.original = server.erp
        server.erp = fake_erp

    def tearDown(self):
        server.erp = self.original

    def ask(self, tool, **arguments):
        question = server.Question(message="버튼 조회", context="twin", run={"tool": tool, "arguments": arguments})
        return asyncio.run(server.run(question))

    def test_quay_schedule_matches_berths_by_quay(self):
        reply = self.ask("facility_schedule", facility="GY-PIER")
        table = next(b for b in reply["views"][0]["blocks"] if b["type"] == "table")
        self.assertEqual([r["hull"] for r in table["rows"]], ["SN2050"])
        self.assertIsNone(reply["model"])

    def test_dock_schedule_filters_by_dock(self):
        reply = self.ask("facility_schedule", facility="GY-DOCK2")
        table = next(b for b in reply["views"][0]["blocks"] if b["type"] == "table")
        self.assertEqual([r["hull"] for r in table["rows"]], ["SN2051"])
        self.assertEqual(self.calls[0][1]["f.dock"], "GY-DOCK2")

    def test_bad_argument_is_reported_not_raised(self):
        reply = self.ask("facility_schedule", facility="GY PIER; drop")
        self.assertEqual(reply["views"][0]["blocks"][0]["tone"], "bad")
        self.assertEqual(self.calls, [])

    def test_simple_greeting_returns_without_erp_or_model(self):
        reply = asyncio.run(server.chat(server.Question(message="안녕!", context="twin")))
        self.assertTrue(reply["answer"].startswith("안녕하세요"))
        self.assertEqual(reply["views"], [])
        self.assertEqual(self.calls, [])

    def test_delay_question_routes_to_the_simulation(self):
        route = lambda message: server.first_tool(server.Question(message=message))
        self.assertEqual(route("SN2058-221C1 블록이 7일 늦어지면 진수는?"),
                         ("erection_delay_impact", {"block": "SN2058-221C1", "days": 7}))
        self.assertEqual(route("sn2058-221c1 지연되면 어떻게 돼?"), ("erection_delay_impact", {"block": "SN2058-221C1", "days": 5}))
        self.assertEqual(route("SN2058-221C1 어디 있어?"), ("block_status", {"block": "SN2058-221C1"}))

    def test_delay_impact_reads_the_whatif_route_and_draws_it(self):
        whatif = {"summary": {"changed_blocks": 2, "moved_blocks": 2, "crane_changed_blocks": 0, "unplaceable_blocks": 0,
                              "max_shift_days": 3, "total_shift_days": 5, "launch_risks": 1, "dock_overruns": 0},
                  "hulls": [{"hull": "SN2058", "last_before": "2026-12-09", "last_after": "2026-12-12", "launch_day": "2026-12-11",
                             "margin_before": 2, "margin_after": -1, "risk": "진수 지연 위험", "launch_risk": True}],
                  "changes": [{"block": "SN2058-221C1", "baseline_day": "2026-11-26", "day": "2026-11-29", "shift_days": 3,
                               "crane": "FLEET-GC", "change": "moved", "explanation": "블록 준비가 3일 늦어져 11/29부터 탑재 가능"},
                              {"block": "SN2058-221C2", "baseline_day": "2026-11-27", "day": "2026-11-29", "shift_days": 2,
                               "crane": "FLEET-GC", "change": "moved", "explanation": "선행 블록 SN2058-221C1 탑재(11/29) 다음 날부터 가능"}]}

        async def fake_erp(route, params=None):
            self.calls.append((route, params))
            return whatif
        server.erp = fake_erp
        reply = self.ask("erection_delay_impact", block="sn2058-221c1", days=3)
        self.assertEqual(self.calls, [("erection_whatif", {"delay": "SN2058-221C1:3"})])
        blocks = reply["views"][0]["blocks"]
        self.assertEqual(kinds(blocks), ["kpis", "table", "table", "note"])
        self.assertEqual(blocks[0]["items"][2], {"label": "진수 위험", "value": "1척", "tone": "bad"})
        self.assertEqual(blocks[1]["rows"][0]["margin"], "2일 → -1일")
        self.assertEqual(blocks[2]["rows"][1]["shift"], "+2일")
        self.assertEqual(reply["sources"][0]["url"], "/whatif#delay=SN2058-221C1%3A3")
        result = asyncio.run(server.erection_delay_impact(block="SN2058-221C1", days=3))
        summary = server.delay_summary(result)
        self.assertIn("최대 지연 3일", summary)
        self.assertIn("여유 2일 → -1일 (진수 지연 위험)", summary)

    def test_only_listed_tools_run(self):
        with self.assertRaises(Exception):
            server.Question(message="x", run={"tool": "erp", "arguments": {}})


if __name__ == "__main__":
    unittest.main()
