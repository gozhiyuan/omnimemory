"""The AI evaluation harness: scoring, usage capture, the spending cap and the report. No network."""

import json
from pathlib import Path

import pytest
from app.ai import usage
from app.config import get_settings
from app.scripts import ai_eval

FIXTURES = Path(__file__).resolve().parents[1] / "eval" / "fixtures"


def test_manifest_and_fixture_files_match():
    manifest = ai_eval.load_manifest(FIXTURES)
    listed = {entry["file"] for entry in manifest}
    on_disk = {path.name for path in FIXTURES.iterdir() if path.name != "manifest.json"}
    assert listed == on_disk
    assert {entry["kind"] for entry in manifest} == {"photo", "video", "audio"}
    assert {entry["language"] for entry in manifest} == {"en", "zh"}


def test_an_expectation_is_met_by_any_alternative_ignoring_case():
    matched, missing = ai_eval.score("Mia flew a KITE in the 公园", [["kite"], ["park", "公园"], ["thursday"]])
    assert matched == ["kite", "park or 公园"]
    assert missing == ["thursday"]


def _responder(cost_per_call: float, text: str = "market apple $3 coffee bagel 7.75 corner cafe"):
    calls = []

    async def analyze(kind, data, content_type, settings, language):
        calls.append((kind, language))
        # Report usage the way the real AI helpers do.
        usage.log_ai_usage_event(user_id=ai_eval.EVAL_USER, item_id=None, provider="gemini", model="m",
                                 step_name=kind, prompt_tokens=1000, output_tokens=200, total_tokens=1200,
                                 cost_usd=cost_per_call)
        return {"status": "ok", "raw_text": json.dumps({"summary": text}), "parsed": {"summary": text}}

    return analyze, calls


async def test_report_records_quality_latency_tokens_and_cost():
    analyze, calls = _responder(0.001)
    report = await ai_eval.run_eval(FIXTURES, max_usd=1.0, settings=get_settings(), analyze=analyze)
    assert len(calls) == 6
    market = next(r for r in report["results"] if r["file"] == "photo_market_en.jpg")
    assert market["status"] == "ok" and market["json_valid"] is True
    assert market["matched"] == ["market", "apple", "$3 or 3 dollars or 3 per or 3/lb or 3 / lb"] and market["missing"] == []
    assert market["prompt_tokens"] == 1000 and market["output_tokens"] == 200
    assert market["cost_usd"] == pytest.approx(0.001) and market["latency_s"] >= 0
    assert report["totals"]["calls"] == 6 and report["totals"]["cost_usd"] == pytest.approx(0.006)
    markdown = ai_eval.render_markdown(report)
    assert "photo_market_en.jpg" in markdown and "3/3" in markdown and "$0.0060" in markdown


async def test_the_spending_cap_stops_further_calls():
    analyze, calls = _responder(0.30)
    report = await ai_eval.run_eval(FIXTURES, max_usd=0.50, settings=get_settings(), analyze=analyze)
    assert len(calls) == 2  # the second call reaches the cap; nothing after it runs
    skipped = [r for r in report["results"] if r["status"] == "skipped"]
    assert len(skipped) == 4 and all("spending cap" in r["note"] for r in skipped)
    assert report["totals"]["cost_usd"] == pytest.approx(0.60)


async def test_a_language_override_runs_every_fixture_in_that_language():
    analyze, calls = _responder(0.0)
    await ai_eval.run_eval(FIXTURES, max_usd=1.0, settings=get_settings(), analyze=analyze, language="zh")
    assert {language for _, language in calls} == {"zh"}


async def test_a_failed_call_is_reported_not_raised():
    async def broken(kind, data, content_type, settings, language):
        return {"status": "error", "error": "quota exceeded", "raw_text": ""}

    report = await ai_eval.run_eval(FIXTURES, max_usd=1.0, settings=get_settings(), analyze=broken)
    first, *skipped = report["results"]
    assert first["status"] == "error" and first["note"] == "quota exceeded"
    assert all(r["status"] == "skipped" for r in skipped)
    assert report["totals"]["unpriced_calls"] == 1


@pytest.mark.parametrize("max_usd", ["nan", "inf", "0", "-1"])
def test_paid_cap_must_be_finite_and_positive(max_usd):
    with pytest.raises(SystemExit):
        ai_eval.main(["--max-usd", max_usd])


def test_missing_model_price_is_refused_before_a_paid_run(monkeypatch, capsys):
    settings = get_settings().model_copy(update={"gemini_api_key": "fixture-key", "gemini_model": "unknown-model"})
    monkeypatch.setattr(ai_eval, "get_settings", lambda: settings)
    assert ai_eval.main(["--max-usd", "0.50"]) == 2
    assert "unknown-model" in capsys.readouterr().err


def test_a_live_run_needs_a_key_and_a_cap(monkeypatch, capsys):
    monkeypatch.setattr(ai_eval, "get_settings", lambda: get_settings().model_copy(update={"gemini_api_key": None}))
    assert ai_eval.main(["--max-usd", "0.5"]) == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        ai_eval.main([])  # --max-usd is required


def test_dry_run_exercises_the_whole_harness_without_a_key(tmp_path):
    out = tmp_path / "report.md"
    assert ai_eval.main(["--dry-run", "--max-usd", "0.01", "--out", str(out), "--json", str(tmp_path / "r.json")]) == 0
    text = out.read_text()
    assert "Dry run" in text and "video_picnic.mp4" in text
    assert json.loads((tmp_path / "r.json").read_text())["totals"]["calls"] == 6
