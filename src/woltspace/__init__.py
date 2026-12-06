"""Woltspace native control plane."""

from importlib.metadata import PackageNotFoundError, version


def _source_tree_version() -> str:
    """The version a source checkout declares, read from its pyproject.toml."""
    try:
        import tomllib
        from pathlib import Path

        pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
        return str(tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"])
    except Exception:  # no pyproject beside us (e.g. a bundled copy): say so honestly
        return "unknown"


try:
    __version__ = version("woltspace")
except PackageNotFoundError:  # source tree without an installed distribution
    __version__ = _source_tree_version()

__all__ = ["__version__"]
