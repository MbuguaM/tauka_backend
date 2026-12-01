"""Course tagging pass (PP-9, personalised-practice-plan.md §6.3, D10).

AI suggests, ONE named reviewer checks everything. Two steps:

1. Suggest — collect every Ethiopic word in the course's drill answers, ask
   Gemini or DeepSeek (D12) for its dictionary form, root and grammatical
   features, and write a review sheet:

     uv run python scripts/tag_course_items.py suggest \
         --units "../Course creator/units" --provider deepseek --out tags_review.csv

2. Merge — after the reviewer has checked the sheet (edit any cell; put
   ``yes`` in ``approved`` for every row to keep), build the file the app reads:

     uv run python scripts/tag_course_items.py merge \
         --sheet tags_review.csv --reviewer "<name>" --out practice_tags.json

   Upload ``practice_tags.json`` to the course folder as
   ``courses/<courseId>/practice_tags.json`` (the app's PracticeStore reads it
   from there; absent, the engine runs on Fidel and drill-type tags only).

Only approved rows are written. Nothing here touches Supabase.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import pathlib
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

ETHIOPIC_WORD = re.compile(r"[ሀ-፿]+")
BATCH = 150


def collect_words(units_dir: pathlib.Path) -> dict[str, int]:
    """Every Ethiopic word in the unit files, with how often it occurs."""
    counts: dict[str, int] = {}

    def walk(o) -> None:
        # Parsed, not grepped: a file written with escaped Unicode (ሰ)
        # holds no Ethiopic bytes for a regex over the raw text to find.
        if isinstance(o, str):
            for w in ETHIOPIC_WORD.findall(o):
                counts[w] = counts.get(w, 0) + 1
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for f in sorted(units_dir.glob("*.json")):
        walk(json.loads(f.read_text(encoding="utf-8")))
    return counts


def build_prompt(words: list[str]) -> tuple[str, str]:
    from app.services.ai_prompts import _fence, _nonce, _system  # same fence
    nonce = _nonce()
    task = (
        'return ONLY a JSON object {"words": {"<word>": {"lemma": "...", '
        '"root": "...", "features": ["..."]}}} for every word in WORDS. lemma is '
        "the dictionary (citation) form in Ethiopic script; root the consonant "
        "root in Ethiopic letters separated by hyphens, or null for a word "
        "without one; features short English grammar labels such as "
        '"definite", "plural", "1sg subject", "past", "negative", "object '
        'suffix 3sm". Use null where unsure; never guess.'
    )
    return _system(nonce, task), _fence(nonce, "WORDS", "\n".join(words))


async def suggest(units: pathlib.Path, provider: str, model: str, out: pathlib.Path) -> None:
    from app.services.ai_services import EXPLORE_ANNOTATE_DEFAULT_MODEL, call_annotate
    from app.services.lyric_annotation_service import parse_response  # noqa: F401

    counts = collect_words(units)
    words = sorted(counts, key=lambda w: -counts[w])
    model = model or EXPLORE_ANNOTATE_DEFAULT_MODEL[provider]
    rows = []
    for i in range(0, len(words), BATCH):
        batch = words[i:i + BATCH]
        system, user = build_prompt(batch)
        print(f"{i + len(batch)}/{len(words)} words…", flush=True)
        try:
            content, _ = await call_annotate(provider, model, system, user)
            start = content.find("{")
            got = json.loads(content[start:]).get("words", {}) if start >= 0 else {}
        except Exception as exc:  # noqa: BLE001 - recorded per row
            print(f"  batch failed: {exc}")
            got = {}
        for w in batch:
            g = got.get(w) or {}
            rows.append({
                "word": w, "count": counts[w],
                "lemma": g.get("lemma") or "", "root": g.get("root") or "",
                "features": "; ".join(g.get("features") or []),
                "approved": "",
            })
    with out.open("w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=["word", "count", "lemma", "root", "features", "approved"])
        wr.writeheader()
        wr.writerows(rows)
    print(f"Wrote {out}: one reviewer checks every row, then run `merge`.")


def merge(sheet: pathlib.Path, reviewer: str, out: pathlib.Path) -> int:
    words = {}
    with sheet.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if (row.get("approved") or "").strip().lower() not in ("yes", "y", "1", "true"):
                continue
            words[row["word"]] = {
                "lemma": row.get("lemma") or None,
                "root": row.get("root") or None,
                "features": [x.strip() for x in (row.get("features") or "").split(";") if x.strip()],
            }
    doc = {
        "version": 1,
        "reviewed_by": reviewer,
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
        "words": words,
    }
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Wrote {out} with {len(words)} approved words.")
    return len(words)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("suggest")
    s.add_argument("--units", required=True)
    s.add_argument("--provider", choices=["deepseek", "gemini"], default="deepseek")
    s.add_argument("--model", default="")
    s.add_argument("--out", default="tags_review.csv")
    m = sub.add_parser("merge")
    m.add_argument("--sheet", required=True)
    m.add_argument("--reviewer", required=True)
    m.add_argument("--out", default="practice_tags.json")
    a = ap.parse_args()
    if a.cmd == "suggest":
        asyncio.run(suggest(pathlib.Path(a.units), a.provider, a.model, pathlib.Path(a.out)))
    else:
        merge(pathlib.Path(a.sheet), a.reviewer, pathlib.Path(a.out))


if __name__ == "__main__":
    main()
