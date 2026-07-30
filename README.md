# Mini Hotels Layer — Canonical API

Merges two Bangalore supplier feeds (A + B) into one canonical hotel layer,
matches rooms across suppliers, and serves the result over a small Go web
service with a built-in UI.

```
supplier_a.csv  ┐                     ┌─ out/canonical_hotels.csv
supplier_b.csv  ├─► run_pipeline.py ──┤   out/canonical_rooms.csv
rooms_a.csv     │   (6 stages)        │   out/near_misses.csv
rooms_b.csv     ┘                     └─► api/ (Go)  ──► http://localhost:8080
```

## Quick start

Pick one of the two ways to run it.

### Option A — Docker (one command, gold standard)

Requires Docker with Compose. From the repo root:

```bash
docker compose up --build
```

That single command:
1. compiles the Go API,
2. runs `run_pipeline.py` inside the container, printing each stage as it
   builds the canonical layer,
3. starts the API and exposes it on the host.

When you see `listening on http://localhost:8080`, open
**http://localhost:8080** in a browser (the container port 8080 is mapped to
host 8080).


Stop it with `Ctrl-C`. See **Cleanup** below to remove the container/image.

### Option B — Local (no Docker)

Two steps: build the data artifacts, then run the API.

```bash
# 1. Build the canonical layer (Python 3, stdlib only — no pip install)
python3 run_pipeline.py

# 2. Run the API + UI (Go 1.22+)
cd api
go run .
```

Then open **http://localhost:8080**, or curl the endpoints below.

> The pipeline outputs are already committed under `out/`, so locally you can
> skip step 1 and just run the API. Re-run step 1 any time to regenerate them;
> results are deterministic (same matches every run).

### Global URL Deployed on Render 

https://mini-hotels-layer.onrender.com 

## Cleanup

```bash
# Docker: stop and remove the container + network
docker compose down

# also remove the built image
docker compose down --rmi local        # or: docker rmi mini-hotels-layer

# Local: nothing to uninstall. To reset generated data:
rm -rf out/ && python3 run_pipeline.py  # regenerate
# remove the local Go binary if you built one:
rm -f api/hotels-api
```

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/hotels?search=<q>&limit=<n>` | Search/list canonical hotels (name + address, ranked). `limit` default 50. |
| `GET` | `/hotels/{id}` | One canonical hotel: merged content, both source records, matched rooms with normalized attributes + per-match confidence, and near-miss candidates. |
| `GET` | `/health` | Liveness + loaded hotel count. |
| `GET` | `/` | Built-in search UI. |

`{id}` is the `canonical_id`: `A-xxxxx__B-xxxxx` for a merged hotel, or a raw
supplier id (`A-xxxxx` / `B-xxxxx`) for a single-source hotel.

### Example requests

```bash
# search
curl "http://localhost:8080/hotels?search=taj&limit=3"

# a merged hotel (two sources, matched rooms, provenance, near-misses)
curl "http://localhost:8080/hotels/A-58431__B-47871"

