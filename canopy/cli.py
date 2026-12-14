"""Flask CLI commands: `flask --app wsgi <command>`."""

from __future__ import annotations

import json

import click
from flask import Flask

from .extensions import db


def register(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db() -> None:
        """Create database tables (no-op if they already exist)."""
        db.create_all()
        click.echo("Database ready.")

    @app.cli.command("seed-demo")
    def seed_demo_cmd() -> None:
        """Load the demo season (skips if the database already has strains)."""
        from .services.seed import seed_demo

        seed_demo()
        click.echo("Demo data loaded.")

    @app.cli.command("reset-db")
    @click.confirmation_option(prompt="Drop and recreate all tables?")
    def reset_db() -> None:
        """Drop all tables and recreate them. Destroys data."""
        db.drop_all()
        db.create_all()
        click.echo("Database reset.")

    @app.cli.command("backfill-changes")
    def backfill_changes() -> None:
        """Fill an empty change log from the plant events and harvests on file."""
        from .services.activity import backfill

        click.echo(f"Added {backfill()} lines to the change log.")

    @app.cli.command("export-markdown")
    def export_markdown() -> None:
        """Print the schedule as Markdown (groups, event table, ASCII timeline)."""
        from .models import Group
        from .services.scheduling import markdown_export

        click.echo(markdown_export(db.session.query(Group).all()))

    @app.cli.command("import-grow-profiles")
    @click.argument("path", type=click.Path(exists=True, dir_okay=False))
    @click.option(
        "--estimated-days",
        is_flag=True,
        help="Also set flower days on strains whose row says they were estimated.",
    )
    def import_grow_profiles(path: str, estimated_days: bool) -> None:
        """Load each strain's grow profile from the grow-profile sheet (CSV)."""
        from .services.grow import import_profiles, read_sheet

        result = import_profiles(read_sheet(path), estimated_days=estimated_days)
        db.session.commit()
        click.echo(f"Updated {result.updated} strains.")
        for s, old, new in result.flower_days_changed:
            click.echo(f"  {s.display_name}: {old} -> {new} flower days")
        if result.unmatched:
            click.echo(
                f"No strain matched {len(result.unmatched)} rows: " + ", ".join(result.unmatched)
            )

    @app.cli.command("export-json")
    def export_json() -> None:
        """Print a full JSON backup of the database."""
        from .services.transfer import dump

        click.echo(json.dumps(dump(), indent=2))
