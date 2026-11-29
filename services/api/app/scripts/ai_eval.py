"""Evaluate Gemini on synthetic photo, video and audio fixtures, within a spending cap.

    uv run python -m app.scripts.ai_eval --dry-run --max-usd 0.01          # no key, no network
    uv run python -m app.scripts.ai_eval --max-usd 0.50 --out report.md    # paid run, needs GEMINI_API_KEY
    uv run python -m app.scripts.ai_eval --max-usd 0.50 --language zh      # as a Chinese-language user

Each fixture goes through the same analysis function and prompt the pipeline
uses, with the configured models. The report shows, per fixture: whether the
call succeeded, whether the output was valid JSON (the pipeline needs it), which
expected facts appeared, latency, tokens and estimated cost, plus a cost
projection per 1,000 items. Costs come from token counts and the pricing table
in app/ai/usage.py (list prices checked 2026-11-29; recheck when they change).

The cap is checked before every call and the run stops once spending reaches
it, so it can be exceeded by at most one call (each fixture is a few seconds of
media). Nothing is written to the database.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable
from uuid import UUID

from ..ai import usage
from ..config import Settings, get_settings

EVAL_USER = UUID("00000000-0000-0000-0000-00000000e7a1")
DEFAULT_FIXTURES = Path(__file__).resolve().parents[2] / "eval" / "fixtures"

Analyze = Callable[[str, bytes, str, Settings, str], Awaitable[dict[str, Any]]]


def load_manifest(fixtures: Path) -> list[dict[str, Any]]:
    return json.loads((fixtures / "manifest.json").read_text(encoding="utf-8"))["fixtures"]


def score(text: str, expectations: list[list[str]]) -> tuple[list[str], list[str]]:
    """Expectations met (any alternative appears, ignoring case) and those missing."""
    folded = text.casefold()
    matched, missing = [], []
    for alternatives in expectations:
        label = " or ".join(alternatives)
        (matched if any(option.casefold() in folded for option in alternatives) else missing).append(label)
    return matched, missing


async def live_analyze(kind: str, data: bytes, content_type: str, settings: Settings, language: str) -> dict[str, Any]:
    """The pipeline's own analysis call and prompt for this kind of media."""
    from ..ai import analyze_audio_with_gemini, analyze_image_with_vlm, analyze_video_with_gemini
    from ..ai.prompts import (
        build_lifelog_audio_chunk_prompt,
        build_lifelog_image_prompt,
        build_lifelog_video_chunk_prompt,
    )
    from ..user_settings import resolve_language_label

    label = resolve_language_label(language)
    if kind == "photo":
        prompt = build_lifelog_image_prompt(None, language=label)
        return await analyze_image_with_vlm(data, prompt, settings, content_type, user_id=EVAL_USER)
    if kind == "video":
        prompt = build_lifelog_video_chunk_prompt(language=label)
        return await analyze_video_with_gemini(data, prompt, settings, content_type, user_id=EVAL_USER)
    prompt = build_lifelog_audio_chunk_prompt(language=label)
    return await analyze_audio_with_gemini(data, prompt, settings, content_type, user_id=EVAL_USER)


