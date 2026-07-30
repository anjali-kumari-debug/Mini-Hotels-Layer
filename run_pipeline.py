#!/usr/bin/env python3
"""Hotel-matching pipeline orchestrator.

Stages (each consumes the REMAINING rows from the previous one):
  1. exact-name match within 400 m           -> out/stage1_matches.csv
  2. KD-tree geo-blocked fuzzy match          -> out/stage2_matches.csv
     ambiguous band                           -> out/review_queue.csv
  3. apply agent/manual decisions from the
     review queue (decision column)           -> out/stage3_matches.csv
  4. split rooms by match status              -> out/rooms_matched.csv
                                                 out/rooms_unmatched.csv

Final artifacts:
  out/all_matches.csv    every accepted pair, provenance + confidence
  out/unmatched_a.csv    supplier-A hotels with no counterpart (single-source)
  out/unmatched_b.csv    supplier-B hotels with no counterpart

Run:  python3 run_pipeline.py            (from the repo root)
Re-run after filling decisions in out/review_queue.csv to fold them in.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pipeline import (stage1_exact, stage2_fuzzy, stage3_review,
                      stage4_rooms, stage5_canonical, stage6_rooms_match)
from pipeline.common import (MATCH_FIELDS, load_hotels, load_rooms,
                             write_csv, write_hotels)

DATA_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(DATA_DIR, "out")

REVIEW_FIELDS = MATCH_FIELDS + ["rooms_a", "rooms_b", "room_overlap",
                               "room_note", "image_urls_a", "image_urls_b",
                               "decision"]
AI_DECISIONS_PATH = os.path.join(DATA_DIR, "ai_decisions.csv")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)

    hotels_a = load_hotels(f"{DATA_DIR}/supplier_a.csv")
    hotels_b = load_hotels(f"{DATA_DIR}/supplier_b.csv")
    rooms_a = load_rooms(f"{DATA_DIR}/rooms_a.csv")
    rooms_b = load_rooms(f"{DATA_DIR}/rooms_b.csv")
    print(f"Input: A={len(hotels_a)} hotels, B={len(hotels_b)} hotels")

    # ---------------- Stage 1: exact name + geo radius
    s1_matches, rem_a, rem_b = stage1_exact.run(hotels_a, hotels_b)
    write_csv(f"{OUT_DIR}/stage1_matches.csv", s1_matches, MATCH_FIELDS)
    write_hotels(f"{OUT_DIR}/stage1_remaining_a.csv", rem_a)
    write_hotels(f"{OUT_DIR}/stage1_remaining_b.csv", rem_b)
    print(f"\nStage 1 (exact name <=400m): {len(s1_matches)} matches"
          f" | remaining A={len(rem_a)} B={len(rem_b)}")

    # ---------------- Stage 2: fuzzy on the remainder (rooms as input)
    s2_matches, ambiguous, near_misses, rem_a, rem_b = stage2_fuzzy.run(
        rem_a, rem_b, rooms_a, rooms_b)
    write_csv(f"{OUT_DIR}/stage2_matches.csv", s2_matches, MATCH_FIELDS)
    write_csv(f"{OUT_DIR}/near_misses.csv", near_misses,
              ["hotel_id_a", "hotel_id_b", "name_a", "name_b", "distance_m",
               "combined_score", "name_cos", "addr_cos"])
    write_hotels(f"{OUT_DIR}/stage2_remaining_a.csv", rem_a)
    write_hotels(f"{OUT_DIR}/stage2_remaining_b.csv", rem_b)
    print(f"Stage 2 (fuzzy geo-blocked): {len(s2_matches)} matches"
          f" | {len(ambiguous)} ambiguous -> review queue"
          f" | remaining A={len(rem_a)} B={len(rem_b)}")

    # Review queue: never clobber an existing file that may hold decisions.
    queue_path = f"{OUT_DIR}/review_queue.csv"
    if not os.path.exists(queue_path):
        write_csv(queue_path, ambiguous, REVIEW_FIELDS)
        print(f"  wrote {queue_path} (fill the 'decision' column:"
              f" same/different, then re-run)")
    else:
        print(f"  {queue_path} exists - keeping it (delete to regenerate)")

    # ---------------- Stage 3: apply AI decisions + human overrides
    a_by_id = {h["id"]: h for h in rem_a}
    b_by_id = {h["id"]: h for h in rem_b}
    s3_matches, pending = stage3_review.run(
        queue_path, AI_DECISIONS_PATH, a_by_id, b_by_id)
    write_csv(f"{OUT_DIR}/stage3_matches.csv", s3_matches, MATCH_FIELDS)
    ai_used = sum(1 for m in s3_matches if m["method"] == "ai_review")
    human_used = sum(1 for m in s3_matches if m["method"] == "human_review")
    print(f"Stage 3 (AI + human review): {len(s3_matches)} matches"
          f" (ai {ai_used}, human {human_used})"
          f" | {len(pending)} still pending")

    s3_a = {m["hotel_id_a"] for m in s3_matches}
    s3_b = {m["hotel_id_b"] for m in s3_matches}
    rem_a = [h for h in rem_a if h["id"] not in s3_a]
    rem_b = [h for h in rem_b if h["id"] not in s3_b]

    # ---------------- Final consolidation
    all_matches = s1_matches + s2_matches + s3_matches
    write_csv(f"{OUT_DIR}/all_matches.csv", all_matches, MATCH_FIELDS)
    write_hotels(f"{OUT_DIR}/unmatched_a.csv", rem_a)
    write_hotels(f"{OUT_DIR}/unmatched_b.csv", rem_b)

    # ---------------- Stage 4: split rooms by match status
    n_matched, n_unmatched, pairs_both = stage4_rooms.run(
        all_matches, rooms_a, rooms_b, OUT_DIR)

    # ---------------- Stage 5: build canonical hotel list
    all_a_by_id = {h["id"]: h for h in hotels_a}
    all_b_by_id = {h["id"]: h for h in hotels_b}
    matched_a_ids = {m["hotel_id_a"] for m in all_matches}
    matched_b_ids = {m["hotel_id_b"] for m in all_matches}
    n_canon, n_merged = stage5_canonical.run(
        all_matches, all_a_by_id, all_b_by_id, matched_a_ids, matched_b_ids,
        rem_a, rem_b, OUT_DIR)

    # ---------------- Stage 6: room matching within merged hotels
    room_stats, pairs_room_matched, n_rooms = stage6_rooms_match.run(
        all_matches, rooms_a, rooms_b, OUT_DIR)

    print(f"\n=== Summary ===")
    print(f"Total matched pairs : {len(all_matches)}"
          f"  (exact {len(s1_matches)}, fuzzy {len(s2_matches)},"
          f" review {len(s3_matches)})")
    print(f"Single-source hotels: A-only {len(rem_a)}, B-only {len(rem_b)}")
    print(f"Canonical hotels    : {n_canon}  ({n_merged} merged from 2 sources,"
          f" {n_canon - n_merged} single-source)")
    print(f"Rooms (split): {n_matched} rows under matched pairs"
          f" ({pairs_both} pairs have rooms on BOTH sides),"
          f" {n_unmatched} rows on unmatched hotels")
    print(f"Rooms (matched): {n_rooms} canonical rooms across merged hotels"
          f" -> matched {room_stats['matched']},"
          f" only_a {room_stats['only_a']}, only_b {room_stats['only_b']}"
          f" ({pairs_room_matched} hotels had >=1 room match)")
    print(f"\nArtifacts in {OUT_DIR}/  (canonical_hotels.csv is the final list)")


if __name__ == "__main__":
    main()
