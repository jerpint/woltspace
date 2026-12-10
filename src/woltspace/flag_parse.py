"""The lodge's one on/off rule, container/lib/flag_parse.py, for the CLI side.

Loaded from the install (checkout or wheel bundle) by path, so there is one
copy of the logic and no sys.path change. See that module for the rule.
"""

from __future__ import annotations

import importlib.util

from .layout import installation_root

_spec = importlib.util.spec_from_file_location(
    "woltspace._flag_parse", installation_root() / "container" / "lib" / "flag_parse.py")
if _spec is None or _spec.loader is None:
    raise ImportError("container/lib/flag_parse.py is missing from this install")
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)

ON_WORDS, OFF_WORDS = _module.ON_WORDS, _module.OFF_WORDS
parse, enabled, switch = _module.parse, _module.enabled, _module.switch
