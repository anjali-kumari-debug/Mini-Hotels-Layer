#!/usr/bin/env python3
"""Stage 6 — room matching within each merged (canonical) hotel.

Runs ONLY on hotels that were merged from two sources (source_count == 2).
For each such hotel:
  - gather supplier-A rooms and supplier-B rooms (name + amenities)
  - score every A-room x B-room pair by cosine similarity:
        room_score = w_name * name_cos + w_amen * amen_cos
    (amenities only weighted when BOTH sides have amenities; otherwise the
     score is name-only, because supplier B rooms are frequently empty)
  - greedy 1:1 selection above ROOM_THRESHOLD -> merged (same) room
  - any A-room or B-room left over -> stays a separate room

Output: out/canonical_rooms.csv with columns:
  canonical_room_id, canonical_hotel_id, status,
  room_id_a, name_a, room_id_b, name_b,
  name_cos, amen_cos, room_score, confidence, merged_name

status is one of: matched | only_a | only_b
"""

from .common import (amenities_cosine, base_clean, normalize_amenities,
                     text_cosine, write_csv)

ROOM_THRESHOLD = 0.45
W_NAME, W_AMEN = 0.65, 0.35

ROOM_FIELDS = ["canonical_room_id", "canonical_hotel_id", "status",
               "room_id_a", "name_a", "room_id_b", "name_b",
               "name_cos", "amen_cos", "room_score", "confidence",
               "merged_name"]


def _prep(room):
    return {
        "room_id": room["room_id"],
        "name": room["name"].strip(),
        "_name": base_clean(room["name"]),
        "_amen": normalize_amenities(room.get("amenities", "")),
    }


def _score(ra, rb):
    ncos = text_cosine(ra["_name"], rb["_name"]) if ra["_name"] and rb["_name"] \
        else 0.0
    if ra["_amen"] and rb["_amen"]:
        acos = amenities_cosine(ra["_amen"], rb["_amen"])
        score = W_NAME * ncos + W_AMEN * acos
    else:
        acos = 0.0
        score = ncos  # name-only when either side has no amenities
    return ncos, acos, score


def match_pair(pair_id, rooms_a, rooms_b):
    """Return canonical room rows for a single merged hotel."""
    A = [_prep(r) for r in rooms_a]
    B = [_prep(r) for r in rooms_b]

    scored = []
    for ra in A:
        for rb in B:
            ncos, acos, score = _score(ra, rb)
            if score >= ROOM_THRESHOLD:
                scored.append((score, ncos, acos, ra, rb))
    scored.sort(key=lambda s: -s[0])

    used_a, used_b = set(), set()
    out = []
    n = 0
    for score, ncos, acos, ra, rb in scored:
        if ra["room_id"] in used_a or rb["room_id"] in used_b:
            continue
        used_a.add(ra["room_id"])
        used_b.add(rb["room_id"])
        n += 1
        out.append({
            "canonical_room_id": f"{pair_id}#r{n}",
            "canonical_hotel_id": pair_id, "status": "matched",
            "room_id_a": ra["room_id"], "name_a": ra["name"],
            "room_id_b": rb["room_id"], "name_b": rb["name"],
            "name_cos": round(ncos, 4), "amen_cos": round(acos, 4),
            "room_score": round(score, 4),
            "confidence": round(min(0.95, score), 4),
            # prefer the longer/more descriptive room name
            "merged_name": ra["name"] if len(ra["name"]) >= len(rb["name"])
            else rb["name"],
        })

    for ra in A:  # leftover A rooms -> separate
        if ra["room_id"] not in used_a:
            n += 1
            out.append({
                "canonical_room_id": f"{pair_id}#r{n}",
                "canonical_hotel_id": pair_id, "status": "only_a",
                "room_id_a": ra["room_id"], "name_a": ra["name"],
                "room_id_b": "", "name_b": "",
                "name_cos": "", "amen_cos": "", "room_score": "",
                "confidence": 1.0, "merged_name": ra["name"]})
    for rb in B:  # leftover B rooms -> separate
        if rb["room_id"] not in used_b:
            n += 1
            out.append({
                "canonical_room_id": f"{pair_id}#r{n}",
                "canonical_hotel_id": pair_id, "status": "only_b",
                "room_id_a": "", "name_a": "",
                "room_id_b": rb["room_id"], "name_b": rb["name"],
                "name_cos": "", "amen_cos": "", "room_score": "",
                "confidence": 1.0, "merged_name": rb["name"]})
    return out


def run(matches, rooms_a, rooms_b, out_dir):
    """matches: accepted hotel pairs. rooms_a/rooms_b: hotel_id -> [room dict]."""
    all_rows = []
    stats = {"matched": 0, "only_a": 0, "only_b": 0}
    pairs_with_room_match = 0

    for m in matches:
        ra = rooms_a.get(m["hotel_id_a"], [])
        rb = rooms_b.get(m["hotel_id_b"], [])
        if not ra and not rb:
            continue
        rows = match_pair(m["pair_id"], ra, rb)
        all_rows.extend(rows)
        matched_here = sum(1 for r in rows if r["status"] == "matched")
        if matched_here:
            pairs_with_room_match += 1
        for r in rows:
            stats[r["status"]] += 1

    all_rows.sort(key=lambda r: (r["canonical_hotel_id"],
                                 r["canonical_room_id"]))
    write_csv(f"{out_dir}/canonical_rooms.csv", all_rows, ROOM_FIELDS)
    return stats, pairs_with_room_match, len(all_rows)