# a single-source hotel
curl "http://localhost:8080/hotels/A-92314"
```

### `GET /hotels?search=` response (shape)

```json
{
  "query": "taj",
  "count": 3,
  "total_matches": 18,
  "hotels": [
    {
      "id": "A-97677",
      "name": "Taj MG Road",
      "address": "41/3 MG Road, Bengaluru, Karnataka, 560001, India",
      "lat": 12.973292, "lon": 77.619597,
      "stars": "5",
      "source_count": 1,
      "confidence": 1,
      "match_stage": "unmatched_single_source",
      "thumbnail": "https://.../0.jpg"
    }
  ]
}
```

### `GET /hotels/{id}` response (shape)

```json
{
  "id": "A-58431__B-47871",
  "name": "Citadel Sarovar Portico Bengaluru",
  "address": "...", "lat": 12.98, "lon": 77.57, "stars": "5.0",
  "amenities": ["Bar", "Spa", "Wifi", "..."],
  "images": ["https://.../a/A-58431/0.jpg", "https://.../b/B-47871/0.jpg"],
  "confidence": 0.73,
  "match": {
    "stage": "stage3_ai", "method": "ai_review",
    "name_cosine": "0.31", "address_cosine": "0.89",
    "distance_m": "30.9", "ai_reason": "shared real room types, same location"
  },
  "sources": {
    "supplier_a": { "id": "A-58431", "name": "...", "address": "...", "amenities": [...], "image_urls": [...] },
    "supplier_b": { "id": "B-47871", "name": "...", "address": "...", "amenities": [...], "image_urls": [...] }
  },
  "rooms": [
    {
      "canonical_room_id": "A-58431__B-47871#r1",
      "name": "Deluxe Double Room",
      "status": "matched",
      "confidence": 0.73,
      "match_score": "0.73",
      "source_room_a": { "room_id": "RA-...", "name": "Deluxe Double Room" },
      "source_room_b": { "room_id": "RB-...", "name": "Deluxe Double Room" },
      "attributes": { "room_class": "deluxe", "bed_type": "double" }
    }
  ],
  "near_misses": [
    {
      "other_source_id": "B-xxxxx", "other_name": "Zing Rooms by GuestHouse Suites",
      "other_side": "B", "combined_score": "0.8231", "distance_m": "7.3",
      "verdict": "pending", "reason": "inconclusive - leave pending"
    }
  ]
}
```

`room.status` is `matched` (merged from both suppliers), `only_a`, or
`only_b` (exists on one side only — left unmatched by design).

## How the canonical layer is built (pipeline stages)

| Stage | What | Output |
|-------|------|--------|
| 1 | Exact name match (case-insensitive) within 400 m | `out/stage1_matches.csv` |
| 2 | KD-tree geo-blocking (500 m) + cosine on normalized name/address/amenities, greedy 1:1; ambiguous band → review queue (with room offerings); losing candidates → near-misses | `out/stage2_matches.csv`, `out/review_queue.csv`, `out/near_misses.csv` |
| 3 | Apply AI decisions (`ai_decisions.csv`, generated once) + human overrides (`decision` column) | `out/stage3_matches.csv` |
| 4 | Split rooms by hotel match status | `out/rooms_matched.csv`, `out/rooms_unmatched.csv` |
| 5 | Build canonical hotels: merge matched pairs into one record, keep single-source separate; carry match stage + scores + provenance + confidence | `out/canonical_hotels.csv` |
| 6 | Room matching within each merged hotel: cosine on room name + amenities, greedy 1:1; matched rooms merge, leftovers stay separate | `out/canonical_rooms.csv` |

Each stage consumes only the **remaining** rows from the previous one.
`different` verdicts are never merged — both hotels appear separately in the API.

### Regenerating AI decisions

```bash
python3 ai_adjudicate.py          # classify pending pairs, cache to ai_decisions.csv
python3 ai_adjudicate.py --force  # re-classify everything
```

The LLM call is isolated in `classify_batch()` (in `ai_adjudicate.py`) with a
deterministic zero-cost heuristic fallback, so the pipeline reproduces without
API keys. Room offerings are part of the classification input.

## Config

| Env var | Default | Purpose |
|---------|---------|---------|
| `HOTELS_DATA_DIR` | `..` | Repo root (where `out/` and `supplier_*.csv` live), relative to `api/`. |
| `ADDR` | `:8080` | Listen address. |

```bash
ADDR=:9090 HOTELS_DATA_DIR=/abs/path go run .
```

## Notes on data honesty

- **Confidence is truthful per tier:** exact-name+close ≈ 0.92–0.98,
  fuzzy ≤ 0.90, AI-review ≈ 0.75–0.82, single-source = 1.0 (no ambiguity).
- **Near-misses are real runner-ups** — geo-close candidates that scored in
  the uncertain band but lost the 1:1 selection, surfaced so a reviewer can
  see what we weren't sure about.
- **Unmatched rooms stay unmatched.** Supplier B lists far more rooms per
  hotel than A; those without a counterpart are shown as `only_b`, not forced
  into a match.
