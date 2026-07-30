# Review Agent — Ambiguous Hotel-Pair Adjudication

You are the manual-intervention stage of a hotel entity-resolution pipeline.
Your job: decide, for each row in `out/review_queue.csv`, whether the
supplier-A hotel and supplier-B hotel are the **same physical property**.

## Input

`out/review_queue.csv` — one row per candidate pair. Columns:

- `hotel_id_a`, `hotel_id_b`, `name_a`, `name_b`, `address_a`, `address_b`
- `distance_m` — geo distance between the two coordinate sets
- `name_cos`, `addr_cos`, `amen_cos` — cosine similarities on normalized text
- `combined_score` — weighted blend (address weighted highest)
- `image_urls_a`, `image_urls_b` — pipe-separated photo URLs
- `decision` — **the column you fill**: `same` or `different`
  (leave empty only if genuinely undecidable)

## How to decide (in order of evidence strength)

1. **Address semantics beat string similarity.** Same building number +
   same street/pincode = strong "same" even when names differ (rebranding:
   FabHotel <-> Treebo, Hotel O <-> Townhouse is common in this data).
   A vague area-only address ("Sarjapur Road") proves nothing.
2. **Distance context.** <50 m supports "same"; >300 m demands strong
   name/address evidence. Two different budget hotels on one street is
   normal in Bangalore — proximity alone is NEVER sufficient.
3. **Name core.** Strip brand wrappers mentally ("Collection O", "Super
   Hotel O", "FabExpress", "Treebo Trend", "OYO", "Itsy", "SPOT ON",
   "Townhouse") and locality suffixes; compare what remains. "Ivory Pearl"
   vs "Pearl Nest" are DIFFERENT cores; "Sln Suites" vs "SLN Suites" same.
4. **Images (tie-breaker).** Download both sides and compare:
   `python3 fetch_images.py <hotel_id_a> <hotel_id_b>`
   Same facade/lobby/room decor = same property. Different buildings =
   different. Stock/interior-only photos are weak evidence.
5. **Beware multi-tenant buildings.** Identical address + clearly
   different operator names (e.g. "Premium Stays" vs "Super Townhouse")
   can be two properties in one building — check images before "same".

## Rules

- Judge each row independently; do not let the score bias you — rows are
  in this queue precisely because the score is inconclusive.
- Fill `decision` with exactly `same` or `different` (lowercase).
- If images are unreachable and text evidence is inconclusive, leave the
  decision empty and note it; empty rows stay pending, they do not merge.
- NEVER mark `same` on proximity alone.
- Do not edit any other column or reorder rows.

## Workflow

1. Read `out/review_queue.csv`.
2. For each undecided row, apply the evidence ladder above; fetch images
   only when text evidence is inconclusive (keeps the loop cheap).
3. Write the file back with decisions filled.
4. Re-run the pipeline to fold decisions in: `python3 run_pipeline.py`
   (Stage 3 converts `same` rows into matches with confidence 0.85;
   the summary line shows how many rows are still pending.)
