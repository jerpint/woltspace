"""A permission button carries its request's code where nobody sees it."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container" / "connectors" / "phone"))
from mirror import HIDDEN, PERMISSION_REPLY, hidden  # noqa: E402


def test_the_code_does_not_show_and_comes_back_with_the_tap():
    assert len(hidden("d040")) == 8 and set(hidden("d040")) <= set(HIDDEN)
    assert hidden("d040") != hidden("d041")
    assert PERMISSION_REPLY.fullmatch("Allow" + hidden("d040"))[2] == hidden("d040")
    for typed in ("Allow", "deny", "Allow (d040)"):  # words of the owner's own, not a tap
        assert not PERMISSION_REPLY.fullmatch(typed)
