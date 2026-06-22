# Pokémon Card Localizer

> **Turn every English Pokémon TCG card into a mappable location record** — ingest hi-res art, enrich with PokeAPI game data, annotate illustrated scenes with Gemini, and export a research-ready CSV.

```
┌─────────────┐    ┌──────────────┐    ┌─────────────┐    ┌────────────┐    ┌──────────────┐
│   Ingest    │───▶│  Reference   │───▶│   Vision    │───▶│   Merge    │───▶│    Export    │
│ 173 sets    │    │ PokeAPI      │    │ Gemini      │    │ priors +   │    │ CSV /        │
│ ~20k cards  │    │ habitats     │    │ batch API   │    │ geocoding  │    │ parquet      │
└─────────────┘    └──────────────┘    └─────────────┘    └────────────┘    └──────────────┘
```

**Latest full-catalog run:** 20,301 cards exported · 70% mappable · mean confidence 0.87

### Download dataset (v1.0.0)

| File | Rows | Link |
|------|------|------|
| **Full catalog CSV** | 20,301 | [pokemon_card_locations.csv](https://github.com/prateekt/pokemon-card-art-localizer/releases/download/v1.0.0/pokemon_card_locations.csv) |
| **Map-ready CSV** | 14,202 | [pokemon_card_locations_map_ready.csv](https://github.com/prateekt/pokemon-card-art-localizer/releases/download/v1.0.0/pokemon_card_locations_map_ready.csv) |
| **Run report** | — | [full_catalog_report.json](https://github.com/prateekt/pokemon-card-art-localizer/releases/download/v1.0.0/full_catalog_report.json) |

All assets: [Release v1.0.0](https://github.com/prateekt/pokemon-card-art-localizer/releases/tag/v1.0.0)

---

## Table of contents

- [Download dataset](#download-dataset-v100)
- [Who this is for](#who-this-is-for)
- [Quick start](#quick-start)
- [Choose your path](#choose-your-path)
- [Outputs](#outputs)
- [CLI reference](#cli-reference)
- [Long-running jobs](#long-running-jobs)
- [Configuration](#configuration)
- [Architecture](#architecture)
- [Data layout](#data-layout)
- [Quality notes](#quality-notes)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

---

## Who this is for

| You want to… | Start here |
|--------------|------------|
| **Download the dataset** | [pokemon_card_locations.csv](https://github.com/prateekt/pokemon-card-art-localizer/releases/download/v1.0.0/pokemon_card_locations.csv) (no install required) |
| **Plot cards on a map** | [map-ready CSV](https://github.com/prateekt/pokemon-card-art-localizer/releases/download/v1.0.0/pokemon_card_locations_map_ready.csv) |
| **Run one set as a test** | [Pilot path](#pilot-one-set-~30-min) |
| **Build the full English catalog** | [Full catalog path](#full-catalog-~8-hours) |
| **Tune prompts before scaling** | `pokemon-localizer annotate --pilot 50` |

---

## Quick start

### 1. Install

```bash
git clone <repo> && cd PokemonCardLocalizer
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

### 2. Add API keys

| Key | Where to get it | Required for |
|-----|-----------------|--------------|
| `POKEMONTCG_IO_API_KEY` | [dev.pokemontcg.io](https://dev.pokemontcg.io/) | Ingest |
| `GEMINI_API_KEY` | [Google AI Studio](https://aistudio.google.com/) | Annotation |

### 3. Verify

```bash
pokemon-localizer status
pytest -q
```

---

## Choose your path

### Pilot one set (~30 min)

Best for prompt tuning and sanity checks before spending API credits at scale.

```bash
pokemon-localizer ingest --set "Base"
pokemon-localizer reference
pokemon-localizer annotate --pilot 50
pokemon-localizer merge
pokemon-localizer export
```

### Full catalog (~8 hours)

Ingests all **173 English sets**, annotates via chunked Gemini batch jobs, merges, and exports CSV.

```bash
# Recommended: supervised run with auto-retry
./scripts/supervise_full_catalog.sh

# Or via CLI
pokemon-localizer run --all-english --batch
```

**Watch progress live:**

```bash
./scripts/watch_catalog.sh          # in-place dashboard (30s refresh)
tail -f data/output/full_catalog_run.log
```

**Resume after interruption:**

```bash
./scripts/run_full_catalog.py --resume --skip-ingest --skip-reference
pokemon-localizer annotate --resume   # poll in-flight Gemini jobs only
```

---

## Outputs

After a successful run, your deliverables live in `data/output/` (or download the [published v1.0.0 release](https://github.com/prateekt/pokemon-card-art-localizer/releases/tag/v1.0.0)):

| File | Rows | Use when |
|------|------|----------|
| **[pokemon_card_locations.csv](https://github.com/prateekt/pokemon-card-art-localizer/releases/download/v1.0.0/pokemon_card_locations.csv)** | ~20,301 | Full human-readable catalog — spreadsheets, notebooks, sharing |
| **[pokemon_card_locations_map_ready.csv](https://github.com/prateekt/pokemon-card-art-localizer/releases/download/v1.0.0/pokemon_card_locations_map_ready.csv)** | ~14,202 | Cards with coordinates — drop into a map viz |
| `annotations.parquet` | ~20,301 | Programmatic access, pandas, DuckDB |
| `map_ready.parquet` | ~14,202 | Same as map CSV, columnar |
| `merge_corrections.csv` | varies | Cards where merge logic promoted generic → named |
| `needs_review.csv` | ~200 | Low-confidence or conflicting cards |
| `full_catalog_report.json` | — | Timings, batch stats, final counts |

### CSV columns (highlights)

| Column | Meaning |
|--------|---------|
| `card_id`, `card_name`, `set_name`, `card_number` | Card identity |
| `primary_location` | Best-guess illustrated location |
| `region` | Game region (Kanto, Johto, …) |
| `map_location_type` | `named` · `generic` · `abstract` · `unmapped` |
| `is_mappable` | `True` if plottable (named, generic, or abstract with coords) |
| `latitude`, `longitude` | Geocoded coordinates |
| `geocode_source` | `gazetteer` (precise) · `region_fallback` (centroid) |
| `confidence` | Model confidence 0–1 |
| `habitats` | PokeAPI habitat tags for species on card |
| `game_alignment` | `aligned` · `partial` · `conflicting` · `not_applicable` |
| `visual_cues`, `reasoning` | What the model saw and why |
| `merge_corrections` | Post-processing fixes applied |

### Full-catalog quality snapshot

| Metric | Value |
|--------|-------|
| Cards ingested | 20,359 |
| Annotated & exported | 20,301 |
| Mappable | 70% |
| Named locations | 35% |
| Mean confidence | 0.87 |
| Image failures | 53 (404 URLs, mostly promos) |

---

## CLI reference

```bash
# ── Ingest ──────────────────────────────────────────────────────────
pokemon-localizer ingest --set "Obsidian Flames"
pokemon-localizer ingest --all-english          # skip complete sets automatically
pokemon-localizer ingest --first 10             # oldest 10 sets by release date

# ── Reference data ────────────────────────────────────────────────────
pokemon-localizer reference                     # build PokeAPI caches
pokemon-localizer reference --force             # rebuild from scratch

# ── Annotation ─────────────────────────────────────────────────────
pokemon-localizer annotate --pilot 50           # realtime, for prompt tuning
pokemon-localizer annotate --batch --wait       # chunked batch (recommended)
pokemon-localizer annotate --batch --chunk-size 200
pokemon-localizer annotate --resume             # poll + parse in-flight jobs

# ── Finish ─────────────────────────────────────────────────────────
pokemon-localizer merge
pokemon-localizer export                        # parquet + CSV + sidecars
pokemon-localizer status

# ── One-shot ───────────────────────────────────────────────────────
pokemon-localizer run --all-english --batch
pokemon-localizer run --set "Base" --pilot 10
```

---

## Long-running jobs

Full-catalog annotation is an **overnight job**. These tools keep it alive:

| Script | What it does |
|--------|--------------|
| `scripts/supervise_full_catalog.sh` | Auto-restart on failure until `full_catalog_report.json` exists |
| `scripts/watch_catalog.sh` | Live terminal dashboard with progress bar |
| `scripts/monitor_catalog.py` | Background watcher + status JSON every 5 min |
| `scripts/run_full_catalog.py` | Phase-aware runner with `--resume` and `--phase annotate` |

**Checkpoint file:** `data/output/catalog_checkpoint.json` — tracks last completed phase and set.

**Logs:**

```
data/output/full_catalog_run.log      # pipeline stdout
data/output/catalog_monitor_status.json
data/output/supervisor.log
```

---

## Configuration

All tunables live in `.env` (see `.env.example`):

| Variable | Default | Effect |
|----------|---------|--------|
| `BATCH_CHUNK_SIZE` | `200` | Cards per Gemini batch job |
| `BATCH_POLL_INTERVAL` | `30` | Seconds between batch status checks |
| `BATCH_STALE_MINUTES` | `45` | Cancel + retry stuck Gemini jobs |
| `GEMINI_UPLOAD_WORKERS` | `4` | Parallel image uploads (keep low) |
| `DOWNLOAD_WORKERS` | `12` | Parallel image downloads |
| `IMAGE_MAX_PIXELS` | `1024` | Downscale hires art before upload |
| `ANNOTATION_MODEL` | `gemini-2.5-flash` | Vision model |

---

## Architecture

Stage-based agents — no LLM-to-LLM loops, predictable cost and recovery.

```mermaid
flowchart LR
  subgraph ingest [CatalogAgent]
    A[pokemontcg.io API] --> B[(SQLite)]
    A --> C[card_images/]
  end
  subgraph ref [ReferenceAgent]
    D[PokeAPI] --> E[locations.json<br/>species_habitats.json]
    E --> F[per-card context JSON]
  end
  subgraph vision [VisionAgent]
    G[Gemini File API] --> H[batch JSONL]
    H --> I[Gemini Batch API]
    I --> J[vision_results]
  end
  subgraph merge [MergeAgent]
    J --> K[merge priors<br/>geocode<br/>promote generic]
    K --> L[CSV / parquet]
  end
  ingest --> ref --> vision --> merge
```

| Agent | Responsibility |
|-------|----------------|
| **CatalogAgent** | Fetch card metadata + hi-res images; skip complete sets |
| **ReferenceAgent** | PokeAPI location ontology, habitats, encounter lists per card |
| **VisionAgent** | Multimodal location annotation (pilot or chunked batch) |
| **MergeAgent** | Reconcile vision + habitat/set priors; geocode; export |

**Resilience built in:**
- Raw REST client with timeouts (SDK hangs on newer sets)
- Gemini File API cache in SQLite (no re-upload on batch rebuild)
- Incremental submit/poll (3 chunks at a time, survives restarts)
- Thread-safe uploads + stale-batch recovery

---

## Data layout

```
data/
├── state.db                      # catalog, annotations, job log, upload cache
├── card_images/{set_prefix}/     # hi-res PNGs (gitignored)
├── reference/
│   ├── locations.json            # game location ontology
│   ├── species_habitats.json
│   └── location_coordinates.json # geocoding gazetteer
└── output/
    ├── pokemon_card_locations.csv           ← main deliverable
    ├── pokemon_card_locations_map_ready.csv
    ├── annotations.parquet
    ├── full_catalog_report.json
    └── catalog_checkpoint.json
```

> `data/` is gitignored. Regenerate after clone with ingest + reference + annotate.

---

## Quality notes

**What works well**
- Broad coverage across all 173 English sets
- High confidence scores (mean 0.87)
- Strong merge promotions (generic → named via game encounters)
- Incremental ingest skips sets already on disk

**Known limitations**
- ~30% of cards have **abstract/studio** backgrounds (early holo art, promos)
- ~34% are **generic** biomes ("Generic Kanto Grassland") not named landmarks
- Geocoding for named locations is often a **region centroid** — expand `location_coordinates.json` for precision
- PokeAPI habitat data is sparse for Gen 4+ species (soft signal only)
- 53 cards have missing images (404 from pokemontcg.io)

**Tips for better map results**
- Filter `map_location_type == 'named'` and `geocode_source == 'gazetteer'`
- Use `pokemon_card_locations_map_ready.csv` as your starting point
- Re-run `scripts/generate_location_coordinates.py` after adding landmarks

---

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| Job died mid-run | `./scripts/supervise_full_catalog.sh` or `--resume` |
| Stuck on `JOB_STATE_RUNNING` | Wait up to 45 min; stale recovery cancels and retries |
| `400 Bad Request` on Gemini upload | Fixed in latest code (thread-safe client); restart annotate phase |
| Ingest hangs on a set | Raw API has 60s timeout; set logged as failed, continues |
| `dacite` error on new sets | Use current code — bypasses SDK for card queries |
| Orphan `BATCHED` cards | Auto-reset before new submissions; or `annotate --resume` |

```bash
# Check state anytime
pokemon-localizer status
cat data/output/catalog_monitor_status.json
```

---

## Development

```bash
pytest                          # unit tests
pytest tests/test_tcg_api.py    # API client retries
python -m pokemon_card_localizer.cli --help
```

**Benchmark first N sets:**

```bash
python scripts/run_benchmark.py --first 80
```

---

## Disclaimer

Card images are used for local research only. Not affiliated with or endorsed by The Pokémon Company, Nintendo, Creatures, or GAME FREAK.

---

<p align="center">
  <sub>Built for researchers who want to know <em>where</em> the art lives — not just <em>what</em> Pokémon is on the card.</sub>
</p>
