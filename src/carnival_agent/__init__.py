"""Dark Carnival relic advisor for Dota 2."""

__all__ = ["main"]


def main() -> int:
    from .app import run

    return run()
