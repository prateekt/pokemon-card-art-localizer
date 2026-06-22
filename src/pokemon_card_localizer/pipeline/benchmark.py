from __future__ import annotations

import json
import resource
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from pokemon_card_localizer.config import CARD_IMAGES_DIR, DATA_DIR, OUTPUT_DIR, REFERENCE_DIR


def rss_mb() -> float:
    """Current process RSS in megabytes."""
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return usage / (1024 * 1024)
    return usage / 1024


def dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return round(total / (1024 * 1024), 1)


@dataclass
class ResourceMonitor:
    interval_sec: float = 5.0
    samples: list[dict[str, float]] = field(default_factory=list)
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        self.samples.append({"elapsed_sec": 0.0, "rss_mb": round(rss_mb(), 1)})

        def loop() -> None:
            t0 = time.perf_counter()
            while not self._stop.wait(self.interval_sec):
                self.samples.append(
                    {
                        "elapsed_sec": round(time.perf_counter() - t0, 1),
                        "rss_mb": round(rss_mb(), 1),
                    }
                )

        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def stop(self) -> dict[str, Any]:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self.samples.append({"elapsed_sec": self.samples[-1]["elapsed_sec"] if self.samples else 0, "rss_mb": round(rss_mb(), 1)})
        peak = max(s["rss_mb"] for s in self.samples) if self.samples else 0
        return {
            "peak_rss_mb": peak,
            "final_rss_mb": round(rss_mb(), 1),
            "sample_count": len(self.samples),
        }


def disk_snapshot() -> dict[str, float]:
    return {
        "data_dir_mb": dir_size_mb(DATA_DIR),
        "card_images_mb": dir_size_mb(CARD_IMAGES_DIR),
        "reference_mb": dir_size_mb(REFERENCE_DIR),
        "output_mb": dir_size_mb(OUTPUT_DIR),
    }


def accuracy_report(df: pd.DataFrame, set_names: list[str] | None = None) -> dict[str, Any]:
    if df.empty:
        return {"error": "no merged annotations"}

    pilot = df[df["set_name"].isin(set_names)] if set_names and "set_name" in df.columns else df
    locatable = pilot[~pilot["is_abstract_background"].fillna(False)]
    mappable = pilot[pilot["is_mappable"] == True]  # noqa: E712

    conf = pilot["confidence"].astype(float)
    gc = pilot.get("game_comparison_alignment", pd.Series(dtype=str))

    generic_to_named = 0
    if "merge_corrections" in pilot.columns:
        for raw in pilot["merge_corrections"].fillna("[]"):
            text = raw if isinstance(raw, str) else json.dumps(raw)
            if "generic_to_named_encounter" in text:
                generic_to_named += 1

    geocoded = 0
    if "latitude" in pilot.columns:
        geocoded = int(pilot[pilot["is_mappable"] == True]["latitude"].notna().sum())  # noqa: E712

    named_count = int((mappable["map_location_type"] == "named").sum()) if len(mappable) else 0
    generic_count = int((mappable["map_location_type"] == "generic").sum()) if len(mappable) else 0

    return {
        "cards_total": int(len(pilot)),
        "abstract_or_studio": int(pilot["is_abstract_background"].fillna(False).sum()),
        "locatable": int(len(locatable)),
        "mappable": int(len(mappable)),
        "mappable_named": named_count,
        "mappable_generic": generic_count,
        "mappable_named_pct": round(100 * named_count / len(mappable), 1) if len(mappable) else 0,
        "needs_review_status": int((pilot.get("status", pd.Series()) == "needs_review").sum())
        if "status" in pilot.columns
        else None,
        "confidence_mean": round(float(conf.mean()), 3),
        "confidence_median": round(float(conf.median()), 3),
        "confidence_lt_0_5": int((conf < 0.5).sum()),
        "confidence_lt_0_7": int((conf < 0.7).sum()),
        "game_aligned": int((gc == "aligned").sum()),
        "game_partial": int((gc == "partial").sum()),
        "game_conflicting": int((gc == "conflicting").sum()),
        "game_not_applicable": int((gc == "not_applicable").sum()),
        "generic_to_named_promotions": generic_to_named,
        "geocoded_mappable": geocoded,
        "geocode_coverage_pct": round(100 * geocoded / len(mappable), 1) if len(mappable) else 0,
        "by_set": pilot.groupby("set_name").agg(
            cards=("card_id", "count"),
            mappable=("is_mappable", "sum"),
            mean_confidence=("confidence", "mean"),
        ).round(3).to_dict("index")
        if "set_name" in pilot.columns
        else {},
    }


