#!/usr/bin/env python3
"""Stage 3 — resolve the ambiguous queue using AI decisions + human overrides.

Decision precedence (highest first):
  1. Human override in out/review_queue.csv 'decision' column (same/different)
  2. Predefined AI decision in ai_decisions.csv (generated once, committed)
  3. Otherwise: pending (stays unmatched, surfaced as near-miss in the API)

The AI-decisions file is the cached output of the LLM adjudication stage
(see ai_adjudicate.py). It has columns:
  hotel_id_a, hotel_id_b, ai_decision, ai_confidence, ai_reason

'same'      -> becomes a match (method=ai_review or human_review)
'different' -> rejected; the two hotels stay separate in the API
'' / other  -> pending
"""

import csv
import os

from .common import make_match

_YES = {"same", "yes", "match", "y", "true", "1"}
_NO = {"different", "no", "reject", "n", "false", "0"}


def _load_decisions(path):
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            key = (row["hotel_id_a"], row["hotel_id_b"])
            out[key] = row
    return out


def run(review_queue_path, ai_decisions_path, hotels_a_by_id, hotels_b_by_id):
    ai = _load_decisions(ai_decisions_path)

    matches, pending = [], []
    if not os.path.exists(review_queue_path):
        return matches, pending

    with open(review_queue_path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            key = (row["hotel_id_a"], row["hotel_id_b"])
            human = (row.get("decision") or "").strip().lower()
            ai_row = ai.get(key, {})
            ai_dec = (ai_row.get("ai_decision") or "").strip().lower()

            # precedence: human > ai
            if human in _YES or (human not in _NO and ai_dec in _YES):
                source = "human_review" if human in _YES else "ai_review"
                conf = 0.85 if human in _YES else \
                    float(ai_row.get("ai_confidence") or 0.75)
                ha = hotels_a_by_id.get(row["hotel_id_a"])
                hb = hotels_b_by_id.get(row["hotel_id_b"])
                if ha is None or hb is None:
                    continue
                m = make_match(ha, hb, float(row["distance_m"]),
                               float(row["name_cos"]), float(row["addr_cos"]),
                               float(row["amen_cos"]),
                               float(row["combined_score"]), source, conf)
                m["ai_reason"] = ai_row.get("ai_reason", "")
                matches.append(m)
            elif human in _NO or ai_dec in _NO:
                continue  # explicitly different -> stay separate
            else:
                pending.append(row)
    return matches, pending
