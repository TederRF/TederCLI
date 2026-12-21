"""Antenna Studio, the desktop GUI for antenna-cli."""

from __future__ import annotations


def main() -> None:
    from .app import run

    run()


__all__ = ["main"]
