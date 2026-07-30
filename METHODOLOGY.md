# Methodology — Canonical Hotels Layer

How the two supplier feeds are resolved into one canonical layer, algorithm by
algorithm, with the reasoning, parameters, and trade-offs behind each choice.

---

## 0. The problem, framed

- Supplier A ≈ 3,409 hotels, Supplier B ≈ 3,762 hotels → **~12.8M possible A×B
  pairs**. Brute-forcing every pair through any expensive comparison (LLM,
  embeddings) is off the table.
- The same physical hotel appears in each feed with a different id, a
  differently-written name, a slightly different address and coordinates,
  different photos, and a different amenity vocabulary.
- Fields are dirty: HTML entities (`St. Mark&#39;s`), duplicated amenity tokens,
  brand rewrites (`Hotel O` ↔ `Townhouse`), embedded commas, occasional bad
  coordinates.

**Strategy:** cheap, high-precision rules first; progressively more expensive
signals only on what remains. This is *blocking → scoring → adjudication*, the
standard entity-resolution funnel. Each stage consumes only the rows the
previous stage left unresolved.

---

## 1. Text normalization (the foundation)

Every comparison runs on normalized text, not raw strings. Two levels:

- **Name key (exact tier):** HTML-unescape → lowercase → collapse whitespace.
  Minimal, so only true case/encoding differences collapse.
- **Aggressive name (fuzzy tier):** additionally strips **brand wrappers**
  (`Hotel O`, `Super Hotel O`, `Collection O`, `Townhouse`, `FabHotel`,
  `FabExpress`, `OYO`, `Treebo`, `SPOT ON`, `Capital O`, `Itsy`…), `formerly
  known as …` clauses, `Near <landmark>` suffixes, and `by <brand>` tails, then
  removes punctuation. This is the single highest-leverage transform: the main
  reason exact matching *fails* is aggregator rebranding, e.g.
  `Hotel O Halsuru Metro Station` ↔ `Townhouse Oak Halsuru Metro Station`.
- **Address:** lowercase, drop punctuation, expand abbreviations (`rd`→`road`,
  `st`→`street`), and remove city/state noise (`bangalore`, `karnataka`,
  `india`, `ka`) so shared street/locality tokens dominate.
- **Amenities:** pipe-split, clean, de-duplicate to a set (both feeds repeat
  tokens; A and B use different vocabularies).

Rationale: normalization decides what "similar" even means. Doing it well makes
the downstream similarity math honest and lets simple algorithms go far.

---

## 2. Similarity algorithms

### 2a. Haversine distance (geo truth)
Great-circle distance in metres between the two coordinate pairs. Used both as a
**hard gate** (exact tier: reject > 400 m) and a **soft signal** (fuzzy tier:
linear decay `1 − d/500`). The exact-tier run showed median 0.4 m and 90.9% of
same-name pairs within 100 m — proof the coordinates are trustworthy enough to
block on.

### 2b. KD-tree geo-blocking (the scale trick)
A 2D **KD-tree** is built over Supplier B's coordinates (projected to local
metres). For each A hotel we do a **radius query at 500 m**, so each hotel is
only ever compared against a handful of genuine neighbours. This collapses
~12.8M theoretical pairs to ~12k real candidates — the step that makes the whole
thing tractable without any paid API. Pure stdlib (no scipy).

### 2c. Character-trigram cosine (fuzzy text similarity)
Names/addresses are compared with **cosine similarity over character-trigram
frequency vectors**. Character trigrams (not word tokens) are robust to word
reordering, minor typos, and joined/split words — `Deluxe, Twin` vs `Twin
Deluxe Room` still share most trigrams. Cosine normalizes for length. Amenities
use cosine over the token set (a Jaccard-like overlap).

Why not embeddings/LLM here? Trigram cosine is deterministic, zero-cost, and —
once geo-blocking has already guaranteed physical proximity — sufficient. We
spend the expensive signal only where cheap ones are inconclusive.

---

## 3. Hotel matching stages

### Stage 1 — Exact name within radius (`stage1_exact.py`)
Group both feeds by the normalized name key; where a name exists on both sides,
pair by nearest Haversine distance and accept only within **400 m**. Where a
name repeats, greedy nearest-pairing keeps it 1:1.
- **Result:** 1,938 pairs. **Confidence:** 0.98 (≤100 m) / 0.92 (≤400 m).
- **Why first:** highest precision, zero ambiguity, removes ~57% of A before any
  fuzzy work. The 400 m gate rejects same-name-different-property (chains).

### Stage 2 — Geo-blocked fuzzy match (`stage2_fuzzy.py`)
On the remainder: KD-tree candidates, then a weighted blend of the similarity
signals:

```
combined = 0.35·name_cos + 0.45·address_cos + 0.10·amenity_cos + 0.10·geo
```

- **Address is weighted highest (0.45).** A user-entered *name* drifts far more
  than the recorded *address* of a building; identical addresses caught real
  matches that name-heavy scoring buried, e.g. `St.Marks Hotel` ↔ `St. Marks
  Hotel Bengaluru, a member of Radisson` (name cos 0.50, address cos 1.0, 21 m).
