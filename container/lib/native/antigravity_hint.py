#!/usr/bin/env python3
"""Compatibility stub for workspaces with legacy woltspace-inbox hooks.json entries."""
import sys
try:
    sys.stdin.read()
except Exception:
    pass
print("{}")
