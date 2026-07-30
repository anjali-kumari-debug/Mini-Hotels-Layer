#!/usr/bin/env python3
"""
Candidate matching for hotels NOT already matched by exact name.

Pipeline:
  1. Exclude hotel IDs already matched in exact_name_matches.csv.
  2. Build a KD-tree over remaining supplier-B coordinates.
  3. For each remaining supplier-A hotel, radius-query the KD-tree (500 m).
  4. For each candidate pair, compute cosine similarity of the
     NORMALIZED name, address, and amenities.

Output: remaining_candidates.csv with columns:
  hotel_id_a, hotel_id_b, name_a, name_b, distance_m,
  name_cos, addr_cos, amen_cos, combined_score
"""

import csv
import html
import math
import re
from collections import Counter, defaultdict

DATA_DIR = "."
RADIUS_M = 500.0

# ---------------------------------------------------------------- normalize

BRAND_PREFIXES = re.compile(
    r"^(super hotel o|hotel o|collection o|super collection o|townhouse oak"
    r"|townhouse|fabhotel prime|fabhotel|fabexpress|oyo townhouse|oyo flagship"
    r"|oyo|treebo trend|treebo tryst|treebo|spot on|itsy by treebo|itsy"
    r"|capital o|flagship)\s+", re.IGNORECASE)
FORMERLY = re.compile(r"\b(formerly known as|formerly known|formerly)\b.*$",
                      re.IGNORECASE)
NEAR_SUFFIX = re.compile(r"\bnear\b.*$", re.IGNORECASE)
BY_SUFFIX = re.compile(r"\bby\s+\w+(\s+\w+)?$", re.IGNORECASE)
NON_ALNUM = re.compile(r"[^a-z0-9 ]+")
WS = re.compile(r"\s+")

CITY_NOISE = {"bangalore", "bengaluru", "karnataka", "india", "ka"}
ADDR_SYNONYMS = {
    "rd": "road", "st": "street", "no": "number", "nr": "near",
    "opp": "opposite", "blr": "bangalore", "flr": "floor",
}


def base_clean(s: str) -> str:
    s = html.unescape(s or "").lower()
    s = NON_ALNUM.sub(" ", s)
    return WS.sub(" ", s).strip()


def normalize_name(s: str) -> str:
    s = base_clean(s)
    s = FORMERLY.sub(" ", s)
    s = NEAR_SUFFIX.sub(" ", s)
    prev = None
    while prev != s:  # strip stacked prefixes
        prev = s
        s = BRAND_PREFIXES.sub("", s)
    s = BY_SUFFIX.sub(" ", s)
    return WS.sub(" ", s).strip()


def normalize_address(s: str) -> str:
    s = base_clean(s)
    toks = []
    for t in s.split():
        t = ADDR_SYNONYMS.get(t, t)
        if t in CITY_NOISE:
            continue
        toks.append(t)
    return " ".join(toks)


def normalize_amenities(s: str) -> list[str]:
    out = set()
    for item in (s or "").split("|"):
        item = base_clean(item)
        if item:
            out.add(item)
    return sorted(out)


# ------------------------------------------------------------- similarities

def trigram_vector(s: str) -> Counter:
    s = f" {s} "
    return Counter(s[i:i + 3] for i in range(len(s) - 2))


def cosine(va: Counter, vb: Counter) -> float:
    if not va or not vb:
        return 0.0
    dot = sum(c * vb[t] for t, c in va.items() if t in vb)
    na = math.sqrt(sum(c * c for c in va.values()))
    nb = math.sqrt(sum(c * c for c in vb.values()))
    return dot / (na * nb) if na and nb else 0.0


def name_cosine(a: str, b: str) -> float:
    return cosine(trigram_vector(a), trigram_vector(b))


def address_cosine(a: str, b: str) -> float:
    return cosine(trigram_vector(a), trigram_vector(b))


def amenities_cosine(a: list[str], b: list[str]) -> float:
    return cosine(Counter(a), Counter(b))


# ------------------------------------------------------------------ KD-tree

class KDTree:
    """Minimal 2D KD-tree with radius query (planar meters)."""

    def __init__(self, points):  # points: list of (x, y, payload)
        self.root = self._build(list(points), 0)

    def _build(self, pts, depth):
        if not pts:
            return None
        axis = depth % 2
        pts.sort(key=lambda p: p[axis])
        mid = len(pts) // 2
        return {
            "point": pts[mid],
            "axis": axis,
            "left": self._build(pts[:mid], depth + 1),
            "right": self._build(pts[mid + 1:], depth + 1),
        }

    def query_radius(self, x, y, r):
        out = []
        self._query(self.root, x, y, r, out)
        return out  # list of (dist, payload)

    def _query(self, node, x, y, r, out):
        if node is None:
            return
        px, py, payload = node["point"]
        d = math.hypot(px - x, py - y)
        if d <= r:
            out.append((d, payload))
        axis = node["axis"]
        delta = (x - px) if axis == 0 else (y - py)
        near, far = (node["left"], node["right"]) if delta < 0 else \
                    (node["right"], node["left"])
        self._query(near, x, y, r, out)
        if abs(delta) <= r:
            self._query(far, x, y, r, out)


