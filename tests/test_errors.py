"""The engine's human-facing errors always carry a message to show."""

import pytest

import mmmrpg.engine.errors as errors


@pytest.mark.parametrize("error", ["ContentError", "SaveError"])
def test_human_errors_need_a_message(error):
    cls = getattr(errors, error)
    with pytest.raises(TypeError):
        cls(None)
    assert str(cls("fichero x: falta 'id'")) == "fichero x: falta 'id'"
