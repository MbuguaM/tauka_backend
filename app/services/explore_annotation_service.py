"""Explore annotation v2 (ea-1) — validation and review-first list.

Plan: `personalised-practice-plan.md` §4.5.

Pure functions over data, like `lyric_annotation_service`: no network, no
Supabase, no FastAPI. Parsing reuses `lyric_annotation_service.parse_response`
and the la-1 checks run first, because ea-1 is a superset of la-1 — anything
la-1 rejects, ea-1 rejects.

Two kinds of finding, kept apart on purpose:

* **Hard problems** (§4.5 "hard fail"): structure a machine can verify. They
  make the result not-ok, which drives one retry and then `needs_review`.
* **Soft repairs**: a value outside a closed list, a gap whose surface is not in
  its line, a dictionary id that was not offered. These are *removed or reset*
  rather than failing the whole item — a song with one bad register label is
  still a song worth reviewing — and each removal is reported so the tutor sees
  it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.services.ai_prompts import (
    CONTENT_FLAGS,
    FREQUENCIES,
    GAP_TYPES,
    PARTICLE_FUNCTIONS,
    REGISTERS,
)
from app.services.lyric_annotation_service import validate as validate_la1

MAX_PROSE_CHARS = 2_500


@dataclass
class Ea1Result:
    ok: bool
    lines: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    repairs: list[str] = field(default_factory=list)


def validate_ea1(
    sent: list[dict],
    returned: list[dict],
    toc_notes: set[str] | None = None,
    dictionary_ids: set[str] | None = None,
) -> Ea1Result:
    """Check an ea-1 line list against what was sent.

    ``sent`` is the request's ``[{line_id, text, speaker?}]``.
    """
    texts = [ln.get("text", "") for ln in sent]
    base = validate_la1(texts, returned, toc_notes=toc_notes)
    problems = list(base.problems)
    repairs: list[str] = []
    if len(returned) != len(sent):
        return Ea1Result(False, [], problems, repairs)

    for i, (want, entry) in enumerate(zip(sent, returned)):
        if not isinstance(entry, dict):
            continue
        want_id = want.get("line_id")
        if want_id is not None and entry.get("line_id") != want_id:
            # Line ids anchor timings; a wrong id would attach a gloss to the
            # wrong moment of audio.
            problems.append(
                f"line {i}: line_id {entry.get('line_id')!r} != {want_id!r}")
        _repair_line(i, entry, repairs, dictionary_ids)

    return Ea1Result(not problems, returned, problems, repairs)


def _repair_line(i: int, entry: dict, repairs: list[str],
                 dictionary_ids: set[str] | None) -> None:
    line = entry.get("original_phrase") or ""

    reg = entry.get("register")
    if reg is not None and reg not in REGISTERS:
        repairs.append(f"line {i}: register {reg!r} reset")
        entry["register"] = None

    flags = entry.get("content_flags") or []
    if not isinstance(flags, list):
        flags = []
    kept = [f for f in flags if f in CONTENT_FLAGS]
    if len(kept) != len(flags):
        repairs.append(f"line {i}: unknown content flags dropped")
    entry["content_flags"] = kept

    particles = entry.get("particles") or []
    entry["particles"] = [
        p for p in particles
        if isinstance(p, dict) and p.get("function") in PARTICLE_FUNCTIONS
    ]
    if len(entry["particles"]) != len(particles):
        repairs.append(f"line {i}: particle with unknown function dropped")

    gaps_in = entry.get("gaps") or []
    gaps: list[dict] = []
    for g in gaps_in if isinstance(gaps_in, list) else []:
        if not isinstance(g, dict):
            continue
        if g.get("type") not in GAP_TYPES:
            repairs.append(f"line {i}: gap type {g.get('type')!r} dropped")
            continue
        surface = g.get("surface") or ""
        if not surface or surface not in line:
            repairs.append(f"line {i}: gap surface {surface!r} not in line, dropped")
            continue
        if g.get("frequency") not in FREQUENCIES:
            g["frequency"] = None
        if g.get("type") != "wax_and_gold":
            g.pop("hidden_meaning", None)
        # Every gap starts unreviewed. Only the uploading tutor approves
        # (plan §5.7); nothing from the model can arrive pre-approved.
        g["status"] = "pending"
        g.pop("reviewed_by", None)
        g.pop("reviewed_at", None)
        gaps.append(g)
    entry["gaps"] = gaps

    for w in entry.get("word_breakdown") or []:
        if not isinstance(w, dict):
            continue
        did = w.get("dictionary_id")
        if did is not None and (dictionary_ids is None or str(did) not in dictionary_ids):
            repairs.append(f"line {i}: dictionary_id {did!r} was not offered, removed")
            w["dictionary_id"] = None


def assign_gap_ids(lines: list[dict]) -> None:
    """Give every gap a stable id ``<line_id>-G<n>`` (plan §6.2)."""
    for ln in lines:
        lid = ln.get("line_id") or "L?"
        for n, g in enumerate(ln.get("gaps") or [], start=1):
            g["gap_id"] = f"{lid}-G{n}"


def review_first(lines: list[dict]) -> list[str]:
    """What the tutor should look at first (plan §5.1).

    Computed here, never taken from the model: low-confidence gaps, then
    low-confidence words, then suspected mishearings.
    """
    gaps, words, misheard = [], [], []
    for ln in lines:
        lid = ln.get("line_id") or ""
        for g in ln.get("gaps") or []:
            if g.get("confidence") == "low":
                gaps.append(g.get("gap_id") or lid)
        for n, w in enumerate(ln.get("word_breakdown") or []):
            if not isinstance(w, dict):
                continue
            if w.get("suspected_mishearing"):
                misheard.append(f"{lid}:w{n}")
            elif w.get("confidence") == "low":
                words.append(f"{lid}:w{n}")
    return misheard + gaps + words


def clean_prose(prose: object) -> list[dict]:
    """Keep well-formed prose sections, capped. Interpretation, never drilled."""
    out: list[dict] = []
    if not isinstance(prose, list):
        return out
    for sec in prose:
        if not isinstance(sec, dict) or not isinstance(sec.get("text"), str):
            continue
        out.append({
            "section": str(sec.get("section") or ""),
            "line_ids": [str(x) for x in (sec.get("line_ids") or [])],
            "text": sec["text"][:MAX_PROSE_CHARS],
        })
    return out
