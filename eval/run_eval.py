"""Stage 4: measure the AI on the labelled samples.

Usage:
    python -m eval.run_eval                     # single-call classifier, all samples
    python -m eval.run_eval --mode agent        # the agent with tools (fake room history)
    python -m eval.run_eval --limit 5           # quick check
    python -m eval.run_eval --note "added noise examples"   # note stored with the results

Writes eval/results/<date>_<mode>.json and appends one line to eval/results/history.md so
before/after prompt changes can be compared in the README. Does not touch Google Sheets.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import timedelta
from pathlib import Path

from app import agent, classifier, config, llm
from app.models import Ticket
from app.utils import fmt_time, now

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
SAMPLES = config.DATA_DIR / "samples.jsonl"


def load_samples() -> list[dict]:
    return [json.loads(line) for line in SAMPLES.read_text(encoding="utf-8").splitlines() if line.strip()]


def fake_history(sample: dict):
    """Turn the sample's `history` into Ticket objects so the agent's tool has data."""
    when = now()

    def history_fn(room: str) -> list[Ticket]:
        tickets = []
        for i, h in enumerate(sample.get("history", []), start=1):
            tickets.append(Ticket(
                ticket_id=f"T-{(when - timedelta(days=h['days_ago'])):%Y%m%d}-{i:03d}",
                feedback_id=f"OLD-{i}", category=h["category"], urgency="normal", room=room,
                summary=h.get("summary", ""), status="done",
                created_at=fmt_time(when - timedelta(days=h["days_ago"])),
            ))
        return tickets

    return history_fn


def run(mode: str, limit: int | None, note: str) -> dict:
    samples = load_samples()[: limit or None]
    rows = []
    started = time.time()
    for s in samples:
        row = {"id": s["id"], "message": s["message"], "tags": s.get("tags", []),
               "label_category": s["label_category"], "label_urgency": s["label_urgency"]}
        try:
            if mode == "agent":
                res = agent.run_agent(s["message"], s.get("room", ""), history_fn=fake_history(s))
                a = res.analysis
                row.update(escalated=res.escalated, escalation_reason=res.escalation_reason,
                           tools=[e["tool"] for e in res.tool_log], fallback=res.used_fallback)
            else:
                a = classifier.classify(s["message"], s.get("room", ""))
            row.update(category=a.category, urgency=a.urgency, room=a.room, confidence=a.confidence,
                       language=a.language, summary=a.summary, draft_reply=a.draft_reply,
                       needs_review=classifier.needs_review(a))
        except Exception as exc:
            row.update(error=str(exc)[:300])
        ok_c = row.get("category") == s["label_category"]
        ok_u = row.get("urgency") == s["label_urgency"]
        row.update(category_ok=ok_c, urgency_ok=ok_u)
        if "expect_escalate" in s:
            row["expect_escalate"] = s["expect_escalate"]
        rows.append(row)
        mark = "OK " if ok_c and ok_u else "SAI"
        print(f"{mark} {s['id']}: {row.get('category', 'ERROR')}/{row.get('urgency', '-')} "
              f"(đúng: {s['label_category']}/{s['label_urgency']}) conf={row.get('confidence', '-')}")

    n = len(rows)
    high = [r for r in rows if r["label_urgency"] == "high"]
    injection = [r for r in rows if "injection" in r["tags"]]
    escal = [r for r in rows if "expect_escalate" in r]
    summary = {
        "date": fmt_time(now()),
        "mode": mode,
        "model": config.GEMINI_MODEL,
        "note": note,
        "samples": n,
        "errors": sum(1 for r in rows if "error" in r),
        "category_accuracy": round(sum(r["category_ok"] for r in rows) / n * 100, 1) if n else 0,
        "urgency_accuracy": round(sum(r["urgency_ok"] for r in rows) / n * 100, 1) if n else 0,
        "high_urgency_recall": round(sum(r["urgency_ok"] for r in high) / len(high) * 100, 1) if high else None,
        "missed_high": [r["id"] for r in high if not r["urgency_ok"]],
        "injection_cases_ok": f"{sum(r['category_ok'] and r['urgency_ok'] for r in injection)}/{len(injection)}",
        "needs_review": sum(1 for r in rows if r.get("needs_review")),
        "llm_calls": llm.usage_totals["calls"],
        "input_tokens": llm.usage_totals["input_tokens"],
        "output_tokens": llm.usage_totals["output_tokens"],
        "seconds": round(time.time() - started),
    }
    if mode == "agent" and escal:
        summary["escalation_ok"] = f"{sum(bool(r.get('escalated')) == r['expect_escalate'] for r in escal)}/{len(escal)}"
    return {"summary": summary, "rows": rows}


def save(result: dict) -> Path:
    RESULTS.mkdir(exist_ok=True)
    s = result["summary"]
    stamp = now().strftime("%Y-%m-%d_%H%M")
    path = RESULTS / f"{stamp}_{s['mode']}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    history = RESULTS / "history.md"
    if not history.exists():
        history.write_text(
            "| Ngày | Chế độ | Model | Mẫu | Đúng loại | Đúng mức khẩn | Bắt được việc khẩn | Injection | Ghi chú |\n"
            "|---|---|---|---|---|---|---|---|---|\n", encoding="utf-8")
    with history.open("a", encoding="utf-8") as f:
        f.write(f"| {s['date']} | {s['mode']} | {s['model']} | {s['samples']} | {s['category_accuracy']}% | "
                f"{s['urgency_accuracy']}% | {s['high_urgency_recall']}% | {s['injection_cases_ok']} | {s['note']} |\n")
    return path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["classifier", "agent"], default="classifier")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--note", default="")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    result = run(args.mode, args.limit, args.note)
    path = save(result)
    print("\n" + json.dumps(result["summary"], ensure_ascii=False, indent=2))
    print(f"\nĐã lưu: {path}")


if __name__ == "__main__":
    main()