def production_readiness(
    accuracy: dict[str, Any],
    timings: dict[str, float],
    ingest: dict[str, Any],
    cards_total: int,
) -> dict[str, Any]:
    checks: dict[str, Any] = {}

    mappable = accuracy.get("mappable", 0)
    named_pct = accuracy.get("mappable_named_pct", 0)
    checks["named_location_rate"] = {
        "value": named_pct,
        "threshold": 75.0,
        "pass": named_pct >= 75.0,
    }
    checks["confidence_mean"] = {
        "value": accuracy.get("confidence_mean", 0),
        "threshold": 0.85,
        "pass": accuracy.get("confidence_mean", 0) >= 0.85,
    }
    checks["low_confidence_rate"] = {
        "value": round(100 * accuracy.get("confidence_lt_0_5", 0) / max(cards_total, 1), 2),
        "threshold": 1.0,
        "pass": accuracy.get("confidence_lt_0_5", 0) / max(cards_total, 1) <= 0.01,
    }
    checks["geocode_coverage"] = {
        "value": accuracy.get("geocode_coverage_pct", 0),
        "threshold": 95.0,
        "pass": accuracy.get("geocode_coverage_pct", 0) >= 95.0,
    }
    image_fail = int(ingest.get("images_failed", 0))
    images_ok = int(ingest.get("images_ok", 0))
    image_total = image_fail + images_ok
    fail_pct = round(100 * image_fail / max(image_total, 1), 2)
    checks["image_failure_rate"] = {
        "value": fail_pct,
        "threshold": 2.0,
        "pass": fail_pct <= 2.0,
    }

    annotate_sec = timings.get("annotate_sec", 0)
    cards_per_min = round(cards_total / max(annotate_sec / 60, 0.01), 1) if annotate_sec else 0
    checks["annotation_throughput_cpm"] = {
        "value": cards_per_min,
        "threshold": 50.0,
        "pass": cards_per_min >= 50.0 or annotate_sec == 0,
    }

    passed = sum(1 for c in checks.values() if c["pass"])
    return {
        "checks": checks,
        "passed": passed,
        "total": len(checks),
        "ready_for_full_catalog": passed == len(checks),
    }


def extrapolate_full_catalog(
    benchmark_cards: int,
    benchmark_timings: dict[str, float],
    full_catalog_cards: int = 20340,
) -> dict[str, Any]:
    scale = full_catalog_cards / max(benchmark_cards, 1)
    return {
        "benchmark_cards": benchmark_cards,
        "full_catalog_cards_est": full_catalog_cards,
        "scale_factor": round(scale, 2),
        "estimated_timings_sec": {
            stage: round(sec * scale if stage != "annotate_sec" else sec * scale, 0)
            for stage, sec in benchmark_timings.items()
            if stage != "total_sec"
        },
        "estimated_total_hours": round(
            sum(
                sec * scale
                for stage, sec in benchmark_timings.items()
                if stage != "total_sec"
            )
            / 3600,
            1,
        ),
        "notes": (
            "Annotation time scales with Gemini batch queue latency; "
            "parallel chunk polling reduces wall time vs sequential. "
            "Ingest scales with new image downloads."
        ),
    }