LAT0 = 12.97  # Bangalore reference latitude
M_PER_DEG_LAT = 110574.0
M_PER_DEG_LON = 111320.0 * math.cos(math.radians(LAT0))


def to_xy(lat, lon):
    return lon * M_PER_DEG_LON, lat * M_PER_DEG_LAT


# --------------------------------------------------------------------- main

def load_hotels(path):
    with open(path, newline="", encoding="utf-8") as fh:
        rows = []
        for row in csv.DictReader(fh):
            try:
                row["lat"], row["lon"] = float(row["lat"]), float(row["lon"])
            except (ValueError, TypeError):
                row["lat"] = row["lon"] = None
            rows.append(row)
        return rows


def main():
    hotels_a = load_hotels(f"{DATA_DIR}/supplier_a.csv")
    hotels_b = load_hotels(f"{DATA_DIR}/supplier_b.csv")

    # Exclude already-matched IDs
    matched_a, matched_b = set(), set()
    with open(f"{DATA_DIR}/exact_name_matches.csv", newline="",
              encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            matched_a.add(row["hotel_id_a"])
            matched_b.add(row["hotel_id_b"])

    rem_a = [h for h in hotels_a if h["id"] not in matched_a]
    rem_b = [h for h in hotels_b if h["id"] not in matched_b]
    print(f"Remaining after exact-match exclusion: A={len(rem_a)}, "
          f"B={len(rem_b)}")

    # Precompute normalized fields
    for h in rem_a + rem_b:
        h["n_name"] = normalize_name(h["name"])
        h["n_addr"] = normalize_address(h["address"])
        h["n_amen"] = normalize_amenities(h["amenities"])

    # KD-tree over remaining B hotels with coordinates
    pts = [(*to_xy(h["lat"], h["lon"]), h) for h in rem_b
           if h["lat"] is not None]
    tree = KDTree(pts)
    print(f"KD-tree built over {len(pts)} B hotels")

    rows = []
    a_with_candidates = 0
    for ha in rem_a:
        if ha["lat"] is None:
            continue
        x, y = to_xy(ha["lat"], ha["lon"])
        hits = tree.query_radius(x, y, RADIUS_M)
        if hits:
            a_with_candidates += 1
        for dist, hb in hits:
            ncos = name_cosine(ha["n_name"], hb["n_name"])
            acos = address_cosine(ha["n_addr"], hb["n_addr"])
            mcos = amenities_cosine(ha["n_amen"], hb["n_amen"])
            geo = max(0.0, 1.0 - dist / RADIUS_M)
            # Address weighted highest: user-entered names drift more than
            # the recorded address of the property.
            combined = 0.35 * ncos + 0.45 * acos + 0.10 * mcos + 0.10 * geo
            rows.append({
                "hotel_id_a": ha["id"], "hotel_id_b": hb["id"],
                "name_a": ha["name"], "name_b": hb["name"],
                "address_a": ha["address"], "address_b": hb["address"],
                "amenities_a": ha["amenities"], "amenities_b": hb["amenities"],
                "image_urls_a": ha["image_urls"], "image_urls_b": hb["image_urls"],
                "distance_m": round(dist, 1),
                "name_cos": round(ncos, 4),
                "addr_cos": round(acos, 4),
                "amen_cos": round(mcos, 4),
                "combined_score": round(combined, 4),
            })

    rows.sort(key=lambda r: -r["combined_score"])

    out_path = f"{DATA_DIR}/remaining_candidates.csv"
    fields = ["hotel_id_a", "hotel_id_b", "name_a", "name_b",
              "address_a", "address_b", "amenities_a", "amenities_b",
              "image_urls_a", "image_urls_b",
              "distance_m", "name_cos", "addr_cos", "amen_cos",
              "combined_score"]
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    # Summary
    print(f"\nCandidate pairs within {RADIUS_M:.0f} m: {len(rows)}")
    print(f"A hotels with >=1 candidate: {a_with_candidates} / {len(rem_a)}")
    for lo, hi in [(0.9, 1.01), (0.8, 0.9), (0.7, 0.8), (0.6, 0.7), (0, 0.6)]:
        n = sum(1 for r in rows if lo <= r["combined_score"] < hi)
        print(f"  combined_score [{lo:.1f}, {hi:.1f}): {n}")
    hi_name = sum(1 for r in rows if r["name_cos"] >= 0.8)
    print(f"Pairs with name_cos >= 0.8: {hi_name}")
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