- **Amenity weight is low (0.10)** on purpose — the two feeds' amenity
  vocabularies barely overlap even for certain matches, so it's a weak
  tie-breaker, not a driver.
- **Greedy 1:1 selection:** candidates sorted by score descending; first
  unclaimed A and B win each other. Prevents two hotels on one street both
  grabbing the same counterpart.
- **Tiering:** ≥ 0.70 (with a name-cosine sanity check) → auto-accept;
  0.50–0.70 → review queue; the *losing* runner-ups within radius → recorded as
  **near-misses** (this is where "what we weren't sure about" comes from).
- **Result:** 229 auto-accepted, ~221 queued, ~138 near-misses.

### Stage 3 — AI adjudication with rooms (`ai_adjudicate.py` → `stage3_review.py`)
The ambiguous 0.50–0.70 band is where string math genuinely can't decide
(`Euphoria Hotel` vs `Hotel Euphoria`? `Premium Stays` vs `Super Townhouse` at
the same address?). Each such pair is classified **once** by an LLM-pluggable
step and cached to `ai_decisions.csv`.
- **Room offerings are part of the prompt.** Overlapping *real* room types are
  strong evidence of the same property (Citadel: both list Deluxe Double /
  Executive / Suite); the generic `Run of House` placeholder and empty lists are
  ignored, not penalized.
- **Evidence hierarchy given to the model:** address semantics > distance
  context > name core (after brand-stripping) > room overlap; explicit warning
  about multi-tenant buildings (same address, different operators).
- `same` → merge (confidence from the verdict, ≈ 0.75–0.85); `different` → the
  two hotels stay **separate** in the API; a human `decision` column overrides
  the AI. The LLM call is isolated in one function with a deterministic
  heuristic fallback, so the pipeline reproduces at **$0** without keys.

### Why this funnel (cost + judgment)
Exact (free) resolves the bulk; geo-blocking + trigram cosine (free) resolves
most of the rest; only the genuinely uncertain ~220 pairs reach the AI — a
bounded, cacheable spend. That ordering *is* the answer to "candidate generation
before expensive comparison."

---

## 4. Canonical merge (`stage5_canonical.py`)
Each accepted pair becomes **one** record; single-source hotels pass through
unchanged.
- **Name:** prefer the longer / more descriptive of the two.
- **Coordinates:** averaged; **stars:** max; **amenities:** union of both
  normalized sets; **images:** both suppliers' URLs concatenated.
- **Provenance & trust:** every row carries `source_id_a`, `source_id_b`,
  `match_stage`, all cosine scores, `distance_m`, and a per-hotel `confidence`.
  Single-source = 1.0 (no ambiguity), exact ≈ 0.92–0.98, fuzzy ≤ 0.90,
  AI ≈ 0.75–0.85 — **confidence is truthful per tier, not cosmetic.**
- `different` verdicts are never merged; both appear separately.

---

## 5. Room matching (`stage6_rooms_match.py`)
Runs only inside merged hotels. Room names encode structure differently across
feeds (`Deluxe, Twin` vs `Twin Deluxe Room w/ Breakfast`).
- **Score** each A-room × B-room: `0.65·name_cos + 0.35·amenity_cos`
  (name-only when a side has no amenities — B rooms are frequently empty).
- **Greedy 1:1** above **0.45**; `Run of House` is ignored as a match target.
- Matched rooms merge into one canonical room with per-match confidence;
  leftovers stay `only_a` / `only_b`. **Unmatched rooms are never force-matched**
  — B lists far more rooms per hotel than A, so a large `only_b` residue is the
  honest, correct outcome, not a failure.
- **Normalized attributes** (bed type, occupancy, meal plan, view, class, AC)
  are parsed from the messy names in the API layer (`api/rooms.go`) and returned
  per room.

---

## 6. Reproducibility & validation
- **Deterministic:** Haversine, KD-tree traversal, greedy selection, and sorted
  normalizations are all order-stable; AI verdicts are a cached CSV. Same input →
  same matches every run (verified across repeated runs; only cosmetic row order
  varies unless the hash seed is pinned).
- **How we sanity-checked matching:** the exact-name tier is self-verifying
  (2,017 name collisions, 90%+ within 100 m). Fuzzy/AI tiers expose full evidence
  (both source rows, scores, distance, images, near-misses) in `/hotels/{id}` so
  any merge can be inspected and defended; a per-pair image fetcher
  (`fetch_images.py`) supports visual spot-checks.

---

## 7. Known limitations / what breaks at scale
- **Address weighting can over-merge multi-tenant buildings** (same address,
  different operators) — mitigated by the AI stage's name-core check, not
  eliminated.
- **Trigram cosine has no semantics** — "King Suite" vs "Suite" scores high; the
  room attribute parser is the guard, and could be promoted into the matcher.
- **Scaling to 200k hotels × 3 suppliers:** pairwise A×B stops working; the
  design moves to clustering against a shared canonical index (geohash sharding
  for blocking, embedding-based candidate generation), and the AI stage stays
  bounded only because blocking keeps the ambiguous set small.
