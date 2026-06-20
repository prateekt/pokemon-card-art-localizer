# Pokemon Card Localizer

Agentic pipeline to build a **Pokemon TCG card location dataset**: ingest English card art from [pokemontcg.io](https://pokemontcg.io/), enrich with PokeAPI habitat/location reference data, and annotate each card's illustrated location using **Gemini** multimodal inference.

## Setup

```bash
cd PokemonCardLocalizer
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# Edit .env with POKEMONTCG_IO_API_KEY and GEMINI_API_KEY
```

Get a Pokemon TCG API key at [dev.pokemontcg.io](https://dev.pokemontcg.io/).

## CLI

```bash
# Ingest one set (metadata + hi-res images)
pokemon-localizer ingest --set "Obsidian Flames"

# Full English catalog (~20k cards, long run)
pokemon-localizer ingest --all-english

# Build PokeAPI location + species reference cache
pokemon-localizer reference

# Pilot annotation on 50 cards (realtime Gemini)
pokemon-localizer annotate --pilot 50

# Batch annotation (recommended for full catalog; chunked + file references)
pokemon-localizer annotate --batch --wait
pokemon-localizer annotate --batch --wait --chunk-size 200
pokemon-localizer annotate --resume          # recover in-flight batch jobs
pokemon-localizer annotate --job-name batches/... --wait

# Full English catalog end-to-end (ingest → reference → batch → merge → export)
pokemon-localizer run --all-english --batch

# Merge vision + reference signals and export
pokemon-localizer merge
pokemon-localizer export --format parquet

# Status
pokemon-localizer status

# End-to-end for one set
pokemon-localizer run --set "Obsidian Flames" --pilot 10
```

## Data layout

```
data/
  state.db                 # SQLite catalog + job checkpoints
  card_images/{set}/       # Hi-res art (pokemontcg.io URLs)
  reference/
    locations.json         # Game location ontology
    species_habitats.json  # Habitat + Pokedex snippets
  output/
    annotations.parquet
    annotations.jsonl
    map_ready.parquet
    batch_requests_0000.jsonl   # compact JSONL (file_uri refs, not base64)
    needs_review.csv
```

## Scalability

- **Image disk cache** — skips re-download when files exist under `data/card_images/`; complete sets skip ingest entirely.
- **Gemini File API cache** — uploaded image URIs stored in SQLite; batch rebuilds reuse uploads instead of re-encoding base64.
- **Chunked batch jobs** — default 200 cards/job (`BATCH_CHUNK_SIZE`); JSONL drops from ~150 MB to ~1 MB per chunk.
- **Parallel workers** — image download, PokeAPI reference fetch, batch context build, and Gemini uploads are all configurable via `.env`.
- **Recovery** — `annotate --resume` polls in-flight jobs; orphan `BATCHED` cards reset automatically before new submissions.

## Architecture

Stage-based agents (no LLM-to-LLM loops):

1. **CatalogAgent** — pokemontcgsdk ingest + image download (pattern from [pokemon-card-recognizer](https://github.com/prateekt/pokemon-card-recognizer))
2. **ReferenceAgent** — PokeAPI location ontology + per-card context bundles
3. **VisionAgent** — Gemini multimodal annotation (pilot or Batch API)
4. **MergeAgent** — reconcile vision + habitat/set priors; export map-ready dataset

## Output schema

Each row includes: `card_id`, `set_id`, `number`, `name`, `artist`, `image_path`, `primary_location_name`, `primary_region`, `location_category`, `confidence`, `visual_cues`, `reasoning`, `habitat_ref`, `set_region_prior`, `evidence_sources`, `alternate_locations`, `annotation_version`, `model`, `annotated_at`.

## Notes

- Card images are for local research; not affiliated with The Pokemon Company.
- PokeAPI habitat data is sparse for Gen 4+ species — treated as a soft signal.
- Full catalog ingest + batch annotation is an overnight job; use `--pilot` to tune prompts first.

## Tests

```bash
pytest
```
