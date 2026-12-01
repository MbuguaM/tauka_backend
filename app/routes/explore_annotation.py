"""POST /ai/explore/annotate — annotate one Explore item (song, clip, any script).

Plan: `personalised-practice-plan.md` §4 (Phase 1, PP-1..PP-4).

Same shape and the same reasons as `/ai/lyrics/annotate` (see that module's
docstring): not `/ai/generate`, its own rate-limit namespace keyed by the
tutor, a pure transformer that never writes the annotation file. Differences:

* **Any Explore content**, with a ``content_type``; lines carry a ``line_id``
  (the timing anchor) and an optional ``speaker``.
* **ea-1 output**, a superset of la-1, validated by
  `explore_annotation_service.validate_ea1`.
* **Provider is a setting** (``EXPLORE_ANNOTATE_PROVIDER`` / ``_MODEL``):
  Gemini or DeepSeek only (D12), so the comparison's winner can be chosen
  without a code change. A request may name the provider only to run the
  comparison (PP-4); anything else is refused.
* **Dictionary candidates come from the client**, which holds the dictionary
  locally — this service does not read tauka-flutter's tables or Storage.
* **The review-first list is computed here**, never taken from the model, and
  every gap leaves with ``status: "pending"``. Only the uploading tutor
  approves (plan §5).

`/ai/lyrics/annotate` (la-1) stays until the wizard is moved over.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.config import settings
from app.dependencies import get_current_user
from app.services.ai_prompts import (
    CONTENT_TYPES,
    EXPLORE_PROMPT_VERSION,
    build_explore_annotate,
)
from app.services.ai_services import (
    EXPLORE_ANNOTATE_DEFAULT_MODEL,
    call_annotate,
    take_last_usage,
)
from app.services.ai_usage_service import log_ai_usage
from app.services.explore_annotation_service import (
    assign_gap_ids,
    clean_prose,
    review_first,
    validate_ea1,
)
from app.services.lyric_annotation_service import parse_response
from app.services.rate_limit_service import check_rate_limit

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_LINES = 200
MAX_LINE_CHARS = 400
ALLOWED_PROVIDERS = ("deepseek", "gemini")
MAX_DEPTH = 3
MIN_SPLIT = 4


class ScriptLine(BaseModel):
    line_id: str = Field(..., min_length=1, max_length=40)
    text: str
    speaker: str | None = Field(default=None, max_length=40)


class DictionaryCandidate(BaseModel):
    id: str
    headword: str


class ExploreAnnotateRequest(BaseModel):
    lines: list[ScriptLine] = Field(..., min_length=1)
    title: str = ""
    content_type: str = "song"
    course_contents: str = ""
    # word -> a few close dictionary entries, looked up by the app from its
    # local dictionary. The model may cite only these ids.
    dictionary_candidates: dict[str, list[DictionaryCandidate]] = {}
    # Comparison runs only (PP-4). Omitted in normal use.
    provider: str | None = None
    model: str | None = None


class ExploreAnnotateResponse(BaseModel):
    lines: list[dict]
    prose_reader: list[dict] = []
    review_first: list[str] = []
    failed_line_ids: list[str] = []
    problems: list[str] = []
    repairs: list[str] = []
    prompt_version: str
    provider: str
    model: str


def _provider_and_model(req: ExploreAnnotateRequest) -> tuple[str, str]:
    provider = (req.provider or settings.explore_annotate_provider or "deepseek").lower()
    if provider not in ALLOWED_PROVIDERS:
        raise HTTPException(422, "provider must be gemini or deepseek")
    if req.model:
        return provider, req.model
    if provider == (settings.explore_annotate_provider or "").lower() and settings.explore_annotate_model:
        return provider, settings.explore_annotate_model
    return provider, EXPLORE_ANNOTATE_DEFAULT_MODEL[provider]


def _candidates_text(cands: dict[str, list[DictionaryCandidate]]) -> tuple[str, set[str]]:
    ids: set[str] = set()
    rows: list[str] = []
    for word, entries in cands.items():
        bits = []
        for e in entries[:5]:
            ids.add(str(e.id))
            bits.append(f"{e.id}={e.headword}")
        if bits:
            rows.append(f"{word}: " + "; ".join(bits))
    return "\n".join(rows), ids


def _toc_notes(course_contents: str) -> set[str] | None:
    """Note coordinates ("4.5") present in the flattened TOC, or None when the
    TOC is empty (then course refs are not checked, as la-1 does)."""
    import re
    found = set(re.findall(r"\b\d+\.\d+(?:\.\d+)?\b", course_contents or ""))
    return found or None


async def _annotate_block(
    lines: list[dict], req: ExploreAnnotateRequest, provider: str, model: str,
    cand_text: str, cand_ids: set[str], user_id: str, depth: int = 0,
) -> tuple[list[dict], list[dict], list[str], list[str]]:
    """One request, halving on overflow. ``(lines, prose, problems, repairs)``."""
    system, user = build_explore_annotate(
        lines, req.title, req.content_type, req.course_contents, cand_text)
    try:
        content, finish = await call_annotate(provider, model, system, user)
    except Exception as exc:                       # noqa: BLE001 - reported
        logger.warning("explore annotate call failed: %s", exc)
        return [], [], [f"provider error: {exc}"], []

    await _record_usage(user_id, provider, model, len(lines))

    truncated = finish == "length"
    if not truncated:
        try:
            entries = parse_response(content)
            prose = _prose_from(content)
        except ValueError as exc:
            return [], [], [f"unparseable: {exc}"], []
        result = validate_ea1(lines, entries, _toc_notes(req.course_contents), cand_ids)
        if result.ok:
            return result.lines, prose, [], result.repairs
        if depth >= MAX_DEPTH or len(lines) <= MIN_SPLIT:
            return [], prose, result.problems, result.repairs
        truncated = True

    if depth >= MAX_DEPTH or len(lines) <= MIN_SPLIT:
        return [], [], ["response truncated and cannot be split further"], []

    mid = len(lines) // 2
    out, prose_all, problems, repairs = [], [], [], []
    for part in (lines[:mid], lines[mid:]):
        got, prose, probs, reps = await _annotate_block(
            part, req, provider, model, cand_text, cand_ids, user_id, depth + 1)
        out.extend(got)
        prose_all.extend(prose)
        problems.extend(probs)
        repairs.extend(reps)
    return out, prose_all, problems, repairs


def _prose_from(content: str) -> list[dict]:
    import json
    from app.services.lyric_annotation_service import _FENCED  # same tolerance
    text = content.strip()
    m = _FENCED.search(text)
    if m:
        text = m.group(1).strip()
    try:
        doc = json.loads(text[text.find("{"):] if "{" in text else text)
    except (json.JSONDecodeError, ValueError):
        return []
    return clean_prose(doc.get("prose_reader")) if isinstance(doc, dict) else []


async def _record_usage(user_id: str, provider: str, model: str, n_lines: int) -> None:
    """Ledger row with ``mode='explore_annotate'`` — content production, which
    the stats page must exclude, exactly like ``lyric_annotate``."""
    usage = take_last_usage()
    try:
        await log_ai_usage(
            user_id=user_id,
            provider=provider,
            model=model,
            mode="explore_annotate",
            usage=usage,
            estimated_total=n_lines * 400,
        )
    except Exception as exc:                       # noqa: BLE001
        logger.warning("ai_usage write failed for explore_annotate: %s", exc)


@router.post("/explore/annotate", response_model=ExploreAnnotateResponse)
async def annotate_explore(
    req: ExploreAnnotateRequest,
    user_id: str = Depends(get_current_user),
):
    if len(req.lines) > MAX_LINES:
        raise HTTPException(413, f"at most {MAX_LINES} lines per request")
    if any(len(ln.text) > MAX_LINE_CHARS for ln in req.lines):
        raise HTTPException(413, "a line exceeds the length cap")
    if req.content_type not in CONTENT_TYPES:
        raise HTTPException(422, f"content_type must be one of {', '.join(CONTENT_TYPES)}")
    ids = [ln.line_id for ln in req.lines]
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "line_id values must be unique")

    provider, model = _provider_and_model(req)

    # The lyric annotation budget, keyed by the tutor: one daily allowance for
    # all content production, never the student chat plan.
    allowed = check_rate_limit(
        user_id,
        tokens=len(" ".join(ln.text for ln in req.lines)) // 2,
        provider="lyric_annotation",
        mode="explore_annotate",
    )
    if not allowed:
        raise HTTPException(429, "annotation budget exhausted for today")

    cand_text, cand_ids = _candidates_text(req.dictionary_candidates)
    sent = [ln.model_dump() for ln in req.lines]
    lines, prose, problems, repairs = await _annotate_block(
        sent, req, provider, model, cand_text, cand_ids, user_id)

    assign_gap_ids(lines)
    got = {ln.get("line_id") for ln in lines}
    return ExploreAnnotateResponse(
        lines=lines,
        prose_reader=prose,
        review_first=review_first(lines),
        failed_line_ids=[i for i in ids if i not in got],
        problems=problems,
        repairs=repairs,
        prompt_version=EXPLORE_PROMPT_VERSION,
        provider=provider,
        model=model,
    )
