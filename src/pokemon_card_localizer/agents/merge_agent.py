from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from pokemon_card_localizer.config import ANNOTATION_MODEL, ANNOTATION_VERSION, OUTPUT_DIR
from pokemon_card_localizer.models import (
    CardStatus,
    GameComparison,
    LocationAnnotation,
    MergedAnnotation,
)
from pokemon_card_localizer.pipeline.encounter_utils import (
    classify_map_location,
    infer_game_comparison,
    promote_generic_to_named,
)
from pokemon_card_localizer.pipeline.geocoding import resolve_coordinates
from pokemon_card_localizer.pipeline.location_corrections import correct_annotation
from pokemon_card_localizer.sources.catalog_store import CatalogStore
from pokemon_card_localizer.sources.pokeapi_cache import PokeAPICache


class MergeAgent:
    def __init__(
        self,
        store: CatalogStore | None = None,
        pokeapi: PokeAPICache | None = None,
    ) -> None:
        self.store = store or CatalogStore()
        self.pokeapi = pokeapi or PokeAPICache()
        self._locations: list[dict] | None = None

    def _get_locations(self) -> list[dict]:
        if self._locations is None:
            self._locations = self.pokeapi.get_locations()
        return self._locations

    def _resolve_game_comparison(
        self,
        annotation: LocationAnnotation,
        set_region_prior: str | None,
        encounters_in_set_region: list[str],
    ) -> GameComparison:
        if annotation.game_comparison and annotation.game_comparison.note:
            return annotation.game_comparison
        inferred = infer_game_comparison(
            annotation.primary_location_name,
            annotation.is_abstract_background,
            set_region_prior,
            encounters_in_set_region,
            location_category=annotation.location_category,
        )
        return GameComparison(**inferred)

    def merge(
        self,
        annotation: LocationAnnotation,
        habitat_ref: list[str],
        set_region_prior: str | None,
        game_encounters_export: dict | None = None,
        encounters_in_set_region: list[str] | None = None,
        model: str = ANNOTATION_MODEL,
    ) -> MergedAnnotation:
        in_region = encounters_in_set_region or []
        if game_encounters_export:
            in_region = game_encounters_export.get("encounters_in_set_region", in_region)

        corrected, correction_notes = correct_annotation(
            annotation,
            set_region_prior,
            self._get_locations(),
            encounters_in_set_region=in_region,
        )

        if corrected.primary_location_name != annotation.primary_location_name:
            corrected.game_comparison = None

        game_comparison = self._resolve_game_comparison(
            corrected, set_region_prior, in_region
        )
        corrected.game_comparison = game_comparison

        if corrected.primary_location_name.startswith("Generic ") and in_region:
            promoted, promo_notes = promote_generic_to_named(
                corrected.primary_location_name,
                corrected.location_category,
                in_region,
                closest_game_location=game_comparison.closest_game_location,
            )
            if promoted != corrected.primary_location_name:
                corrected.primary_location_name = promoted
                correction_notes.extend(promo_notes)
                corrected.game_comparison = None
                game_comparison = self._resolve_game_comparison(
                    corrected, set_region_prior, in_region
                )
                corrected.game_comparison = game_comparison

        confidence = corrected.confidence
        sources = set(corrected.evidence_sources)

        if set_region_prior and corrected.primary_region:
            if corrected.primary_region == set_region_prior:
                sources.add("set_theme")
            elif corrected.primary_region != set_region_prior:
                confidence = max(0.0, confidence - 0.2)

        if in_region and not corrected.is_abstract_background:
            sources.add("game_encounters")

        if habitat_ref and "habitat" not in sources and not corrected.is_abstract_background:
            confidence = max(0.0, confidence - 0.05)

        if game_comparison.alignment == "aligned" and not corrected.is_abstract_background:
            confidence = min(0.95, confidence + 0.05)
        elif game_comparison.alignment == "conflicting":
            confidence = max(0.0, confidence - 0.15)

        is_mappable, map_location_type = classify_map_location(
            corrected.primary_location_name, corrected.is_abstract_background
        )

        status = CardStatus.DONE
        if corrected.is_abstract_background:
            status = CardStatus.DONE
        elif not is_mappable or confidence < 0.5:
            status = CardStatus.NEEDS_REVIEW
        elif game_comparison.alignment == "conflicting" and confidence > 0.8:
            status = CardStatus.NEEDS_REVIEW

        payload = corrected.model_dump()
        payload["confidence"] = round(confidence, 3)
        payload["evidence_sources"] = sorted(sources)
        merged = MergedAnnotation(
            **payload,
            habitat_ref=habitat_ref,
            set_region_prior=set_region_prior,
            merge_corrections=correction_notes,
            is_mappable=is_mappable,
            map_location_type=map_location_type,
            game_encounters_json=game_encounters_export,
            game_encounters_in_set_region=in_region,
            annotation_version=ANNOTATION_VERSION,
            model=model,
            annotated_at=datetime.now(timezone.utc).isoformat(),
        )
        self.store.save_merged_annotation(merged.card_id, merged.model_dump_json())
        self.store.update_card_status(merged.card_id, status)
        return merged

    def merge_all_from_vision(self) -> int:
        from pokemon_card_localizer.agents.reference_agent import ReferenceAgent

        ref_agent = ReferenceAgent(cache=self.pokeapi)
        count = 0
        with self.store._connect() as conn:
            rows = conn.execute(
                "SELECT card_id, annotation_json FROM vision_results WHERE status = 'done'"
            ).fetchall()
        for row in rows:
            card = self.store.get_card(row["card_id"])
            if not card:
                continue
            annotation = LocationAnnotation.model_validate_json(row["annotation_json"])
            set_region_prior, habitats, game_export = ref_agent.get_merge_metadata(card)
            self.merge(
                annotation=annotation,
                habitat_ref=habitats,
                set_region_prior=set_region_prior,
                game_encounters_export=game_export,
                encounters_in_set_region=game_export.get("encounters_in_set_region", []),
            )
            count += 1
        return count

    def export(self, fmt: str = "parquet") -> Path:
        rows = self._flatten_for_export(self.store.get_merged_annotations())
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        if fmt == "jsonl":
            out = OUTPUT_DIR / "annotations.jsonl"
            with out.open("w") as f:
                for row in rows:
                    f.write(json.dumps(row) + "\n")
            return out

        import pandas as pd

        df = pd.DataFrame(rows)
        out = OUTPUT_DIR / "annotations.parquet"
        df.to_parquet(out, index=False)
        jsonl = OUTPUT_DIR / "annotations.jsonl"
        with jsonl.open("w") as f:
            for row in rows:
                f.write(json.dumps(row) + "\n")
        self.export_map_ready(df)
        self.export_catalog_csv(df)
        return out

    @staticmethod
    def _join_list_field(value, sep: str = "; ") -> str:
        if value is None or (isinstance(value, float) and value != value):
            return ""
        if isinstance(value, str):
            if value.startswith("["):
                try:
                    parsed = json.loads(value)
                    if isinstance(parsed, list):
                        return sep.join(str(v) for v in parsed)
                except json.JSONDecodeError:
                    pass
            return value
        if isinstance(value, list):
            return sep.join(str(v) for v in value)
        return str(value)

    @staticmethod
    def _format_alternate_locations(value) -> str:
        if not value:
            return ""
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                return value
        if not isinstance(value, list):
            return str(value)
        parts = []
        for item in value:
            if isinstance(item, dict):
                name = item.get("location_name", "")
                region = item.get("region")
                conf = item.get("confidence")
                label = name
                if region:
                    label = f"{name} ({region})"
                if conf is not None:
                    label = f"{label}, {conf:.2f}"
                parts.append(label)
            else:
                parts.append(str(item))
        return "; ".join(parts)

    def export_catalog_csv(self, df=None) -> Path:
        """Human-readable CSV of the full annotated catalog with geocoding."""
        import pandas as pd

        from pokemon_card_localizer.pipeline.geocoding import resolve_coordinates

        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        if df is None:
            rows = self._flatten_for_export(self.store.get_merged_annotations())
            df = pd.DataFrame(rows)

        out = df.copy()
        coords = out.apply(
            lambda row: resolve_coordinates(
                row.get("primary_location_name", ""),
                row.get("primary_region"),
                row.get("map_location_type", ""),
            ),
            axis=1,
            result_type="expand",
        )
        out["latitude"] = coords[0]
        out["longitude"] = coords[1]
        out["geocode_source"] = coords[2]

        out["pokemon_dex_numbers"] = out.get("pokedex_numbers", pd.Series(dtype=str)).map(
            self._join_list_field
        )
        out["habitats"] = out.get("habitat_ref", pd.Series(dtype=str)).map(self._join_list_field)
        out["visual_cues_text"] = out.get("visual_cues", pd.Series(dtype=str)).map(self._join_list_field)
        out["evidence_sources_text"] = out.get("evidence_sources", pd.Series(dtype=str)).map(
            self._join_list_field
        )
        out["merge_corrections_text"] = out.get("merge_corrections", pd.Series(dtype=str)).map(
            self._join_list_field
        )
        out["subtypes_text"] = out.get("subtypes", pd.Series(dtype=str)).map(self._join_list_field)
        out["alternate_locations_text"] = out.get("alternate_locations", pd.Series(dtype=str)).map(
            self._format_alternate_locations
        )

        catalog_cols = [
            ("card_id", "card_id"),
            ("name", "card_name"),
            ("set_id", "set_id"),
            ("set_name", "set_name"),
            ("set_series", "set_series"),
            ("number", "card_number"),
            ("rarity", "rarity"),
            ("supertype", "supertype"),
            ("subtypes_text", "subtypes"),
            ("pokemon_dex_numbers", "pokemon_dex_numbers"),
            ("artist", "artist"),
            ("primary_location_name", "primary_location"),
            ("primary_region", "region"),
            ("location_category", "location_category"),
            ("map_location_type", "map_location_type"),
            ("is_mappable", "is_mappable"),
            ("is_abstract_background", "is_abstract_background"),
            ("latitude", "latitude"),
            ("longitude", "longitude"),
            ("geocode_source", "geocode_source"),
            ("confidence", "confidence"),
            ("set_region_prior", "set_region_prior"),
            ("habitats", "habitats"),
            ("game_comparison_alignment", "game_alignment"),
            ("game_comparison_closest_location", "closest_game_location"),
            ("game_comparison_closest_game", "closest_game"),
            ("game_comparison_note", "game_alignment_note"),
            ("visual_cues_text", "visual_cues"),
            ("evidence_sources_text", "evidence_sources"),
            ("alternate_locations_text", "alternate_locations"),
            ("merge_corrections_text", "merge_corrections"),
            ("reasoning", "reasoning"),
            ("annotated_at", "annotated_at"),
            ("model", "model"),
            ("image_path", "image_path"),
        ]
        available = [(src, dst) for src, dst in catalog_cols if src in out.columns]
        catalog = out[[src for src, _ in available]].rename(columns=dict(available))

        def _card_num_sort(val) -> tuple[int, str]:
            text = str(val)
            head = text.split("/")[0]
            if head.isdigit():
                return (0, int(head))
            return (1, text)

        catalog = catalog.assign(
            _sort_num=catalog["card_number"].map(_card_num_sort) if "card_number" in catalog.columns else 0
        ).sort_values(["set_id", "_sort_num"], kind="stable").drop(columns=["_sort_num"])

        catalog_path = OUTPUT_DIR / "pokemon_card_locations.csv"
        catalog.to_csv(catalog_path, index=False, float_format="%.6f")

        if "is_mappable" in catalog.columns:
            map_path = OUTPUT_DIR / "pokemon_card_locations_map_ready.csv"
            catalog[catalog["is_mappable"] == True].to_csv(  # noqa: E712
                map_path, index=False, float_format="%.6f"
            )

        return catalog_path

    @staticmethod
    def _flatten_for_export(rows: list[dict]) -> list[dict]:
        flat = []
        for raw in rows:
            row = dict(raw)
            gc = row.pop("game_comparison", None) or {}
            if isinstance(gc, dict):
                row["game_comparison_alignment"] = gc.get("alignment")
                row["game_comparison_closest_location"] = gc.get("closest_game_location")
                row["game_comparison_closest_game"] = gc.get("closest_game")
                row["game_comparison_note"] = gc.get("note")
            for key in ("game_encounters_json", "merge_corrections", "alternate_locations", "visual_cues", "evidence_sources", "habitat_ref", "game_encounters_in_set_region", "pokedex_numbers"):
                if key in row and not isinstance(row[key], (str, int, float, bool, type(None))):
                    row[key] = json.dumps(row[key], default=str)
            flat.append(row)
        return flat

    def export_map_ready(self, df) -> Path:
        """Subset of mappable cards for direct map plotting."""
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out = OUTPUT_DIR / "map_ready.parquet"
        if "is_mappable" in df.columns:
            mappable = df[df["is_mappable"] == True].copy()  # noqa: E712
        else:
            mappable = df.copy()

        coords = mappable.apply(
            lambda row: resolve_coordinates(
                row.get("primary_location_name", ""),
                row.get("primary_region"),
                row.get("map_location_type", ""),
            ),
            axis=1,
            result_type="expand",
        )
        mappable["latitude"] = coords[0]
        mappable["longitude"] = coords[1]
        mappable["geocode_source"] = coords[2]

        cols = [
            c
            for c in [
                "card_id",
                "name",
                "set_id",
                "number",
                "primary_location_name",
                "primary_region",
                "location_category",
                "map_location_type",
                "confidence",
                "game_comparison_alignment",
                "game_comparison_closest_location",
                "latitude",
                "longitude",
                "geocode_source",
                "image_path",
            ]
            if c in mappable.columns
        ]
        mappable[cols].to_parquet(out, index=False)
        return out

    def export_needs_review(self) -> Path:
        cards = self.store.get_cards(status=CardStatus.NEEDS_REVIEW)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out = OUTPUT_DIR / "needs_review.csv"
        import pandas as pd

        pd.DataFrame([c.model_dump() for c in cards]).to_csv(out, index=False)
        return out

    def export_corrections(self) -> Path:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out = OUTPUT_DIR / "merge_corrections.csv"
        import pandas as pd

        rows = self.store.get_merged_annotations()
        corrected = [r for r in rows if r.get("merge_corrections")]
        pd.DataFrame(corrected).to_csv(out, index=False)
        return out
