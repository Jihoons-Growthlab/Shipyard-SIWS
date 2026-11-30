"""HTTP 측정: ERP API 응답(첫 호출·반복), Ollama 생성 속도, 도우미 전체 응답. 읽기 전용 요청만 보낸다.

실행 예(저장소 루트):
  SIWS_BENCH_USER=... SIWS_BENCH_PASSWORD=... python3 tools/bench/http_probe.py erp --base http://127.0.0.1:8001
  python3 tools/bench/http_probe.py ollama --base http://<ollama 주소>:11434
  SIWS_BENCH_USER=... SIWS_BENCH_PASSWORD=... python3 tools/bench/http_probe.py assistant --base http://127.0.0.1:8080
계정은 환경변수로만 받고 출력에 남기지 않는다. 결과는 JSON 한 줄이다.
"""
import argparse
import json
import os
import statistics
import time
import urllib.request

ERP_APIS = ["hull_overview", "orders", "moves", "requirements", "ncrs", "punch_items", "outfit_works",
            "ebom_revisions", "mbom_revisions", "bom_adjustments", "drawing_revisions", "erection_schedule",
            "block_readiness", "outfit_conditions", "outfit_orders"]
QUESTIONS = ["SN2046 호선 진행 상황 알려줘", "이번 주 탑재 계획과 합격 실적 알려줘", "오늘 도크 예약과 안벽 선석 배정 알려줘"]


def call(url, body=None, token=None, timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data is not None:  # same-origin POST, as the browser sends it (Portal rejects cross-origin writes)
        req.add_header("Origin", url.split("/", 3)[0] + "//" + url.split("/", 3)[2])
    t = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return time.perf_counter() - t, raw


def login(base):
    _, raw = call(f"{base}/api/login", {"id": os.environ["SIWS_BENCH_USER"], "password": os.environ["SIWS_BENCH_PASSWORD"]})
    return json.loads(raw)["token"]


def ms(values):
    values = sorted(values)
    return {"p50": round(statistics.median(values) * 1000), "max": round(values[-1] * 1000)}


def erp(a):
    token = login(a.base)
    out = {}
    for name in ERP_APIS:
        first, raw = call(f"{a.base}/api/{name}", token=token)
        repeat = [call(f"{a.base}/api/{name}", token=token)[0] for _ in range(a.repeat)]
        out[name] = {"first_ms": round(first * 1000), "repeat": ms(repeat), "kb": round(len(raw) / 1024)}
    return {"erp": out}


def ollama(a):
    model = a.model
    call(f"{a.base}/api/generate", {"model": model, "prompt": "안녕", "stream": False, "think": False,
                                    "options": {"num_predict": 1}})  # load the model first
    runs = []
    for _ in range(a.repeat):
        _, raw = call(f"{a.base}/api/generate", {
            "model": model, "stream": False, "think": False, "options": {"num_predict": 256, "temperature": 0},
            "prompt": "조선소 블록 탑재 공정을 신입 사원에게 다섯 문장으로 설명해줘."})
        d = json.loads(raw)
        runs.append({"gen_tok_s": d["eval_count"] / d["eval_duration"] * 1e9,
                     "prompt_tok_s": d["prompt_eval_count"] / max(d["prompt_eval_duration"], 1) * 1e9,
                     "tokens": d["eval_count"], "total_s": d["total_duration"] / 1e9})
    med = lambda k: round(statistics.median(r[k] for r in runs), 1)  # noqa: E731
    _, ps = call(f"{a.base}/api/ps")
    m = next((x for x in json.loads(ps)["models"] if x["name"] == model), {})
    return {"ollama": {"model": model, "runs": a.repeat, "gen_tok_s_p50": med("gen_tok_s"),
                       "prompt_tok_s_p50": med("prompt_tok_s"), "tokens_p50": med("tokens"),
                       "total_s_p50": med("total_s"),
                       "gpu_share": round(m.get("size_vram", 0) / max(m.get("size", 1), 1), 2)}}


def assistant(a):
    token = login(a.base)
    rows = []
    for q in QUESTIONS:
        for _ in range(a.repeat):
            sec, raw = call(f"{a.base}/assistant/chat", {"message": q, "context": "portal"}, token=token)
            d = json.loads(raw)
            rows.append({"question": q, "s": round(sec, 1), "views": len(d.get("views", [])),
                         "sources": len(d.get("sources", []))})
            time.sleep(1)
        # A button-picked lookup runs the same ERP tool without the model.
    tool = [call(f"{a.base}/assistant/chat", {"message": "현황", "context": "portal",
                                               "run": {"tool": "yard_occupancy", "arguments": {}}}, token=token)[0]
            for _ in range(a.repeat)]
    return {"assistant": {"model_answers": rows, "model_s_p50": round(statistics.median(r["s"] for r in rows), 1),
                          "tool_only": ms(tool)}}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("target", choices=["erp", "ollama", "assistant"])
    p.add_argument("--base", required=True)
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--model", default="qwen3:4b")
    a = p.parse_args()
    print(json.dumps({"erp": erp, "ollama": ollama, "assistant": assistant}[a.target](a), ensure_ascii=False))
