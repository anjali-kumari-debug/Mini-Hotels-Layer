#!/usr/bin/env python3
"""Shared utilities for the hotel-matching pipeline: loading, normalization,
similarity functions, KD-tree, and CSV writers."""

import csv
import html
import math
import os
import re
from collections import Counter, defaultdict

HOTEL_FIELDS = ["id", "name", "address", "lat", "lon", "stars",
                "amenities", "image_urls"]

# ------------------------------------------------------------------ loading


def load_hotels(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                row["lat"], row["lon"] = float(row["lat"]), float(row["lon"])
            except (ValueError, TypeError):
                row["lat"] = row["lon"] = None
            rows.append(row)
    return rows


def load_rooms(path):
    """hotel_id -> list of room dicts"""
    rooms = defaultdict(list)
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            rooms[row["hotel_id"]].append(row)
    return rooms


def write_hotels(path, hotels):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=HOTEL_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(hotels)


def write_csv(path, rows, fieldnames):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# -------------------------------------------------------------- normalizing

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
ADDR_SYNONYMS = {"rd": "road", "st": "street", "no": "number", "nr": "near",
                 "opp": "opposite", "blr": "bangalore", "flr": "floor"}


def base_clean(s):
    s = html.unescape(s or "").lower()
    s = NON_ALNUM.sub(" ", s)
    return WS.sub(" ", s).strip()


def normalize_name_key(s):
    """Light normalization for EXACT matching (case/entity/whitespace only)."""
    s = html.unescape(s or "").strip().lower()
    return WS.sub(" ", s)


def normalize_name(s):
    """Aggressive normalization for FUZZY matching (brand prefixes etc.)."""
    s = base_clean(s)
    s = FORMERLY.sub(" ", s)
    s = NEAR_SUFFIX.sub(" ", s)
    prev = None
    while prev != s:
        prev = s
        s = BRAND_PREFIXES.sub("", s)
    s = BY_SUFFIX.sub(" ", s)
    return WS.sub(" ", s).strip()


def normalize_address(s):
    s = base_clean(s)
    toks = []
    for t in s.split():
        t = ADDR_SYNONYMS.get(t, t)
        if t not in CITY_NOISE:
            toks.append(t)
    return " ".join(toks)


def normalize_amenities(s):
    return sorted({base_clean(x) for x in (s or "").split("|") if base_clean(x)})


# ------------------------------------------------------------- similarities


def trigram_vector(s):
    s = f" {s} "
    return Counter(s[i:i + 3] for i in range(len(s) - 2))


def cosine(va, vb):
    if not va or not vb:
        return 0.0
    dot = sum(c * vb[t] for t, c in va.items() if t in vb)
    na = math.sqrt(sum(c * c for c in va.values()))
    nb = math.sqrt(sum(c * c for c in vb.values()))
    return dot / (na * nb) if na and nb else 0.0


def text_cosine(a, b):
    return cosine(trigram_vector(a), trigram_vector(b))


def amenities_cosine(a, b):
    return cosine(Counter(a), Counter(b))


# --------------------------------------------------------------------- geo


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    h = (math.sin(dphi / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dlam / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(h))


LAT0 = 12.97  # Bangalore
M_PER_DEG_LAT = 110574.0
M_PER_DEG_LON = 111320.0 * math.cos(math.radians(LAT0))


def to_xy(lat, lon):
    return lon * M_PER_DEG_LON, lat * M_PER_DEG_LAT


class KDTree:
    """Minimal 2D KD-tree with radius query (planar meters)."""

    def __init__(self, points):  # (x, y, payload)
        self.root = self._build(list(points), 0)

    def _build(self, pts, depth):
        if not pts:
            return None
        axis = depth % 2
        pts.sort(key=lambda p: p[axis])
        mid = len(pts) // 2
        return {"point": pts[mid], "axis": axis,
                "left": self._build(pts[:mid], depth + 1),
                "right": self._build(pts[mid + 1:], depth + 1)}

    def query_radius(self, x, y, r):
        out = []
        self._query(self.root, x, y, r, out)
        return out

    def _query(self, node, x, y, r, out):
        if node is None:
            return
        px, py, payload = node["point"]
        d = math.hypot(px - x, py - y)
        if d <= r:
            out.append((d, payload))
        delta = (x - px) if node["axis"] == 0 else (y - py)
        near, far = ((node["left"], node["right"]) if delta < 0
                     else (node["right"], node["left"]))
        self._query(near, x, y, r, out)
        if abs(delta) <= r:
            self._query(far, x, y, r, out)


# ------------------------------------------------------------ match record

MATCH_FIELDS = ["pair_id", "hotel_id_a", "hotel_id_b", "name_a", "name_b",
                "address_a", "address_b", "distance_m", "name_cos",
                "addr_cos", "amen_cos", "combined_score", "method",
                "confidence"]


def make_match(ha, hb, dist, ncos, acos, mcos, score, method, confidence):
    return {
        "pair_id": f"{ha['id']}__{hb['id']}",
        "hotel_id_a": ha["id"], "hotel_id_b": hb["id"],
        "name_a": ha["name"], "name_b": hb["name"],
        "address_a": ha["address"], "address_b": hb["address"],
        "distance_m": round(dist, 1),
        "name_cos": round(ncos, 4), "addr_cos": round(acos, 4),
        "amen_cos": round(mcos, 4), "combined_score": round(score, 4),
        "method": method, "confidence": round(confidence, 4),
    }
