"""The command grammar: prefix rules per medium, keyword mapping, arg counts."""

from mmmrpg.engine import vocab_es
from mmmrpg.engine.commands import VERBS, parse_command


# --- DM: the whole message is a command --------------------------------

def test_dm_buy():
    tag, cmd = parse_command("comprar espada_corta", source="dm")
    assert tag == "command"
    assert (cmd.verb, cmd.args, cmd.route) == ("buy", ["espada_corta"], "dm")


def test_dm_tolerates_leading_prefix():
    tag, cmd = parse_command("!comprar pocion", source="dm")
    assert tag == "command" and cmd.verb == "buy"


def test_dm_unknown_verb_is_error():
    tag, msg = parse_command("volar", source="dm")
    assert tag == "error" and "volar" in msg


def test_dm_missing_args_is_error():
    tag, msg = parse_command("comprar", source="dm")
    assert tag == "error" and "comprar" in msg  # usage hint mentions the keyword


def test_create_keeps_free_text_name():
    tag, cmd = parse_command("crear Grognak el Terrible", source="dm")
    assert tag == "command"
    assert cmd.verb == "create" and cmd.arg_text == "Grognak el Terrible"


def test_alias_inv_maps_to_inventory():
    tag, cmd = parse_command("inv", source="dm")
    assert tag == "command" and cmd.verb == "inventory"


# --- channel: prefix required ------------------------------------------

def test_channel_prefixed_command():
    tag, cmd = parse_command("!atacar goblin", source="channel")
    assert tag == "command"
    assert (cmd.verb, cmd.args, cmd.route) == ("attack", ["goblin"], "channel")


def test_channel_without_prefix_is_chat():
    tag, payload = parse_command("atacar goblin", source="channel")
    assert tag == "chat" and payload is None


def test_channel_bare_prefix_is_error():
    tag, _ = parse_command("!", source="channel")
    assert tag == "error"


def test_dm_bare_prefix_is_error():
    tag, _ = parse_command("!", source="dm")   # must not crash (was IndexError)
    assert tag == "error"


def test_empty_is_empty():
    assert parse_command("   ", source="dm") == ("empty", None)


# --- registry consistency ----------------------------------------------

def test_every_keyword_maps_to_a_known_verb():
    for kw, verb in vocab_es.KEYWORDS.items():
        assert verb in VERBS, f"keyword '{kw}' maps to unknown verb '{verb}'"


def test_every_verb_has_help():
    assert set(vocab_es.COMMAND_HELP) == set(VERBS), "every verb needs a COMMAND_HELP entry"


def test_a_keyword_ignores_case_and_accents():
    """A phone keyboard writes «misión» or «Ayuda»; names already matched
    that way, keywords did not."""
    for typed in ("misión", "MISION", "Ayuda"):
        tag, cmd = parse_command(typed, source="dm")
        assert tag == "command", typed
