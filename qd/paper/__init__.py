"""Tick-accurate local paper trading; no broker order API is present."""

from qd.paper.engine import PaperEngine, get_paper_engine

__all__ = ["PaperEngine", "get_paper_engine"]
