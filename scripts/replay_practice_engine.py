"""Offline replay test for the personalised practice engine (PP-13, plan §10).

Replays a student export of ``app.exercise_result`` rows in time order and
scores how well each model predicts the NEXT answer to an item, before seeing
it. Ship the engine only if FSRS and the strength model beat both baselines on
Tauka's own data.

Models compared (the strength model mirrors
tauka/lib/src/services/practice/practice_engine.dart):

  random    running global success rate
  sm2       SM-2 interval as a recall probability, R = 0.9 ** (t / I)
  fsrs      FSRS-4.5 retrievability
  strength  Elo-style item + component strength

Metrics: log-loss (lower is better), AUC (higher is better), and calibration
(mean predicted vs actual in five bins).

Usage:
  uv run python scripts/replay_practice_engine.py rows.json
where rows.json is a list of exercise_result rows (unit_id, exercise_type,
answers, completed_at, submitted_at) — export them yourself; this script reads
no database.
"""
from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, field
from datetime import datetime

W = [0.4872, 1.4003, 3.7145, 13.8206, 5.1618, 1.2298, 0.8975, 0.031, 1.6474,
     0.1367, 1.0461, 2.1072, 0.0793, 0.3246, 1.587, 0.2272, 2.8755]
DECAY, FACTOR = -0.5, 19 / 81
SPOKEN = {"pronunciationSpoken", "qAndASpoken"}


@dataclass
class Ev:
    item: str
    correct: bool
    at: datetime
    attempt: int = 1


def parse(rows: list[dict]) -> list[Ev]:
    out: list[Ev] = []
    for r in rows:
        a = r.get("answers") or {}
        items = a.get("items") if isinstance(a, dict) else None
        if not isinstance(items, list):
            continue
        ts = r.get("completed_at") or r.get("submitted_at")
        try:
            at = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        except ValueError:
            continue
        if a.get("kind") == "keyed":
            for it in items:
                if isinstance(it, dict) and it.get("item_id"):
                    out.append(Ev(it["item_id"], bool(it.get("correct")), at))
        elif r.get("exercise_type") in SPOKEN:
            for it in items:
                if isinstance(it, dict) and it.get("verdict") in ("verified", "wrongItem"):
                    out.append(Ev(f"speech:{it.get('id')}", it["verdict"] == "verified",
                                  at, int(it.get("attempt") or 1)))
    out.sort(key=lambda e: e.at)
    return out


def tags_of(item: str) -> set[str]:
    segs = item.split("|")
    tags = set()
    if len(segs) >= 4:
        tags.add(f"type:{segs[1]}")
        for ch in segs[-1]:
            cp = ord(ch)
            if 0x1200 <= cp <= 0x135A:
                tags.add(f"letter:{(cp - 0x1200) // 8}")
    return tags


# ── models ────────────────────────────────────────────────────

@dataclass
class Fsrs:
    cards: dict = field(default_factory=dict)

    def predict(self, e: Ev) -> float | None:
        c = self.cards.get(e.item)
        if not c:
            return None
        t = max(0.0, (e.at - c["last"]).total_seconds() / 86400)
        return (1 + FACTOR * t / c["s"]) ** DECAY

    def update(self, e: Ev) -> None:
        g = 1 if not e.correct else (2 if e.attempt > 1 else 3)
        d0 = lambda x: min(10, max(1, W[4] - (x - 3) * W[5]))  # noqa: E731
        c = self.cards.get(e.item)
        if not c:
            self.cards[e.item] = {"s": W[g - 1], "d": d0(g), "last": e.at}
            return
        r = self.predict(e) or 0.9
        d = min(10, max(1, W[7] * d0(3) + (1 - W[7]) * (c["d"] - W[6] * (g - 3))))
        if g == 1:
            s = W[11] * d ** -W[12] * ((c["s"] + 1) ** W[13] - 1) * math.exp(W[14] * (1 - r))
        else:
            s = c["s"] * (1 + math.exp(W[8]) * (11 - d) * c["s"] ** -W[9]
                          * (math.exp(W[10] * (1 - r)) - 1) * (W[15] if g == 2 else 1))
        self.cards[e.item] = {"s": max(0.1, s), "d": d, "last": e.at}


