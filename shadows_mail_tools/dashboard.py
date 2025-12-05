"""Terminal dashboard for email migration using Textual."""
import asyncio
import logging
from typing import Optional

from rich.console import Console
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, ScrollableContainer, Vertical
from textual.widgets import Button, Footer, Header, Input, Label, Log, ProgressBar, Static

from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.migration import EmailMigration

logger = logging.getLogger(__name__)
console = Console()


class MigrationDashboard(App):
    """Textual application for email migration dashboard."""

    CSS = """
    Screen {
        background: $surface;
    }

    #header {
        height: 3;
        border: solid $primary;
        background: $primary 20%;
    }

    #source_config, #dest_config {
        width: 1fr;
        min-height: 20;
        border: solid $accent;
        margin: 1;
        padding: 1;
    }

    #progress_container {
        min-height: 8;
        border: solid $success;
        margin: 1;
        padding: 1;
    }

    #log_container {
        height: 1fr;
        min-height: 10;
        border: solid $warning;
        margin: 1;
        padding: 1;
    }

    Button {
        width: 20;
        margin: 1;
    }

    .status-label {
        text-style: bold;
        color: $text;
    }

    .error-label {
        text-style: bold;
        color: $error;
    }

    .success-label {
        text-style: bold;
        color: $success;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("r", "reset", "Reset"),
        ("s", "start_migration", "Start Migration"),
    ]

    def __init__(self):
        """Initialize the dashboard."""
        super().__init__()
        self.source_client: Optional[EmailClient] = None
        self.dest_client: Optional[EmailClient] = None
        self.migration: Optional[EmailMigration] = None
        self.is_migrating = False

    def compose(self) -> ComposeResult:
        """Create child widgets for the app."""
        yield Header(show_clock=True)
        yield Container(
            Vertical(
                Horizontal(
                    ScrollableContainer(
                        Label("Source Server Configuration", classes="status-label"),
                        Label("Host:"),
                        Input(placeholder="imap.example.com", id="source_host"),
                        Label("Port:"),
                        Input(placeholder="993", id="source_port", value="993"),
                        Label("Username:"),
                        Input(placeholder="user@example.com", id="source_username"),
                        Label("Password:"),
                        Input(placeholder="password", id="source_password", password=True),
                        Button("Connect Source", id="connect_source"),
                        id="source_config",
                    ),
                    ScrollableContainer(
                        Label("Destination Server Configuration", classes="status-label"),
                        Label("Host:"),
                        Input(placeholder="imap.example.com", id="dest_host"),
                        Label("Port:"),
                        Input(placeholder="993", id="dest_port", value="993"),
                        Label("Username:"),
                        Input(placeholder="user@example.com", id="dest_username"),
                        Label("Password:"),
                        Input(placeholder="password", id="dest_password", password=True),
                        Button("Connect Destination", id="connect_dest"),
                        id="dest_config",
                    ),
                ),
                Container(
                    Label("Migration Progress", classes="status-label"),
                    Static("Status: Not Started", id="status_text"),
                    ProgressBar(total=100, show_eta=True, id="progress_bar"),
                    Static("", id="progress_details"),
                    id="progress_container",
                ),
                Container(
                    Label("Migration Log", classes="status-label"),
                    Log(id="migration_log", max_lines=50),
                    id="log_container",
                ),
                Horizontal(
                    Button("Start Migration", id="start_button", variant="success"),
                    Button("Reset", id="reset_button", variant="warning"),
                    Button("Quit", id="quit_button", variant="error"),
                ),
            ),
        )
        yield Footer()

    def on_mount(self) -> None:
        """Called when app starts."""
        self.log_message("Dashboard initialized. Configure source and destination servers.")

    def log_message(self, message: str, level: str = "info"):
        """Log a message to the log widget."""
        log_widget = self.query_one("#migration_log", Log)
        if level == "error":
            log_widget.write(f"[red]ERROR: {message}[/red]")
        elif level == "warning":
            log_widget.write(f"[yellow]WARNING: {message}[/yellow]")
        elif level == "success":
            log_widget.write(f"[green]SUCCESS: {message}[/green]")
        else:
            log_widget.write(message)

    def update_status(self, message: str, progress: Optional[float] = None):
        """Update status text and progress bar."""
        status_widget = self.query_one("#status_text", Static)
        status_widget.update(f"Status: {message}")

        if progress is not None:
            progress_widget = self.query_one("#progress_bar", ProgressBar)
            progress_widget.progress = progress

    def update_progress_details(self, details: str):
        """Update progress details."""
        details_widget = self.query_one("#progress_details", Static)
        details_widget.update(details)

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle button press events."""
        button_id = event.button.id

        if button_id == "connect_source":
            await self.connect_source()
        elif button_id == "connect_dest":
            await self.connect_dest()
        elif button_id == "start_button":
            await self.start_migration()
        elif button_id == "reset_button":
            self.action_reset()
        elif button_id == "quit_button":
            self.exit()

    async def connect_source(self):
        """Connect to source email server."""
        if self.is_migrating:
            self.log_message("Cannot connect during migration", "error")
            return

        host = self.query_one("#source_host", Input).value
        port_str = self.query_one("#source_port", Input).value
        username = self.query_one("#source_username", Input).value
        password = self.query_one("#source_password", Input).value

        if not all([host, port_str, username, password]):
            self.log_message("Please fill in all source server fields", "error")
            return

        try:
            port = int(port_str)
        except ValueError:
            self.log_message("Invalid port number", "error")
            return

        self.log_message(f"Connecting to source server: {host}:{port}")
        self.update_status("Connecting to source server...")

        self.source_client = EmailClient(host, port, use_ssl=True)
        success = await asyncio.to_thread(self.source_client.connect, username, password)

        if success:
            self.log_message(f"Successfully connected to source server: {host}", "success")
            self.update_status("Source server connected")
        else:
            self.log_message("Failed to connect to source server", "error")
            self.update_status("Source connection failed")

    async def connect_dest(self):
        """Connect to destination email server."""
        if self.is_migrating:
            self.log_message("Cannot connect during migration", "error")
            return

        host = self.query_one("#dest_host", Input).value
        port_str = self.query_one("#dest_port", Input).value
        username = self.query_one("#dest_username", Input).value
        password = self.query_one("#dest_password", Input).value

        if not all([host, port_str, username, password]):
            self.log_message("Please fill in all destination server fields", "error")
            return

        try:
            port = int(port_str)
        except ValueError:
            self.log_message("Invalid port number", "error")
            return

        self.log_message(f"Connecting to destination server: {host}:{port}")
        self.update_status("Connecting to destination server...")

        self.dest_client = EmailClient(host, port, use_ssl=True)
        success = await asyncio.to_thread(self.dest_client.connect, username, password)

        if success:
            self.log_message(f"Successfully connected to destination server: {host}", "success")
            self.update_status("Destination server connected")
        else:
            self.log_message("Failed to connect to destination server", "error")
            self.update_status("Destination connection failed")

    async def start_migration(self):
        """Start the email migration process."""
        if self.is_migrating:
            self.log_message("Migration already in progress", "warning")
            return

        if not self.source_client or not self.source_client.authenticated:
            self.log_message("Please connect to source server first", "error")
            return

        if not self.dest_client or not self.dest_client.authenticated:
            self.log_message("Please connect to destination server first", "error")
            return

        self.is_migrating = True
        self.log_message("Starting email migration...", "success")
        self.update_status("Migration in progress...")

        def progress_callback(current: int, total: int, message: str):
            """Progress callback for migration."""
            if total > 0:
                progress = (current / total) * 100
            else:
                progress = 0
            self.update_status(message, progress)
            self.update_progress_details(f"{current}/{total} messages")
            self.log_message(message)

        self.migration = EmailMigration(
            self.source_client, self.dest_client, progress_callback=progress_callback
        )

        try:
            result = await asyncio.to_thread(self.migration.migrate_folder, "INBOX", "INBOX")

            self.log_message(
                f"Migration complete! Migrated: {result['migrated']}, Failed: {result['failed']}",
                "success",
            )
            self.update_status(
                f"Complete: {result['migrated']} migrated, {result['failed']} failed", 100.0
            )
            self.update_progress_details(
                f"Total: {result['total']}, Migrated: {result['migrated']}, Failed: {result['failed']}"
            )

            if result["errors"]:
                for error in result["errors"][:10]:  # Show first 10 errors
                    self.log_message(error, "error")

        except Exception as e:
            self.log_message(f"Migration error: {str(e)}", "error")
            self.update_status("Migration failed")
        finally:
            self.is_migrating = False

    def action_reset(self):
        """Reset the dashboard."""
        if self.is_migrating:
            self.log_message("Cannot reset during migration", "error")
            return

        if self.source_client:
            self.source_client.disconnect()
        if self.dest_client:
            self.dest_client.disconnect()

        self.source_client = None
        self.dest_client = None
        self.migration = None

        self.query_one("#source_host", Input).value = ""
        self.query_one("#source_port", Input).value = "993"
        self.query_one("#source_username", Input).value = ""
        self.query_one("#source_password", Input).value = ""
        self.query_one("#dest_host", Input).value = ""
        self.query_one("#dest_port", Input).value = "993"
        self.query_one("#dest_username", Input).value = ""
        self.query_one("#dest_password", Input).value = ""

        self.update_status("Reset - Ready for new configuration")
        self.query_one("#progress_bar", ProgressBar).progress = 0
        self.update_progress_details("")
        self.log_message("Dashboard reset", "success")

    def action_quit(self):
        """Quit the application."""
        if self.source_client:
            self.source_client.disconnect()
        if self.dest_client:
            self.dest_client.disconnect()
        self.exit()


def run_dashboard():
    """Run the migration dashboard."""
    app = MigrationDashboard()
    app.run()


if __name__ == "__main__":
    run_dashboard()
