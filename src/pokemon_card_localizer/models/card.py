from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class CardStatus(str, Enum):
    PENDING = "pending"
    INGESTED = "ingested"
    IMAGE_DOWNLOADED = "image_downloaded"
    IMAGE_FAILED = "image_failed"
    BATCHED = "batched"
    DONE = "done"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"


class AlternateLocation(BaseModel):
    location_name: str
    region: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)


class GameComparison(BaseModel):
    alignment: str = "not_applicable"  # aligned | partial | conflicting | not_applicable
    closest_game_location: str | None = None
    closest_game: str | None = None
    note: str = ""


class LocationAnnotation(BaseModel):
    card_id: str
    primary_location_name: str
    primary_region: str | None = None
    location_category: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_sources: list[str] = Field(default_factory=list)
    visual_cues: list[str] = Field(default_factory=list)
    alternate_locations: list[AlternateLocation] = Field(default_factory=list)
    is_abstract_background: bool = False
    reasoning: str = ""
    game_comparison: GameComparison | None = None


class MergedAnnotation(LocationAnnotation):
    habitat_ref: list[str] = Field(default_factory=list)
    set_region_prior: str | None = None
    merge_corrections: list[str] = Field(default_factory=list)
    is_mappable: bool = False
    map_location_type: str = "unmapped"  # named | generic | abstract | unmapped
    game_encounters_json: dict[str, Any] | None = None
    game_encounters_in_set_region: list[str] = Field(default_factory=list)
    annotation_version: str = "v1"
    model: str = ""
    annotated_at: str = ""


class CardRecord(BaseModel):
    id: str
    name: str
    number: str
    set_id: str
    set_name: str
    set_series: str | None = None
    artist: str | None = None
    rarity: str | None = None
    supertype: str | None = None
    subtypes: list[str] = Field(default_factory=list)
    national_pokedex_numbers: list[int] = Field(default_factory=list)
    flavor_text: str | None = None
    image_large_url: str | None = None
    image_small_url: str | None = None
    image_path: str | None = None
    status: CardStatus = CardStatus.PENDING
    card_json: dict[str, Any] = Field(default_factory=dict)
