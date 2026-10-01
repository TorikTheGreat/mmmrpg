"""The player-facing language is a campaign choice (mmmrpg/engine/vocab.py).

Marco, 2026-09-27: infrastructure is English; what players read is
localizable, Spanish first, and adopting the game in another language must
be simple — one vocabulary module per language, picked by the campaign.
"""

import pytest

from mmmrpg.engine import vocab, vocab_es
from mmmrpg.engine.errors import ContentError


def test_every_word_of_the_language_reaches_the_engine():
    """Engine modules read `vocab.X`; a word `use()` failed to copy would only
    crash when a player first triggers it, mid-game."""
    vocab.use("es")
    missing = {n for n in vars(vocab_es) if not n.startswith("_")} - set(vars(vocab))
    assert not missing


def test_the_engine_speaks_the_language_in_force():
    vocab.use("es")
    assert vocab.KEYWORDS is vocab_es.KEYWORDS


def test_an_unknown_language_is_refused():
    with pytest.raises(ValueError, match="klingon"):
        vocab.use("klingon")
    assert vocab.KEYWORDS is vocab_es.KEYWORDS          # nothing half-switched


def test_a_campaign_names_a_language_it_has_words_for(tmp_path):
    import shutil
    from pathlib import Path

    from mmmrpg.engine.loader import load_campaign
    root = tmp_path / "c"
    shutil.copytree(Path(__file__).resolve().parent.parent / "content" / "demo", root)
    path = root / "campaign.toml"
    path.write_text(path.read_text(encoding="utf-8").replace('language = "es"', 'language = "tlh"'),
                    encoding="utf-8")
    with pytest.raises(ContentError, match="tlh"):
        load_campaign(path)
