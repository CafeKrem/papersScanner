"""Collect research papers into a citation graph, cluster them, and explore them."""


def main() -> None:
    from .cli import main as run
    raise SystemExit(run())