async def dry_run_analyze(kind: str, data: bytes, content_type: str, settings: Settings, language: str) -> dict[str, Any]:
    """No model call: a fixed reply and token counts, to check the harness end to end."""
    usage.log_ai_usage_event(user_id=EVAL_USER, item_id=None, provider="dry-run", model="dry-run", step_name=kind,
                             prompt_tokens=len(data) // 100, output_tokens=50,
                             total_tokens=len(data) // 100 + 50, cost_usd=0.0)
    return {"status": "ok", "raw_text": '{"summary": "dry run"}', "parsed": {"summary": "dry run"}}


@contextmanager
def _capture_usage(events: list[dict[str, Any]]):
    """Collect usage the AI helpers report instead of writing it to the database."""
    original = usage.log_ai_usage_event

    def record(**event: Any) -> None:
        events.append(event)

    usage.log_ai_usage_event = record
    try:
        yield
    finally:
        usage.log_ai_usage_event = original


async def run_eval(
    fixtures: Path, *, max_usd: float, settings: Settings, analyze: Analyze = live_analyze,
    language: str | None = None, dry_run: bool = False,
) -> dict[str, Any]:
    if not math.isfinite(max_usd) or max_usd <= 0:
        raise ValueError("--max-usd must be a finite positive amount")
    results: list[dict[str, Any]] = []
    spent = 0.0
    cost_unknown = False
    for entry in load_manifest(fixtures):
        lang = language or entry.get("language", "en")
        row: dict[str, Any] = {"file": entry["file"], "kind": entry["kind"], "language": lang,
                               "expected": len(entry["expect"])}
        if cost_unknown:
            row.update(status="skipped", note="Stopped because the previous call's cost could not be measured")
            results.append(row)
            continue
        if spent >= max_usd:
            row.update(status="skipped", note=f"spending cap reached (${spent:.4f} of ${max_usd:.2f})")
            results.append(row)
            continue
        fixture = (fixtures / entry["file"]).resolve()
        if not fixture.is_relative_to(fixtures.resolve()):
            raise ValueError("Each fixture must be inside the fixture directory")
        data = fixture.read_bytes()
        events: list[dict[str, Any]] = []
        started = time.perf_counter()
        with _capture_usage(events):
            try:
                response = await analyze(entry["kind"], data, entry["content_type"], settings, lang)
            except Exception as exc:  # a failed call is a result, not a crash
                response = {"status": "error", "error": f"{type(exc).__name__}: {exc}", "raw_text": ""}
        latency = time.perf_counter() - started
        measured = [event.get("cost_usd") for event in events]
        cost = sum(amount for amount in measured if amount is not None)
        cost_unknown = not dry_run and (not measured or any(amount is None for amount in measured))
        spent += cost
        text = response.get("raw_text") or ""
        matched, missing = score(text, entry["expect"])
        row.update(
            status="ok" if response.get("status") == "ok" else "error",
            note=response.get("error") or response.get("reason") or "",
            json_valid=response.get("parsed") is not None,
            matched=matched, missing=missing, latency_s=round(latency, 2),
            prompt_tokens=sum(event.get("prompt_tokens") or 0 for event in events),
            output_tokens=sum(event.get("output_tokens") or 0 for event in events),
            cost_usd=round(cost, 6),
            unpriced=cost_unknown,
            models=sorted({event.get("model") for event in events if event.get("model")}),
            output=text[:4000],
        )
        results.append(row)

    ran = [r for r in results if r["status"] != "skipped"]
    by_kind: dict[str, dict[str, float]] = {}
    for kind in ("photo", "video", "audio"):
        rows = [r for r in ran if r["kind"] == kind]
        if rows:
            by_kind[kind] = {
                "calls": len(rows),
                "avg_latency_s": round(sum(r["latency_s"] for r in rows) / len(rows), 2),
                "avg_cost_usd": round(sum(r["cost_usd"] for r in rows) / len(rows), 6),
                "facts_found": sum(len(r["matched"]) for r in rows),
                "facts_expected": sum(r["expected"] for r in rows),
            }
    return {
        "created_at": datetime.now(UTC).isoformat(),
        "dry_run": dry_run,
        "max_usd": max_usd,
        "language_override": language,
        "models": {"photo": settings.gemini_model, "video": settings.video_understanding_model,
                   "audio": settings.audio_understanding_model},
        "results": results,
        "by_kind": by_kind,
        "totals": {
            "calls": len(ran),
            "cost_usd": round(sum(r["cost_usd"] for r in ran), 6),
            "prompt_tokens": sum(r["prompt_tokens"] for r in ran),
            "output_tokens": sum(r["output_tokens"] for r in ran),
            "facts_found": sum(len(r["matched"]) for r in ran),
            "facts_expected": sum(r["expected"] for r in ran),
            "json_valid": sum(1 for r in ran if r["json_valid"]),
            "unpriced_calls": sum(1 for r in ran if r["unpriced"]),
        },
    }


def render_markdown(report: dict[str, Any]) -> str:
    totals = report["totals"]
    lines = [
        "# Gemini evaluation report",
        "",
        f"{'**Dry run: no model was called; quality is not measured.** ' if report['dry_run'] else ''}"
        f"Run {report['created_at'][:19]}Z. Spending cap ${report['max_usd']:.2f}. "
        f"Models: photo `{report['models']['photo']}`, video `{report['models']['video']}`, "
        f"audio `{report['models']['audio']}`.",
        "",
        f"**{totals['calls']} calls, ${totals['cost_usd']:.4f}, "
        f"{totals['prompt_tokens']:,} input + {totals['output_tokens']:,} output tokens. "
        f"Expected facts found: {totals['facts_found']}/{totals['facts_expected']}. "
        f"Valid JSON: {totals['json_valid']}/{totals['calls']}.**",
        "",
        "| File | Kind | Lang | Status | JSON | Facts | Missing | Latency | Tokens in/out | Cost |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in report["results"]:
        if r["status"] == "skipped":
            lines.append(f"| {r['file']} | {r['kind']} | {r['language']} | skipped: {r['note']} | | | | | | |")
            continue
        status = r["status"] if not r["note"] else f"{r['status']}: {r['note'][:80]}"
        lines.append(
            f"| {r['file']} | {r['kind']} | {r['language']} | {status} | {'yes' if r['json_valid'] else 'no'} "
            f"| {len(r['matched'])}/{r['expected']} | {'; '.join(r['missing']) or '-'} | {r['latency_s']:.1f}s "
            f"| {r['prompt_tokens']:,}/{r['output_tokens']:,} "
            f"| ${r['cost_usd']:.4f}{' (unpriced model)' if r['unpriced'] else ''} |"
        )
    if report["by_kind"]:
        lines += ["", "## By media type", "",
                  "| Kind | Calls | Avg latency | Avg cost | Est. per 1,000 items | Facts found |",
                  "|---|---|---|---|---|---|"]
        for kind, k in report["by_kind"].items():
            lines.append(f"| {kind} | {k['calls']} | {k['avg_latency_s']:.1f}s | ${k['avg_cost_usd']:.4f} "
                         f"| ${k['avg_cost_usd'] * 1000:.2f} | {k['facts_found']}/{k['facts_expected']} |")
        lines += ["", "Per-1,000 estimates scale these short fixtures; real videos and recordings cost "
                  "more per item because cost grows with duration."]
    if totals["unpriced_calls"]:
        lines += ["", f"{totals['unpriced_calls']} calls had missing price or usage data. Only recorded costs are included in the totals."]
    outputs = [r for r in report["results"] if r.get("output")]
    if outputs:
        lines += ["", "## Model outputs", ""]
        for r in outputs:
            lines += [f"<details><summary>{r['file']}</summary>", "", "```", r["output"][:1500], "```", "", "</details>", ""]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--max-usd", type=float, required=True, help="Stop once estimated spend reaches this")
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--language", choices=("en", "zh"), help="Run every fixture in this language")
    parser.add_argument("--out", type=Path, help="Write the Markdown report here (default: stdout)")
    parser.add_argument("--json", type=Path, help="Also write the full results as JSON")
    parser.add_argument("--dry-run", action="store_true", help="Do not call any model")
    args = parser.parse_args(argv)
    if not math.isfinite(args.max_usd) or args.max_usd <= 0:
        parser.error("--max-usd must be a finite positive amount")

    settings = get_settings()
    analyze: Analyze = dry_run_analyze
    if not args.dry_run:
        if not settings.gemini_api_key:
            print("Set GEMINI_API_KEY for a paid run, or use --dry-run.", file=sys.stderr)
            return 2
        models = {settings.gemini_model, settings.video_understanding_model, settings.audio_understanding_model}
        unpriced = sorted(model for model in models if usage.estimate_cost_usd(model, 0, 0) is None)
        if unpriced:
            print("Add pricing before a paid evaluation for: " + ", ".join(unpriced), file=sys.stderr)
            return 2
        # Evaluate the configured Gemini models even if a provider is switched off locally.
        settings = settings.model_copy(update={"vlm_provider": "gemini", "video_understanding_provider": "gemini",
                                               "audio_understanding_provider": "gemini"})
        analyze = live_analyze
    report = asyncio.run(run_eval(args.fixtures, max_usd=args.max_usd, settings=settings, analyze=analyze,
                                  language=args.language, dry_run=args.dry_run))
    markdown = render_markdown(report)
    if args.out:
        args.out.write_text(markdown, encoding="utf-8")
    else:
        print(markdown)
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
