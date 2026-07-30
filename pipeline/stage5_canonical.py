#!/usr/bin/env python3
"""Stage 5 — build the canonical hotel list.

Each accepted match becomes ONE canonical hotel merged from both source
rows. Every unmatched (single-source) hotel becomes its own canonical
hotel. 'different' pairs are never merged — both sides appear separately.

Canonical record captures provenance and the full scoring trail so the
API and write-up can show WHY two rows were merged and HOW confident we are.

Output: out/canonical_hotels.csv
"""

import html

from .common import haversine_m, normalize_amenities, write_csv

CANON_FIELDS = [
    "canonical_id", "name", "address", "lat", "lon", "stars",
    "amenities", "image_urls",
    "source_id_a", "source_id_b", "source_count",
    "match_stage", "match_method", "confidence",
    "name_cos", "addr_cos", "amen_cos", "combined_score", "distance_m",
    "ai_reason",
]

STAGE_OF_METHOD = {
    "exact_name": "stage1_exact",
    "fuzzy_geo": "stage2_fuzzy",
    "ai_review": "stage3_ai",
    "human_review": "stage3_human",
    "review": "stage3_review",
}


def _clean(s):
    return html.unescape(s or "").strip()


def _prefer_name(a, b):
    """Prefer the longer, cleaner name (usually the more descriptive feed)."""
    a, b = _clean(a), _clean(b)
    return a if len(a) >= len(b) else b


def _merge_amenities(a, b):
    merged = sorted(set(normalize_amenities(a)) | set(normalize_amenities(b)))
    # title-case for presentation
    return "|".join(s.title() for s in merged)


def run(matches, hotels_a_by_id, hotels_b_by_id, matched_a_ids,
        matched_b_ids, unmatched_a, unmatched_b, out_dir):
    canon = []

    # --- merged (matched) hotels
    for m in matches:
        ha = hotels_a_by_id[m["hotel_id_a"]]
        hb = hotels_b_by_id[m["hotel_id_b"]]
        lat = None
        if ha["lat"] is not None and hb["lat"] is not None:
            lat = round((ha["lat"] + hb["lat"]) / 2, 6)
            lon = round((ha["lon"] + hb["lon"]) / 2, 6)
        elif ha["lat"] is not None:
            lat, lon = ha["lat"], ha["lon"]
        elif hb["lat"] is not None:
            lat, lon = hb["lat"], hb["lon"]
        else:
            lon = None

        stars = ""
        for src in (ha, hb):
            try:
                stars = max(stars or 0, float(src.get("stars") or 0))
            except ValueError:
                pass

        canon.append({
            "canonical_id": m["pair_id"],
            "name": _prefer_name(ha["name"], hb["name"]),
            "address": _prefer_name(ha["address"], hb["address"]),
            "lat": lat, "lon": lon, "stars": stars,
            "amenities": _merge_amenities(ha["amenities"], hb["amenities"]),
            "image_urls": "|".join(
                filter(None, [ha.get("image_urls"), hb.get("image_urls")])),
            "source_id_a": ha["id"], "source_id_b": hb["id"],
            "source_count": 2,
            "match_stage": STAGE_OF_METHOD.get(m["method"], m["method"]),
            "match_method": m["method"],
            "confidence": m["confidence"],
            "name_cos": m["name_cos"], "addr_cos": m["addr_cos"],
            "amen_cos": m["amen_cos"], "combined_score": m["combined_score"],
            "distance_m": m["distance_m"],
            "ai_reason": m.get("ai_reason", ""),
        })

    # --- single-source hotels (A-only, B-only): confidence 1.0 (no ambiguity)
    for h in unmatched_a:
        canon.append(_single(h, "a"))
    for h in unmatched_b:
        canon.append(_single(h, "b"))

    write_csv(f"{out_dir}/canonical_hotels.csv", canon, CANON_FIELDS)
    return len(canon), sum(1 for c in canon if c["source_count"] == 2)


def _single(h, side):
    return {
        "canonical_id": h["id"],
        "name": _clean(h["name"]), "address": _clean(h["address"]),
        "lat": h["lat"], "lon": h["lon"], "stars": h.get("stars", ""),
        "amenities": _merge_amenities(h["amenities"], ""),
        "image_urls": h.get("image_urls", ""),
        "source_id_a": h["id"] if side == "a" else "",
        "source_id_b": h["id"] if side == "b" else "",
        "source_count": 1,
        "match_stage": "unmatched_single_source",
        "match_method": "single_source",
        "confidence": 1.0,
        "name_cos": "", "addr_cos": "", "amen_cos": "",
        "combined_score": "", "distance_m": "", "ai_reason": "",
    }
