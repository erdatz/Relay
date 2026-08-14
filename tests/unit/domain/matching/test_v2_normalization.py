from spotify_to_tidal.domain.matching.v2 import (
    extract_version_tags,
    normalize_text,
    normalize_tokens,
)


def test_normalization_is_accent_insensitive_and_token_aware():
    assert normalize_tokens("Canción del Corazón") == (
        "cancion",
        "del",
        "corazon",
    )
    assert "in" not in normalize_tokens("Shine")


def test_version_tags_require_complete_tokens_and_phrases():
    assert extract_version_tags("Alive") == frozenset()
    assert extract_version_tags("Signal Fire", "Live") == frozenset({"live"})
    assert extract_version_tags("Blue Static", "Club Remix") == frozenset({"remix"})
    assert extract_version_tags("Signal (Sped-Up)") == frozenset({"sped_up"})


def test_unicode_normalization_is_idempotent_and_preserves_cjk():
    normalized = normalize_text("  夜に駆ける — ÉDITION  ")

    assert normalized == "夜に駆ける edition"
    assert normalize_text(normalized) == normalized
