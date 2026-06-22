from __future__ import annotations

import json
from typing import Optional

import typer

from pokemon_card_localizer.config import BATCH_CHUNK_SIZE, ensure_data_dirs
from pokemon_card_localizer.pipeline.orchestrator import JobContext, Orchestrator

app = typer.Typer(help="Pokemon Card Location Annotation pipeline")


def _orchestrator() -> Orchestrator:
    ensure_data_dirs()
    from pokemon_card_localizer.agents.catalog_agent import CatalogAgent
    from pokemon_card_localizer.agents.merge_agent import MergeAgent
    from pokemon_card_localizer.agents.reference_agent import ReferenceAgent
    from pokemon_card_localizer.agents.vision_agent import VisionAgent
    from pokemon_card_localizer.sources.catalog_store import CatalogStore
    from pokemon_card_localizer.sources.pokeapi_cache import PokeAPICache

    store = CatalogStore()
    pokeapi = PokeAPICache()
    reference = ReferenceAgent(cache=pokeapi)
    ctx = JobContext(
        store=store,
        pokeapi=pokeapi,
        reference=reference,
        catalog=CatalogAgent(store=store),
        vision=VisionAgent(store=store, reference_agent=reference),
        merge=MergeAgent(store=store, pokeapi=pokeapi),
    )
    return Orchestrator(ctx)


@app.command()
def ingest(
    set_name: Optional[str] = typer.Option(None, "--set", help="Set name, e.g. 'Obsidian Flames'"),
    all_english: bool = typer.Option(False, "--all-english", help="Ingest all English sets"),
    first: Optional[int] = typer.Option(None, "--first", help="Ingest first N sets by release date"),
    force: bool = typer.Option(False, "--force", help="Re-ingest even if set is complete"),
    no_images: bool = typer.Option(False, "--no-images", help="Skip image download"),
):
    """Download card metadata and hi-res art from pokemontcg.io."""
    orch = _orchestrator()
    if first is not None:
        result = orch.run_ingest(first_n=first, force=force, download_images=not no_images)
        typer.echo(json.dumps(result, indent=2))
        return
    if all_english:
        result = orch.run_ingest(all_english=True, force=force, download_images=not no_images)
        typer.echo(json.dumps(result, indent=2))
        return
    if not set_name:
        raise typer.BadParameter("Provide --set, --first N, or --all-english")
    result = orch.run_ingest(set_name=set_name, force=force, download_images=not no_images)
    typer.echo(json.dumps(result, indent=2))


@app.command()
def reference(
    force: bool = typer.Option(False, "--force", help="Rebuild reference cache"),
):
    """Build PokeAPI location ontology and species habitat cache."""
    orch = _orchestrator()
    result = orch.run_reference(force=force)
    typer.echo(json.dumps(result, indent=2))


@app.command("annotate")
def annotate_cmd(
    pilot: Optional[int] = typer.Option(None, "--pilot", help="Annotate N cards in realtime (prompt tuning)"),
    batch: bool = typer.Option(False, "--batch", help="Submit chunked Gemini batch jobs"),
    limit: Optional[int] = typer.Option(None, "--limit", help="Limit cards for batch/pilot"),
    chunk_size: int = typer.Option(BATCH_CHUNK_SIZE, "--chunk-size", help="Cards per batch job"),
    job_name: Optional[str] = typer.Option(None, "--job-name", help="Existing batch job to poll/parse"),
    resume: bool = typer.Option(False, "--resume", help="Poll/parse in-flight batch jobs from job log"),
    wait: bool = typer.Option(False, "--wait", help="Wait for batch job(s) and parse results"),
):
    """Run Gemini multimodal location annotation."""
    orch = _orchestrator()
    if resume:
        result = orch.run_batch_resume()
        typer.echo(json.dumps(result, indent=2))
        return
    if pilot is not None:
        count = orch.run_annotate_pilot(limit=pilot)
        typer.echo(f"Pilot annotated {count} cards.")
        return
    if job_name:
        if wait:
            state = orch.ctx.vision.poll_batch(job_name)
            if state == "JOB_STATE_SUCCEEDED":
                count = orch.ctx.vision.parse_batch_results(job_name)
                typer.echo(f"Parsed {count} batch results.")
            else:
                typer.echo(f"Batch ended: {state}")
        else:
            count = orch.ctx.vision.parse_batch_results(job_name)
            typer.echo(f"Parsed {count} batch results.")
        return
    if batch:
        if wait:
            result = orch.run_batch_pipeline(limit=limit, chunk_size=chunk_size)
            typer.echo(json.dumps(result, indent=2))
        else:
            jobs = orch.run_batch_submit(limit=limit, chunk_size=chunk_size)
            typer.echo(json.dumps({"jobs": jobs, "count": len(jobs)}, indent=2))
        return
    raise typer.BadParameter("Use --pilot N, --batch, --resume, or --job-name")


@app.command()
def merge():
    """Merge vision annotations with reference signals."""
    orch = _orchestrator()
    count = orch.run_merge()
    typer.echo(f"Merged {count} annotations.")


@app.command()
def export(
    fmt: str = typer.Option("parquet", "--format", help="parquet or jsonl"),
):
    """Export merged annotations dataset."""
    orch = _orchestrator()
    path = orch.run_export(fmt=fmt)
    csv_path = orch.ctx.merge.export_catalog_csv()
    corrections = orch.ctx.merge.export_corrections()
    typer.echo(f"Exported: {path}")
    typer.echo(f"Catalog CSV: {csv_path}")
    typer.echo(f"Merge corrections log: {corrections}")
    review = orch.ctx.merge.export_needs_review()
    typer.echo(f"Needs review: {review}")


@app.command()
def status():
    """Show pipeline status."""
    orch = _orchestrator()
    typer.echo(json.dumps(orch.status(), indent=2))


@app.command()
def run(
    set_name: Optional[str] = typer.Option(None, "--set"),
    all_english: bool = typer.Option(False, "--all-english"),
    first: Optional[int] = typer.Option(None, "--first"),
    skip_ingest: bool = typer.Option(False, "--skip-ingest"),
    skip_reference: bool = typer.Option(False, "--skip-reference"),
    pilot: Optional[int] = typer.Option(None, "--pilot"),
    batch: bool = typer.Option(True, "--batch/--no-batch", help="Use chunked batch annotation"),
    limit: Optional[int] = typer.Option(None, "--limit"),
    chunk_size: int = typer.Option(BATCH_CHUNK_SIZE, "--chunk-size"),
):
    """Run full pipeline stages in order."""
    orch = _orchestrator()
    if not skip_ingest:
        if all_english:
            orch.run_ingest(all_english=True)
        elif first is not None:
            orch.run_ingest(first_n=first)
        elif set_name:
            orch.run_ingest(set_name=set_name)
        else:
            raise typer.BadParameter("Provide --set, --first, or --all-english for ingest")
    if not skip_reference:
        orch.run_reference()
    if pilot is not None:
        orch.run_annotate_pilot(limit=pilot)
    elif batch:
        result = orch.run_batch_pipeline(limit=limit, chunk_size=chunk_size)
        typer.echo(json.dumps(result, indent=2))
    orch.run_merge()
    path = orch.run_export()
    csv_path = orch.ctx.merge.export_catalog_csv()
    typer.echo(f"Pipeline complete. Export: {path}")
    typer.echo(f"Catalog CSV: {csv_path}")


if __name__ == "__main__":
    app()
