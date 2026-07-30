# Mini Hotels Layer — One-Page Setup & Design

Merge two Bangalore supplier feeds (A + B) into one **canonical** hotel layer,
align rooms across suppliers, and serve it over a Go API with a UI.

```
supplier_a.csv ┐                         ┌─ out/canonical_hotels.csv   (final list)
supplier_b.csv ├─► run_pipeline.py ─────►│  out/canonical_rooms.csv
rooms_a.csv    │   (6 stages, Python 3)  │  out/near_misses.csv
rooms_b.csv    ┘                         └─► api/  (Go 1.22) ─► http://localhost:8080
```

---

## Setup — run it (pick one)

**A. Docker (one command):**
```bash
docker compose up --build      # builds API, runs pipeline (prints each stage), serves :8080
```
Open http://localhost:8080. Stop with Ctrl-C. Remove with `docker compose down --rmi local`.

**B. Local (no Docker):**
```bash
python3 run_pipeline.py        # 1. build canonical layer (stdlib only, no pip)
cd api && go run .             # 2. serve API + UI on :8080
```
`out/` is already committed, so step 1 is optional to just run the API.
Reset generated data: `rm -rf out/ && python3 run_pipeline.py`.

Prereqs: Python 3.9+ and Go 1.22+ (local), or Docker + Compose. No API keys.

---

## How each pipeline stage runs (and the tech)

The pipeline is **staged**: every stage consumes only the *remaining* rows the
previous stage did not resolve, and writes its own `stageN_*` artifacts so each
step is inspectable. Orchestrated by `run_pipeline.py`; stage code in `pipeline/`.

| # | Stage | Tech / algorithm | How it merges |
|---|-------|------------------|---------------|
| 1 | **Exact name** (`stage1_exact.py`) | Group by case-insensitive, HTML-unescaped name key; within a name group pair by nearest coordinate (**Haversine**), accept only if ≤ **400 m** | Same name + physically close ⇒ same hotel. Confidence 0.92–0.98. |
| 2 | **Fuzzy geo-block** (`stage2_fuzzy.py`) | **KD-tree** over B coordinates → 500 m radius candidates only (avoids the 13M all-pairs blow-up). Score = 0.35·name + **0.45·address** + 0.10·amenities + 0.10·geo, all via **character-trigram cosine** on normalized text. **Greedy 1:1** selection. | Auto-accept ≥ 0.70 (+name check). 0.50–0.70 → review queue. Losing runner-ups → `near_misses.csv`. Address weighted highest (names drift more than addresses). |
| 3 | **AI adjudication** (`ai_adjudicate.py` → `stage3_review.py`) | Ambiguous pairs classified once by an LLM-pluggable step (deterministic heuristic fallback = $0). Prompt input includes name, address, distance, **and room offerings**. Verdicts cached in `ai_decisions.csv`. | `same` → merge (conf ≈ 0.75–0.85); `different` → stay separate; human `decision` column overrides AI. |
| 4 | **Room split** (`stage4_rooms.py`) | Partition `rooms_*.csv` by hotel match status, tagged with `pair_id` | Prepares per-hotel room sets for stage 6. |
| 5 | **Canonical build** (`stage5_canonical.py`) | Merge each accepted pair into ONE record: prefer longer name, average coords, max stars, **union of amenities**, both image sets; single-source hotels pass through unchanged | Emits `canonical_hotels.csv` with provenance (`source_id_a/b`), `match_stage`, all cosine scores, and confidence. |
| 6 | **Room matching** (`stage6_rooms_match.py`) | Within each merged hotel: score A-room × B-room by cosine on room name + amenities, **greedy 1:1** ≥ 0.45 (ignores generic "Run of House") | Matched rooms merge to one canonical room; leftovers stay `only_a` / `only_b` (never force-matched). |

**Candidate generation is the core trick:** exact-name resolves ~1,938 pairs for
free; the KD-tree geo-block turns the remaining ~13M possible A×B pairs into a
few thousand real candidates before any expensive comparison. Only ~220
genuinely ambiguous pairs ever reach the AI stage — bounded, cacheable spend.

**Reproducibility:** all stages are deterministic (Haversine, KD-tree traversal,
greedy selection, sorted normalizations) and the AI verdicts are a cached CSV, so
the same input yields the same matches every run.

---

## How the API serves the merge (tech)

`api/` is a dependency-free **Go 1.22** service (`net/http`, `encoding/csv`,
`encoding/json`). It loads the pipeline CSVs into memory once at startup — no
matching at request time.

- `GET /hotels?search=&limit=&offset=` — ranked search + **pagination**; browse
  order tiers by algorithm quality (exact → fuzzy → AI → single-source), highest
  confidence first.
- `GET /hotels/{id}` — merged content, **both source records** (provenance),
  matched rooms with **normalized attributes** (bed type, view, meal plan, class,
  AC, occupancy — parsed in `rooms.go`) and per-room confidence, plus **near-miss
  candidates** with verdict + reason.
- `GET /health`, `GET /` (built-in search UI).

`{id}` is the `canonical_id`: `A-xxxxx__B-xxxxx` (merged) or a raw supplier id
(single-source).

---

## Key files

```
run_pipeline.py         orchestrator (stages 1–6)
pipeline/               common.py + stage1..stage6
ai_adjudicate.py        one-time AI classification → ai_decisions.csv
out/                    canonical_hotels.csv, canonical_rooms.csv, near_misses.csv, stageN_*
api/                    main.go, store.go, rooms.go, static/index.html
Dockerfile, docker-compose.yml, docker-entrypoint.sh
```
