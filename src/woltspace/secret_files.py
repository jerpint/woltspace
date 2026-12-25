"""The lodge's one secret list, container/lib/secret_files.py, for the CLI side.

Loaded from the install by path, as flag_parse is. See that module for the rules.
"""

from __future__ import annotations

import importlib.util

from .layout import installation_root

_spec = importlib.util.spec_from_file_location(
    "woltspace._secret_files", installation_root() / "container" / "lib" / "secret_files.py")
if _spec is None or _spec.loader is None:
    raise ImportError("container/lib/secret_files.py is missing from this install")
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)

RULES, SECRET_CONTENT, secret_rule = _module.RULES, _module.SECRET_CONTENT, _module.secret_rule
