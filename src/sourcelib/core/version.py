"""The installed version.

Not in ``sourcelib/__init__.py``: the schema generator stamps it into ``x-generator`` and would
otherwise import the package that imports it.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

__all__ = ["__version__"]

try:
    __version__ = version("lncrawl-sourcelib")
except PackageNotFoundError:  # pragma: no cover
    __version__ = "0.0.0"
