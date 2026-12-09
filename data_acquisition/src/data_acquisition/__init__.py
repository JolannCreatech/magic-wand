"""Acquisition de données MPU6050."""

__all__ = ["main"]


def main() -> None:
    """Lance l'interface d'acquisition."""
    from .app import main as run_app

    run_app()
