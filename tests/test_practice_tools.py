"""Offline tools for personalised practice: replay test (PP-13) and course
tagging merge (PP-9)."""
import csv
import importlib.util
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses look their module up
    spec.loader.exec_module(mod)
    return mod


replay = _load("replay_practice_engine")
tagger = _load("tag_course_items")


def _row(day, items, kind="keyed", etype="unitDrill"):
    return {"exercise_type": etype, "completed_at": f"2026-11-{day:02d}T10:00:00+00:00",
            "answers": {"kind": kind, "items": items}}


def test_parse_reads_keyed_and_spoken_and_skips_old_rows():
    rows = [
        _row(1, [{"item_id": "U_1_3_x|arrSubAnsw|q|ሀ", "correct": True}]),
        _row(2, [{"id": "a1", "verdict": "verified"}, {"id": "a2", "verdict": "rejected"}],
             kind=None, etype="qAndASpoken"),
        {"exercise_type": "unitDrill", "completed_at": "2026-11-03T00:00:00+00:00",
         "answers": {"perQuestion": [True]}},
    ]
    evs = replay.parse(rows)
    assert [e.item for e in evs] == ["U_1_3_x|arrSubAnsw|q|ሀ", "speech:a1"]


def test_metrics_basics():
    assert replay.auc([0.9, 0.1], [1, 0]) == 1.0
    assert replay.auc([0.5], [1]) is None
    assert replay.log_loss([0.5, 0.5], [1, 0]) == pytest.approx(0.6931, abs=1e-3)


def test_replay_scores_only_repeat_answers_and_learns():
    # One item answered wrong then right, repeatedly over days: every model
    # should predict above chance by the end, and repeats are what get scored.
    rows = [_row(d, [{"item_id": "s|arrSubAnsw|q|ሀ", "correct": d > 2}]) for d in range(1, 12)]
    res = replay.replay(replay.parse(rows))
    assert res["n"] == 10
    for m in ("random", "sm2", "fsrs", "strength"):
        assert res[m]["log_loss"] > 0
    assert res["strength"]["log_loss"] < res["random"]["log_loss"]


def test_collect_words_and_merge_only_approved(tmp_path):
    units = tmp_path / "units"
    units.mkdir()
    (units / "U_1.json").write_text(json.dumps({"x": "ሰላም ሰላም ቤት", "y": "abc"}), encoding="utf-8")
    counts = tagger.collect_words(units)
    assert counts == {"ሰላም": 2, "ቤት": 1}

    sheet = tmp_path / "s.csv"
    with sheet.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["word", "count", "lemma", "root", "features", "approved"])
        w.writeheader()
        w.writerow({"word": "ሰላም", "count": 2, "lemma": "ሰላም", "root": "ስ-ል-ም",
                    "features": "noun; greeting", "approved": "yes"})
        w.writerow({"word": "ቤት", "count": 1, "lemma": "ቤት", "root": "", "features": "", "approved": ""})
    out = tmp_path / "practice_tags.json"
    assert tagger.merge(sheet, "Reviewer", out) == 1
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["reviewed_by"] == "Reviewer"
    assert doc["words"]["ሰላም"]["features"] == ["noun", "greeting"]
    assert "ቤት" not in doc["words"]
