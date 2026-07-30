#!/usr/bin/env python3
"""Stage 4 — split the rooms files by hotel match status.

For matched hotels, rooms from both suppliers are tagged with the pair_id
so the room-matching phase can work pair by pair. Rooms belonging to
unmatched hotels go to a separate file.

Output files (in out/):
  rooms_matched.csv    pair_id, side, hotel_id, room_id, name, amenities
  rooms_unmatched.csv  side, hotel_id, room_id, name, amenities
"""

from .common import write_csv

MATCHED_FIELDS = ["pair_id", "side", "hotel_id", "room_id", "name",
                  "amenities"]
UNMATCHED_FIELDS = ["side", "hotel_id", "room_id", "name", "amenities"]


def run(matches, rooms_a, rooms_b, out_dir):
    pair_by_a = {m["hotel_id_a"]: m["pair_id"] for m in matches}
    pair_by_b = {m["hotel_id_b"]: m["pair_id"] for m in matches}

    matched_rows, unmatched_rows = [], []

    for hotel_id, rooms in rooms_a.items():
        pair_id = pair_by_a.get(hotel_id)
        for r in rooms:
            row = {"side": "a", "hotel_id": hotel_id,
                   "room_id": r["room_id"], "name": r["name"],
                   "amenities": r["amenities"]}
            if pair_id:
                matched_rows.append({"pair_id": pair_id, **row})
            else:
                unmatched_rows.append(row)

    for hotel_id, rooms in rooms_b.items():
        pair_id = pair_by_b.get(hotel_id)
        for r in rooms:
            row = {"side": "b", "hotel_id": hotel_id,
                   "room_id": r["room_id"], "name": r["name"],
                   "amenities": r["amenities"]}
            if pair_id:
                matched_rows.append({"pair_id": pair_id, **row})
            else:
                unmatched_rows.append(row)

    matched_rows.sort(key=lambda r: (r["pair_id"], r["side"], r["room_id"]))

    write_csv(f"{out_dir}/rooms_matched.csv", matched_rows, MATCHED_FIELDS)
    write_csv(f"{out_dir}/rooms_unmatched.csv", unmatched_rows,
              UNMATCHED_FIELDS)

    pairs_with_both = len({r["pair_id"] for r in matched_rows
                           if r["side"] == "a"}
                          & {r["pair_id"] for r in matched_rows
                             if r["side"] == "b"})
    return len(matched_rows), len(unmatched_rows), pairs_with_both
