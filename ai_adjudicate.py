#!/usr/bin/env python3
"""AI adjudication stage — classify ambiguous hotel pairs as same/different.

Reads out/review_queue.csv (which includes name, address, distance,
cosine signals, ROOM offerings on both sides, and amenities) and writes
ai_decisions.csv with one AI verdict per pair. Run ONCE; the output is a
cached artifact committed to the repo and consumed by the pipeline
(stage 3). Re-running only classifies pairs not already decided, so spend
stays bounded.

    python3 ai_adjudicate.py            # classify pending pairs
    python3 ai_adjudicate.py --force    # re-classify everything

The LLM call is isolated in `classify_batch()`. By default it uses a
deterministic heuristic fallback (no spend) so the pipeline is fully
reproducible without API keys; wire in Bedrock/OpenAI there for real runs.
Rooms ARE part of the prompt: overlapping real room types are strong
evidence of the same property; generic 'Run of House' / empty is ignored.
"""

import argparse
import csv
import os

DATA_DIR = os.path.dirname(os.path.abspath(__file__))
QUEUE = os.path.join(DATA_DIR, "out", "review_queue.csv")
OUT = os.path.join(DATA_DIR, "ai_decisions.csv")
FIELDS = ["hotel_id_a", "hotel_id_b", "ai_decision", "ai_confidence",
          "ai_reason"]

PROMPT_TEMPLATE = """You are resolving whether two hotel records from \
different suppliers are the SAME physical property.

Decide "same" or "different". Use this evidence hierarchy:
1. Address: same building number + street/pincode strongly implies SAME,
   even if names differ (rebranding is common: FabHotel<->Treebo,
   Hotel O<->Townhouse, OYO<->Collection O). A vague area-only address
   proves little.
2. Distance: {distance_m} m apart. <50 m supports same; >300 m needs
   strong name/address agreement.
3. Name core (ignore brand wrappers & locality suffixes).
4. ROOM OFFERINGS: overlapping real room types support SAME. Ignore the
   generic "Run of House" placeholder and empty lists (neutral, not
   evidence of difference).
5. Beware multi-tenant buildings: identical address + clearly different
   operator names can be two properties.

Supplier A: name="{name_a}" address="{address_a}"
  rooms=[{rooms_a}]
Supplier B: name="{name_b}" address="{address_b}"
  rooms=[{rooms_b}]
Signals: name_cos={name_cos} addr_cos={addr_cos} amen_cos={amen_cos} \
room_overlap={room_overlap} ({room_note})

Answer as: decision|confidence(0-1)|one-line reason
"""


def build_prompt(row):
    return PROMPT_TEMPLATE.format(**{k: row.get(k, "") for k in [
        "distance_m", "name_a", "address_a", "rooms_a", "name_b",
        "address_b", "rooms_b", "name_cos", "addr_cos", "amen_cos",
        "room_overlap", "room_note"]})


def classify_batch(rows):
    """Return list of (decision, confidence, reason) for each row.

    Replace the body with a real LLM call (batch the prompts). The default
    heuristic keeps the pipeline reproducible with zero spend and encodes
    the same evidence hierarchy the prompt describes.
    """
    out = []
    for r in rows:
        out.append(_heuristic(r))
    return out


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _heuristic(r):
    dist = _f(r.get("distance_m"), 9e9)
    ncos = _f(r.get("name_cos"))
    acos = _f(r.get("addr_cos"))
    room = r.get("room_overlap")
    room = _f(room) if room not in ("", None) else None

    # Strong address + close: same even if name drifted (rebrand).
    if acos >= 0.85 and dist <= 150:
        return ("same", 0.8, "near-identical address, very close")
    if ncos >= 0.85 and acos >= 0.55 and dist <= 200:
        return ("same", 0.82, "strong name+address agreement nearby")
    if room is not None and room >= 0.5 and dist <= 200:
        return ("same", 0.8, "shared real room types, same location")
    if ncos >= 0.9 and dist <= 120:
        return ("same", 0.78, "near-identical name, very close")
    # Different operator names at same address -> multi-tenant risk.
    if acos >= 0.85 and ncos < 0.35:
        return ("different", 0.6, "same address but unrelated names")
    if dist > 300 and ncos < 0.75:
        return ("different", 0.65, "far apart, weak name match")
    if ncos < 0.4 and acos < 0.6:
        return ("different", 0.6, "weak name and address agreement")
    return ("", 0.5, "inconclusive - leave pending")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true",
                    help="re-classify every pair, ignoring the cache")
    args = ap.parse_args()

    with open(QUEUE, newline="", encoding="utf-8") as fh:
        queue = list(csv.DictReader(fh))

    existing = {}
    if os.path.exists(OUT) and not args.force:
        with open(OUT, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                existing[(row["hotel_id_a"], row["hotel_id_b"])] = row

    todo = [r for r in queue
            if (r["hotel_id_a"], r["hotel_id_b"]) not in existing]
    print(f"Queue: {len(queue)} pairs | cached: {len(existing)} |"
          f" to classify: {len(todo)}")

    verdicts = classify_batch(todo)
    for r, (dec, conf, reason) in zip(todo, verdicts):
        existing[(r["hotel_id_a"], r["hotel_id_b"])] = {
            "hotel_id_a": r["hotel_id_a"], "hotel_id_b": r["hotel_id_b"],
            "ai_decision": dec, "ai_confidence": round(conf, 2),
            "ai_reason": reason}

    rows = [existing[(r["hotel_id_a"], r["hotel_id_b"])] for r in queue]
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)

    from collections import Counter
    dist = Counter(r["ai_decision"] or "pending" for r in rows)
    print(f"Wrote {OUT}: {dict(dist)}")


if __name__ == "__main__":
    main()
