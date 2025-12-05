"""Command-line interface for shadows-mail-tools."""
import logging
import sys

import click

from shadows_mail_tools.dashboard import run_dashboard

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)


@click.group()
@click.version_option(version="0.1.0")
def cli():
    """Shadows Mail Tools - Terminal dashboard for email migration."""
    pass


@cli.command()
def dashboard():
    """Launch the interactive terminal dashboard."""
    try:
        run_dashboard()
    except KeyboardInterrupt:
        click.echo("\nDashboard closed by user.")
        sys.exit(0)
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


def main():
    """Main entry point."""
    cli()


if __name__ == "__main__":
    main()