@dataclass
class Sm2:
    cards: dict = field(default_factory=dict)

    def predict(self, e: Ev) -> float | None:
        c = self.cards.get(e.item)
        if not c:
            return None
        t = (e.at - c["last"]).total_seconds() / 86400
        return 0.9 ** (t / max(c["i"], 0.01))

    def update(self, e: Ev) -> None:
        c = self.cards.get(e.item) or {"i": 1.0, "ef": 2.5, "n": 0, "last": e.at}
        q = 4 if e.correct else 1
        c["ef"] = max(1.3, c["ef"] + 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
        if not e.correct:
            c["n"], c["i"] = 0, 1.0
        else:
            c["n"] += 1
            c["i"] = 1.0 if c["n"] == 1 else (6.0 if c["n"] == 2 else c["i"] * c["ef"])
        c["last"] = e.at
        self.cards[e.item] = c


@dataclass
class Strength:
    item: dict = field(default_factory=dict)
    comp: dict = field(default_factory=dict)
    ni: dict = field(default_factory=dict)
    nc: dict = field(default_factory=dict)

    def p(self, it: str) -> float:
        known = [self.comp[t] for t in tags_of(it) if t in self.comp]
        cm = sum(known) / len(known) if known else 0.0
        return 1 / (1 + math.exp(-(1.0 + self.item.get(it, 0.0) + cm)))

    def predict(self, e: Ev) -> float:
        return self.p(e.item)

    def update(self, e: Ev) -> None:
        g = (1.0 if e.correct else 0.0) - self.p(e.item)
        n = self.ni.get(e.item, 0)
        self.item[e.item] = self.item.get(e.item, 0.0) + max(0.1, 0.8 / (1 + 0.2 * n)) * g
        self.ni[e.item] = n + 1
        for t in tags_of(e.item):
            k = self.nc.get(t, 0)
            self.comp[t] = self.comp.get(t, 0.0) + max(0.05, 0.3 / (1 + 0.05 * k)) * g
            self.nc[t] = k + 1


# ── metrics ───────────────────────────────────────────────────

def log_loss(ps: list[float], ys: list[int]) -> float:
    eps = 1e-6
    return -sum(y * math.log(max(eps, p)) + (1 - y) * math.log(max(eps, 1 - p))
                for p, y in zip(ps, ys)) / max(1, len(ys))


def auc(ps: list[float], ys: list[int]) -> float | None:
    pos = [p for p, y in zip(ps, ys) if y]
    neg = [p for p, y in zip(ps, ys) if not y]
    if not pos or not neg:
        return None
    wins = sum((1.0 if a > b else 0.5 if a == b else 0.0) for a in pos for b in neg)
    return wins / (len(pos) * len(neg))


def calibration(ps: list[float], ys: list[int], bins: int = 5) -> list[tuple[float, float, int]]:
    out = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        sel = [(p, y) for p, y in zip(ps, ys) if lo <= p < hi or (b == bins - 1 and p == 1)]
        if sel:
            out.append((sum(p for p, _ in sel) / len(sel), sum(y for _, y in sel) / len(sel), len(sel)))
    return out


def replay(evs: list[Ev]) -> dict:
    """Score every model on every answer to an item already seen once."""
    fs, sm, st = Fsrs(), Sm2(), Strength()
    seen: set[str] = set()
    right = total = 0
    preds: dict[str, list[float]] = {"random": [], "sm2": [], "fsrs": [], "strength": []}
    ys: list[int] = []
    for e in evs:
        if e.item in seen:
            preds["random"].append(right / total if total else 0.5)
            preds["sm2"].append(sm.predict(e) or 0.5)
            preds["fsrs"].append(fs.predict(e) or 0.5)
            preds["strength"].append(st.predict(e))
            ys.append(1 if e.correct else 0)
        for m in (fs, sm, st):
            m.update(e)
        seen.add(e.item)
        total += 1
        right += 1 if e.correct else 0
    return {
        name: {"log_loss": log_loss(p, ys), "auc": auc(p, ys), "calibration": calibration(p, ys)}
        for name, p in preds.items()
    } | {"n": len(ys)}


def verdict(res: dict) -> bool:
    """Ship only if both engine models beat both baselines on log-loss."""
    base = min(res["random"]["log_loss"], res["sm2"]["log_loss"])
    return res["n"] > 0 and res["fsrs"]["log_loss"] < base and res["strength"]["log_loss"] < base


def main() -> None:
    rows = json.loads(open(sys.argv[1], encoding="utf-8").read())
    res = replay(parse(rows))
    print(f"Predictions scored: {res['n']}")
    for name in ("random", "sm2", "fsrs", "strength"):
        r = res[name]
        a = "—" if r["auc"] is None else f"{r['auc']:.3f}"
        print(f"  {name:9s} log-loss {r['log_loss']:.4f}   AUC {a}")
    print("Ship:", "YES" if verdict(res) else "NO — the engine does not beat the baselines on this data")


if __name__ == "__main__":
    main()
