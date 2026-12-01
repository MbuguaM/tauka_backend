"""Compare Gemini and DeepSeek on Explore annotation (PP-4, plan §4.7, D12).

Runs the ea-1 prompt on a few items with each provider and writes, for a tutor
to score:

  <out>/<item>.<provider>.json   the raw validated output
  <out>/scoresheet.csv           one row per item x provider, blank score columns

Usage (from tauka_py_backend/, with GEMINI_API_KEY and DEEPSEEK_API_KEY set):

  uv run python scripts/compare_annotation_providers.py \
      --items "../Course creator/explore_items_normalised/song_a.json" ... \
      --toc toc.txt --out compare_out \
      [--gemini-model gemini-2.5-flash] [--deepseek-model deepseek-chat]

An item file is either an Explore lyric file (``{"lines": [{"original_phrase":
...}]}`` or a list of such lines) or ``{"lines": [{"line_id", "text",
"speaker"}]}``. It costs real API calls: two or three items is enough (§4.7).
Nothing here writes to Supabase or Storage.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.services.ai_prompts import build_explore_annotate  # noqa: E402
from app.services.ai_services import call_annotate  # noqa: E402
from app.services.explore_annotation_service import (  # noqa: E402
    assign_gap_ids,
    review_first,
    validate_ea1,
)
from app.services.lyric_annotation_service import parse_response  # noqa: E402

SCORE_COLUMNS = [
    "gloss_accuracy_1to5", "standard_forms_1to5", "idioms_and_wax_gold_1to5",
    "pronunciation_1to5", "register_and_address_1to5", "would_publish_after_edits_yes_no",
    "notes",
]


def load_lines(path: pathlib.Path) -> list[dict]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    raw = doc.get("lines") if isinstance(doc, dict) else doc
    out = []
    for i, ln in enumerate(raw or []):
        text = ln.get("text") or ln.get("original_phrase") or ""
        if not text.strip():
            continue
        out.append({"line_id": ln.get("line_id") or f"L{i + 1:03d}",
                    "text": text, "speaker": ln.get("speaker")})
    return out


async def run_one(provider: str, model: str, lines: list[dict], title: str,
                  ctype: str, toc: str) -> dict:
    system, user = build_explore_annotate(lines, title, ctype, toc)
    content, finish = await call_annotate(provider, model, system, user)
    try:
        entries = parse_response(content)
    except ValueError as exc:
        return {"error": str(exc), "finish": finish}
    res = validate_ea1(lines, entries)
    assign_gap_ids(res.lines)
    gaps = sum(len(ln.get("gaps") or []) for ln in res.lines if isinstance(ln, dict))
    return {"ok": res.ok, "finish": finish, "problems": res.problems,
            "repairs": res.repairs, "gaps": gaps,
            "review_first": review_first(res.lines), "lines": res.lines}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", nargs="+", required=True)
    ap.add_argument("--toc", default="")
    ap.add_argument("--out", default="compare_out")
    ap.add_argument("--content-type", default="song")
    ap.add_argument("--gemini-model", default="gemini-2.5-flash")
    ap.add_argument("--deepseek-model", default="deepseek-chat")
    a = ap.parse_args()

    toc = pathlib.Path(a.toc).read_text(encoding="utf-8") if a.toc else ""
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for item in a.items:
        p = pathlib.Path(item)
        lines = load_lines(p)
        for provider, model in (("gemini", a.gemini_model), ("deepseek", a.deepseek_model)):
            print(f"{p.stem}: {provider} ({model}) on {len(lines)} lines…", flush=True)
            try:
                result = await run_one(provider, model, lines, p.stem, a.content_type, toc)
            except Exception as exc:  # noqa: BLE001 - reported in the sheet
                result = {"error": str(exc)}
            (out / f"{p.stem}.{provider}.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            rows.append({"item": p.stem, "provider": provider, "model": model,
                         "valid": result.get("ok"), "gaps_found": result.get("gaps"),
                         "flagged_for_review": len(result.get("review_first") or []),
                         "error": result.get("error", ""),
                         **{c: "" for c in SCORE_COLUMNS}})
    with (out / "scoresheet.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {out / 'scoresheet.csv'}: give it to a tutor to score.")


if __name__ == "__main__":
    asyncio.run(main())
