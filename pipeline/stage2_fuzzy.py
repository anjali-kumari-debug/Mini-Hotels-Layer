#!/usr/bin/env python3
"""Stage 2 — geo-blocked fuzzy matching on normalized name/address/amenities.

KD-tree blocks candidates to a 500 m radius, then cosine similarities are
combined (address weighted highest). Greedy 1:1 selection.

Output: (auto_matches, ambiguous_pairs, remaining_a, remaining_b)
  - auto_matches: combined_score >= ACCEPT_THRESHOLD  -> accepted
  - ambiguous_pairs: REVIEW_THRESHOLD..ACCEPT -> agent/manual review queue
  - remaining: hotels in neither of the above
"""

from .common import (KDTree, amenities_cosine, make_match, normalize_address,
                     normalize_amenities, normalize_name, text_cosine, to_xy)

RADIUS_M = 500.0
ACCEPT_THRESHOLD = 0.70
REVIEW_THRESHOLD = 0.50

W_NAME, W_ADDR, W_AMEN, W_GEO = 0.35, 0.45, 0.10, 0.10


def _room_names(rooms_by_id, hotel_id):
    return [r["name"].strip() for r in rooms_by_id.get(hotel_id, [])
            if r.get("name", "").strip()]


def _room_overlap(names_a, names_b):
    """Jaccard-ish overlap of normalized room names, ignoring the generic
    'run of house' bulk-allocation placeholder. Returns (score, note).
    Neutral (None) when either side has no informative rooms."""
    def norm(ns):
        out = set()
        for n in ns:
            n = normalize_name(n)
            if n and n != "run of house":
                out.add(n)
        return out

    sa, sb = norm(names_a), norm(names_b)
    if not sa or not sb:
        return None, "neutral (no informative rooms on one side)"
    inter = sa & sb
    union = sa | sb
    jac = len(inter) / len(union) if union else 0.0
    return jac, f"{len(inter)} shared / {len(union)} union room-types"


def run(hotels_a, hotels_b, rooms_a=None, rooms_b=None):
    rooms_a = rooms_a or {}
    rooms_b = rooms_b or {}
    for h in hotels_a + hotels_b:
        h["_name"] = normalize_name(h["name"])
        h["_addr"] = normalize_address(h["address"])
        h["_amen"] = normalize_amenities(h["amenities"])

    pts = [(*to_xy(h["lat"], h["lon"]), h) for h in hotels_b
           if h["lat"] is not None]
    tree = KDTree(pts)

    scored = []
    for ha in hotels_a:
        if ha["lat"] is None:
            continue
        x, y = to_xy(ha["lat"], ha["lon"])
        for dist, hb in tree.query_radius(x, y, RADIUS_M):
            ncos = text_cosine(ha["_name"], hb["_name"])
            acos = text_cosine(ha["_addr"], hb["_addr"])
            mcos = amenities_cosine(ha["_amen"], hb["_amen"])
            geo = max(0.0, 1.0 - dist / RADIUS_M)
            score = W_NAME * ncos + W_ADDR * acos + W_AMEN * mcos + W_GEO * geo
            if score >= REVIEW_THRESHOLD:
                scored.append((score, dist, ncos, acos, mcos, ha, hb))

    scored.sort(key=lambda s: -s[0])

    auto, ambiguous = [], []
    used_a, used_b = set(), set()
    near_misses = []  # all review-band candidates that did NOT auto-accept
    for score, dist, ncos, acos, mcos, ha, hb in scored:
        if ha["id"] in used_a or hb["id"] in used_b:
            # a losing runner-up for an already-claimed hotel -> near-miss
            near_misses.append({
                "hotel_id_a": ha["id"], "hotel_id_b": hb["id"],
                "name_a": ha["name"], "name_b": hb["name"],
                "distance_m": round(dist, 1), "combined_score": round(score, 4),
                "name_cos": round(ncos, 4), "addr_cos": round(acos, 4)})
            continue
        used_a.add(ha["id"])
        used_b.add(hb["id"])
        if score >= ACCEPT_THRESHOLD and ncos >= 0.55:
            # confidence scales with score; capped below exact-match tier
            conf = min(0.90, score)
            auto.append(make_match(ha, hb, dist, ncos, acos, mcos, score,
                                   "fuzzy_geo", conf))
        else:
            m = make_match(ha, hb, dist, ncos, acos, mcos, score,
                           "needs_review", score)
            m["image_urls_a"] = ha["image_urls"]
            m["image_urls_b"] = hb["image_urls"]
            names_a = _room_names(rooms_a, ha["id"])
            names_b = _room_names(rooms_b, hb["id"])
            m["rooms_a"] = " | ".join(names_a)
            m["rooms_b"] = " | ".join(names_b)
            room_score, room_note = _room_overlap(names_a, names_b)
            m["room_overlap"] = "" if room_score is None else round(room_score, 3)
            m["room_note"] = room_note
            m["decision"] = ""  # to be filled: same | different
            ambiguous.append(m)

    auto_a = {m["hotel_id_a"] for m in auto}
    auto_b = {m["hotel_id_b"] for m in auto}
    remaining_a = [h for h in hotels_a if h["id"] not in auto_a]
    remaining_b = [h for h in hotels_b if h["id"] not in auto_b]
    return auto, ambiguous, near_misses, remaining_a, remaining_b
