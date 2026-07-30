#!/usr/bin/env python3
"""Stage 1 — exact name match (case-insensitive) within a geo radius.

Input : hotels_a, hotels_b (lists of dicts)
Output: (matches, remaining_a, remaining_b)
"""

import math
from collections import defaultdict

from .common import (haversine_m, make_match, normalize_name_key,
                     text_cosine, normalize_address, normalize_amenities,
                     amenities_cosine)

RADIUS_M = 400.0


def run(hotels_a, hotels_b):
    by_name_a, by_name_b = defaultdict(list), defaultdict(list)
    for h in hotels_a:
        by_name_a[normalize_name_key(h["name"])].append(h)
    for h in hotels_b:
        by_name_b[normalize_name_key(h["name"])].append(h)

    matches = []
    matched_a, matched_b = set(), set()

    for name in set(by_name_a) & set(by_name_b):
        candidates = []
        for ha in by_name_a[name]:
            for hb in by_name_b[name]:
                if None in (ha["lat"], ha["lon"], hb["lat"], hb["lon"]):
                    continue
                dist = haversine_m(ha["lat"], ha["lon"], hb["lat"], hb["lon"])
                if dist <= RADIUS_M:
                    candidates.append((dist, ha, hb))
        candidates.sort(key=lambda c: c[0])
        for dist, ha, hb in candidates:  # greedy nearest 1:1 in name group
            if ha["id"] in matched_a or hb["id"] in matched_b:
                continue
            matched_a.add(ha["id"])
            matched_b.add(hb["id"])
            acos = text_cosine(normalize_address(ha["address"]),
                               normalize_address(hb["address"]))
            mcos = amenities_cosine(normalize_amenities(ha["amenities"]),
                                    normalize_amenities(hb["amenities"]))
            # exact name match close by => very high confidence
            confidence = 0.98 if dist <= 100 else 0.92
            matches.append(make_match(ha, hb, dist, 1.0, acos, mcos,
                                      1.0, "exact_name", confidence))

    remaining_a = [h for h in hotels_a if h["id"] not in matched_a]
    remaining_b = [h for h in hotels_b if h["id"] not in matched_b]
    return matches, remaining_a, remaining_b
