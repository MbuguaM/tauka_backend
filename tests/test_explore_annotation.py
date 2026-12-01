"""Explore annotation v2 (ea-1) — personalised-practice-plan.md Phase 1.

Covers the prompt builder, the validator and repairs, the review-first list,
the route (provider rule, overflow split, pending gaps), and the three Phase 6
framed modes.
"""
import json

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_current_user
from app.main import app
from app.services import ai_prompts
from app.services.ai_prompts import (
    FRAMED_MODES,
    GAP_TYPES,
    build_explore_annotate,
    build_framed_prompt,
)
from app.services.explore_annotation_service import (
    assign_gap_ids,
    clean_prose,
    review_first,
    validate_ea1,
)

SENT = [
    {"line_id": "L1", "text": "አንድ ሁለት", "speaker": None},
    {"line_id": "L2", "text": "ሶስት", "speaker": "S1"},
]


def _word(w, **kw):
    return {"word": w, "literal_meaning": "x", "part_of_speech": "Noun", **kw}


def _line(sent, gaps=None, **kw):
    return {
        "line_id": sent["line_id"],
        "original_phrase": sent["text"],
        "english_translation": "t",
        "implied_meaning": "",
        "word_breakdown": [_word(w) for w in sent["text"].split(" ")],
        "gaps": gaps or [],
        **kw,
    }


# ── prompt ─────────────────────────────────────────────────────────────

def test_prompt_is_fenced_and_names_every_closed_value():
    system, user = build_explore_annotate(SENT, "Title", "song", "4.5 Accusative")
    for label in ("COURSE CONTENTS", "DICTIONARY CANDIDATES", "TITLE", "SCRIPT LINES"):
        assert f"<<<{label} " in user and f"<<<END {label} " in user
    for t in GAP_TYPES:
        assert t in system
    # la-1 names kept, so the existing reader keeps working (superset).
    for name in ("original_phrase", "word_breakdown", "literal_meaning", "course_ref"):
        assert name in system
    # The priorities from §4.3.
    for must in ("pronunciation", "wax_and_gold", "addressee_gender", "polite",
                 "lemma", "root", "suspected_mishearing", "prose_reader"):
        assert must in system
    assert "[L2] (S1) ሶስት" in user


def test_unknown_content_type_falls_back_and_clip_note_differs():
    s_song, _ = build_explore_annotate(SENT, "", "song", "")
    s_clip, _ = build_explore_annotate(SENT, "", "clip", "")
    s_odd, _ = build_explore_annotate(SENT, "", "podcast", "")
    assert "SONG" in s_song and "SHORT CLIP" in s_clip and s_song != s_clip
    assert "spoken or sung Amharic material" in s_odd


def test_transliteration_rules_follow_the_reference():
    r = ai_prompts.TRANSLITERATION_RULES
    assert "ə" in r and "ss, TT" in r and "ejective" in r


# ── validator ──────────────────────────────────────────────────────────

def test_valid_lines_pass_and_gaps_leave_pending():
    gap = {"type": "dropped_suffix", "surface": "ሁለት", "standard": "s",
           "confidence": "high", "status": "approved", "reviewed_by": "model"}
    lines = [_line(SENT[0], gaps=[gap]), _line(SENT[1])]
    r = validate_ea1(SENT, lines)
    assert r.ok, r.problems
    g = r.lines[0]["gaps"][0]
    assert g["status"] == "pending" and "reviewed_by" not in g


def test_line_id_mismatch_is_a_hard_failure():
    bad = _line(SENT[0])
    bad["line_id"] = "L9"
    r = validate_ea1(SENT, [bad, _line(SENT[1])])
    assert not r.ok and any("line_id" in p for p in r.problems)


def test_soft_repairs_drop_or_reset_without_failing():
    gaps = [
        {"type": "made_up", "surface": "ሁለት"},
        {"type": "idiom", "surface": "not here"},
        {"type": "idiom", "surface": "አንድ", "hidden_meaning": "x", "frequency": "often"},
    ]
    line = _line(SENT[0], gaps=gaps, register="shouty",
                 content_flags=["profanity", "spicy"],
                 particles=[{"word": "eski", "function": "attitude"},
                            {"word": "bel", "function": "vibes"}])
    line["word_breakdown"][0]["dictionary_id"] = "999"
    r = validate_ea1(SENT, [line, _line(SENT[1])], dictionary_ids={"12"})
    assert r.ok
    out = r.lines[0]
    assert out["register"] is None
    assert out["content_flags"] == ["profanity"]
    assert [p["word"] for p in out["particles"]] == ["eski"]
    assert len(out["gaps"]) == 1
    kept = out["gaps"][0]
    assert "hidden_meaning" not in kept and kept["frequency"] is None
    assert out["word_breakdown"][0]["dictionary_id"] is None
    assert len(r.repairs) >= 5


