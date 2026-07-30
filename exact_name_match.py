#!/usr/bin/env python3
"""
Exact-name (case-insensitive) hotel matching between supplier A and B.

Output: exact_name_matches.csv with columns:
  hotel_id_a, hotel_id_b, name_a, name_b,
  name_cosine_similarity, distance_m,
  room_ids_a, room_ids_b

Pairing rule: names are grouped case-insensitively; if the same name
appears multiple times on either side, rows are paired greedily by
nearest coordinate distance (1:1 within the name group).
"""

import csv
import html
import math
import re
from collections import Counter, defaultdict

DATA_DIR = "."
MAX_DISTANCE_M = 400.0  # pairs farther apart than this are dropped


def normalize_name(name: str) -> str:
    """Case-insensitive normalization key: decode HTML entities, lowercase,
    collapse whitespace."""
    name = html.unescape(name)
    name = name.strip().lower()
    name = re.sub(r"\s+", " ", name)
    return name


def cosine_similarity(a: str, b: str) -> float:
    """Cosine similarity over character trigrams of the raw names."""
    def trigrams(s: str) -> Counter:
        s = re.sub(r"\s+", " ", html.unescape(s).strip().lower())
        return Counter(s[i:i + 3] for i in range(max(1, len(s) - 2)))

    va, vb = trigrams(a), trigrams(b)
    dot = sum(va[t] * vb[t] for t in va if t in vb)
    na = math.sqrt(sum(v * v for v in va.values()))
    nb = math.sqrt(sum(v * v for v in vb.values()))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    """Great-circle distance in meters."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlam / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def load_hotels(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        rows = []
        for row in csv.DictReader(fh):
            try:
                row["lat"] = float(row["lat"])
                row["lon"] = float(row["lon"])
            except (ValueError, TypeError):
                row["lat"] = None
                row["lon"] = None
            rows.append(row)
        return rows


def load_rooms(path: str) -> dict[str, list[str]]:
    rooms = defaultdict(list)
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            rooms[row["hotel_id"]].append(row["room_id"])
    return rooms


def main():
    hotels_a = load_hotels(f"{DATA_DIR}/supplier_a.csv")
    hotels_b = load_hotels(f"{DATA_DIR}/supplier_b.csv")
    rooms_a = load_rooms(f"{DATA_DIR}/rooms_a.csv")
    rooms_b = load_rooms(f"{DATA_DIR}/rooms_b.csv")

    by_name_a = defaultdict(list)
    for h in hotels_a:
        by_name_a[normalize_name(h["name"])].append(h)
    by_name_b = defaultdict(list)
    for h in hotels_b:
        by_name_b[normalize_name(h["name"])].append(h)

    shared_names = set(by_name_a) & set(by_name_b)
    print(f"Distinct names A: {len(by_name_a)}, B: {len(by_name_b)}, "
          f"shared (exact, case-insensitive): {len(shared_names)}")

    matches = []
    for name in shared_names:
        group_a = by_name_a[name]
        group_b = by_name_b[name]

        # Greedy nearest-distance 1:1 pairing within the name group.
        candidates = []
        for ha in group_a:
            for hb in group_b:
                if None in (ha["lat"], ha["lon"], hb["lat"], hb["lon"]):
                    dist = float("inf")
                else:
                    dist = haversine_m(ha["lat"], ha["lon"], hb["lat"], hb["lon"])
                candidates.append((dist, ha, hb))
        candidates.sort(key=lambda c: c[0])

        used_a, used_b = set(), set()
        for dist, ha, hb in candidates:
            if ha["id"] in used_a or hb["id"] in used_b:
                continue
            if not math.isfinite(dist) or dist > MAX_DISTANCE_M:
                continue  # outside radius (or no coords) — not considered
            used_a.add(ha["id"])
            used_b.add(hb["id"])
            matches.append({
                "hotel_id_a": ha["id"],
                "hotel_id_b": hb["id"],
                "name_a": ha["name"],
                "name_b": hb["name"],
                "name_cosine_similarity": round(
                    cosine_similarity(ha["name"], hb["name"]), 4),
                "distance_m": round(dist, 1) if math.isfinite(dist) else "",
                "room_ids_a": "|".join(rooms_a.get(ha["id"], [])),
                "room_ids_b": "|".join(rooms_b.get(hb["id"], [])),
            })

    matches.sort(key=lambda m: (m["distance_m"] == "", m["distance_m"]))

    out_path = f"{DATA_DIR}/exact_name_matches.csv"
    fieldnames = ["hotel_id_a", "hotel_id_b", "name_a", "name_b",
                  "name_cosine_similarity", "distance_m",
                  "room_ids_a", "room_ids_b"]
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(matches)

    # Summary stats
    dists = [m["distance_m"] for m in matches if m["distance_m"] != ""]
    n = len(dists)
    print(f"\nTotal matched pairs: {len(matches)}")
    print(f"Pairs with coordinates: {n}")
    if n:
        dists_sorted = sorted(dists)
        print(f"Distance   min: {dists_sorted[0]:.1f} m")
        print(f"Distance   median: {dists_sorted[n // 2]:.1f} m")
        print(f"Distance   p90: {dists_sorted[int(n * 0.9)]:.1f} m")
        print(f"Distance   max: {dists_sorted[-1]:.1f} m")
        for cutoff in (100, 500, 1000, 5000):
            within = sum(1 for d in dists if d <= cutoff)
            print(f"  <= {cutoff:>5} m: {within} ({within / n:.1%})")
    with_rooms_both = sum(1 for m in matches if m["room_ids_a"] and m["room_ids_b"])
    print(f"Pairs where BOTH sides have rooms: {with_rooms_both}")
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
