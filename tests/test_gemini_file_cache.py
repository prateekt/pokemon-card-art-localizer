from pathlib import Path

from pokemon_card_localizer.sources.gemini_file_cache import GeminiFileCache


def test_fingerprint_stable(tmp_path: Path):
    img = tmp_path / "card.png"
    img.write_bytes(b"fake-image")
    fp1 = GeminiFileCache.fingerprint(img)
    fp2 = GeminiFileCache.fingerprint(img)
    assert fp1 == fp2
    assert len(fp1) == 64