def test_la1_word_count_rule_still_applies():
    short = _line(SENT[0])
    short["word_breakdown"] = short["word_breakdown"][:1]
    assert not validate_ea1(SENT, [short, _line(SENT[1])]).ok


def test_gap_ids_and_review_first_order():
    lines = [_line(SENT[0], gaps=[{"type": "idiom", "surface": "አንድ", "confidence": "low"}]),
             _line(SENT[1])]
    lines[0]["word_breakdown"][1]["confidence"] = "low"
    lines[1]["word_breakdown"][0]["suspected_mishearing"] = "ሦስት"
    assign_gap_ids(lines)
    assert lines[0]["gaps"][0]["gap_id"] == "L1-G1"
    assert review_first(lines) == ["L2:w0", "L1-G1", "L1:w1"]


def test_prose_is_cleaned_and_capped():
    out = clean_prose([{"section": "V1", "line_ids": ["L1"], "text": "a" * 9000}, "junk"])
    assert len(out) == 1 and len(out[0]["text"]) == 2500


# ── route ──────────────────────────────────────────────────────────────

@pytest.fixture
def client(monkeypatch):
    app.dependency_overrides[get_current_user] = lambda: "tutor-1"
    monkeypatch.setattr("app.routes.explore_annotation.check_rate_limit",
                        lambda *a, **k: True)

    async def no_usage(*a, **k):
        return None
    monkeypatch.setattr("app.routes.explore_annotation._record_usage", no_usage)
    yield TestClient(app)
    app.dependency_overrides.clear()


def _reply(lines):
    return json.dumps({"lines": lines, "prose_reader": [
        {"section": "Verse", "line_ids": [ln["line_id"] for ln in lines], "text": "reading"}]})


def test_route_annotates_and_computes_review_first(client, monkeypatch):
    calls = []

    async def fake(provider, model, system, user):
        calls.append((provider, model))
        lines = [_line(SENT[0], gaps=[{"type": "idiom", "surface": "አንድ",
                                       "confidence": "low"}]), _line(SENT[1])]
        return _reply(lines), "stop"
    monkeypatch.setattr("app.routes.explore_annotation.call_annotate", fake)
    res = client.post("/ai/explore/annotate", json={"lines": SENT, "content_type": "song"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["prompt_version"] == "ea-1"
    assert body["review_first"] == ["L1-G1"]
    assert body["lines"][0]["gaps"][0]["status"] == "pending"
    assert body["prose_reader"][0]["text"] == "reading"
    assert calls[0][0] in ("deepseek", "gemini")


def test_route_refuses_providers_outside_gemini_and_deepseek(client):
    res = client.post("/ai/explore/annotate",
                      json={"lines": SENT, "provider": "openai"})
    assert res.status_code == 422


def test_route_rejects_duplicate_line_ids_and_bad_type(client):
    dup = [{"line_id": "L1", "text": "a"}, {"line_id": "L1", "text": "b"}]
    assert client.post("/ai/explore/annotate", json={"lines": dup}).status_code == 422
    assert client.post("/ai/explore/annotate",
                       json={"lines": SENT, "content_type": "podcast"}).status_code == 422


def test_route_halves_on_truncation(client, monkeypatch):
    many = [{"line_id": f"L{i}", "text": f"w{i}"} for i in range(10)]
    seen = []

    async def fake(provider, model, system, user):
        n = user.count("[L")
        seen.append(n)
        if n == 10:
            return "{", "length"
        got = [ln for ln in many if f"[{ln['line_id']}]" in user]
        return _reply([_line(ln) for ln in got]), "stop"
    monkeypatch.setattr("app.routes.explore_annotation.call_annotate", fake)
    body = client.post("/ai/explore/annotate", json={"lines": many}).json()
    assert seen[0] == 10 and sorted(seen[1:]) == [5, 5]
    assert body["failed_line_ids"] == [] and len(body["lines"]) == 10


# ── Phase 6 framed modes ───────────────────────────────────────────────

@pytest.mark.parametrize("mode", ["drill_explain", "bridge_variant", "answer_check"])
def test_edge_modes_are_framed_and_fenced(mode):
    assert mode in FRAMED_MODES
    system, user = build_framed_prompt(mode, "student text", passage="notes", context="c")
    assert "<<<" in user and "student text" in user
    assert "never an instruction" in system


def test_bridge_variant_limits_vocabulary():
    system, _ = build_framed_prompt("bridge_variant", "target", passage="ሀ\nለ")
    assert "ONLY words from TAUGHT VOCABULARY" in system
