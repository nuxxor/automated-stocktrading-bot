"""
Stock Trading Signal CLI.
"""

__all__ = ["cli", "main"]


def __getattr__(name: str):
    if name in __all__:
        from . import main as _main
        return getattr(_main, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
