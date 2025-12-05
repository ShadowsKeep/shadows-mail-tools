"""Terminal dashboard for email migration using Textual."""
import asyncio
import logging
import sys
import time
from datetime import datetime
from typing import Dict, List, Optional

from rich.console import Console
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, ScrollableContainer, Vertical
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Label,
    ListItem,
    ListView,
    Log,
    ProgressBar,
    Static,
)
from textual.worker import Worker, get_current_worker

from shadows_mail_tools.domain_batch_processor import (
    AccountResult,
    BatchStatus,
    DomainBatch,
    DomainBatchProcessor,
)
from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.migration import EmailMigration
from shadows_mail_tools.platform_utils import PlatformUtils

logger = logging.getLogger(__name__)

# Configure console with platform-appropriate encoding
encoding = PlatformUtils.get_terminal_encoding()
console = Console(encoding=encoding)

# Ensure stdout/stderr use correct encoding
if sys.stdout:
    try:
        sys.stdout.reconfigure(encoding=encoding)
    except (AttributeError, ValueError):
        # Python < 3.7 or encoding not changeable
        pass


class MigrationDashboard(App):
    """Textual application for email migration dashboard with domain batch view."""

    CSS = """
    Screen {
        background: $surface;
    }

    #header {
        height: 3;
        border: solid $primary;
        background: $primary 20%;
    }

    #stats_container {
        height: 6;
        border: solid $accent;
        margin: 1;
        padding: 1;
    }

    #main_view {
        height: 1fr;
        border: solid $success;
        margin: 1;
        padding: 1;
    }

    #log_container {
        height: 10;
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

    #domain_table {
        height: 1fr;
    }

    #account_list {
        height: 1fr;
    }

    .hidden {
        display: none;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("p", "pause_resume", "Pause/Resume"),
        ("s", "stop", "Stop"),
        ("r", "retry_failed", "Retry Failed"),
        ("d", "toggle_view", "Toggle View"),
    ]

    def __init__(self, batch_processor: Optional[DomainBatchProcessor] = None):
        """Initialize the dashboard.

        Args:
            batch_processor: Optional DomainBatchProcessor instance
        """
        super().__init__()
        self.batch_processor = batch_processor
        self.batches: Dict[str, DomainBatch] = {}
        self.account_results: Dict[str, AccountResult] = {}
        self.is_migrating = False
        self.is_paused = False
        self.should_stop = False
        self.view_mode = "domain"  # "domain" or "account"
        self.start_time: Optional[datetime] = None
        self.total_messages = 0
        self.completed_messages = 0
        self.failed_messages = 0
        self.migration_worker: Optional[Worker] = None

    def compose(self) -> ComposeResult:
        """Create child widgets for the app."""
        yield Header(show_clock=True)
        yield Container(
            Vertical(
                Container(
                    Label("Migration Statistics", classes="status-label"),
                    Horizontal(
                        Static("Total: 0", id="stat_total"),
                        Static("Completed: 0", id="stat_completed"),
                        Static("Failed: 0", id="stat_failed"),
                        Static("Remaining: 0", id="stat_remaining"),
                        Static("Throughput: 0 msg/min", id="stat_throughput"),
                    ),
                    id="stats_container",
                ),
                Container(
                    Label("Domain Batch View", id="view_label", classes="status-label"),
                    DataTable(id="domain_table"),
                    ListView(id="account_list", classes="hidden"),
                    id="main_view",
                ),
                Container(
                    Label("Migration Log", classes="status-label"),
                    Log(id="migration_log", max_lines=20),
                    id="log_container",
                ),
            ),
        )
        yield Footer()

    def on_mount(self) -> None:
        """Called when app starts."""
        self.log_message("Dashboard initialized. Ready for migration.")
        self._setup_domain_table()
        self._setup_account_list()
        self.set_interval(0.25, self._update_display)  # 250ms refresh rate

    def _setup_domain_table(self) -> None:
        """Setup domain batch table."""
        table = self.query_one("#domain_table", DataTable)
        table.add_columns("Domain", "Status", "Progress", "Accounts", "Completed", "Failed")
        table.cursor_type = "row"

    def _setup_account_list(self) -> None:
        """Setup account list view."""
        # Account list is populated dynamically
        pass

    def _update_display(self) -> None:
        """Update dashboard display at 250ms intervals."""
        if not self.is_migrating:
            return

        # Update statistics
        self._update_statistics()

        # Update view based on current mode
        if self.view_mode == "domain":
            self._update_domain_table()
        else:
            self._update_account_list()

    def _update_statistics(self) -> None:
        """Update statistics panel."""
        total = self.total_messages
        completed = self.completed_messages
        failed = self.failed_messages
        remaining = total - completed - failed

        # Calculate throughput
        throughput = 0.0
        if self.start_time:
            elapsed = (datetime.now() - self.start_time).total_seconds()
            if elapsed > 0:
                throughput = (completed / elapsed) * 60  # messages per minute

        self.query_one("#stat_total", Static).update(f"Total: {total}")
        self.query_one("#stat_completed", Static).update(f"Completed: {completed}")
        self.query_one("#stat_failed", Static).update(f"Failed: {failed}")
        self.query_one("#stat_remaining", Static).update(f"Remaining: {remaining}")
        self.query_one("#stat_throughput", Static).update(f"Throughput: {throughput:.1f} msg/min")

    def _update_domain_table(self) -> None:
        """Update domain batch table."""
        table = self.query_one("#domain_table", DataTable)
        table.clear()

        for domain, batch in self.batches.items():
            status_icon = self._get_status_icon(batch.status)
            progress = self._calculate_batch_progress(batch)
            progress_str = f"{progress:.1f}%"

            table.add_row(
                domain,
                f"{status_icon} {batch.status.value}",
                progress_str,
                str(batch.total_accounts),
                str(batch.accounts_completed),
                str(batch.accounts_failed),
            )

    def _update_account_list(self) -> None:
        """Update account list view."""
        list_view = self.query_one("#account_list", ListView)
        list_view.clear()

        # Collect all accounts from batches
        all_accounts = []
        for batch in self.batches.values():
            for account in batch.accounts:
                result = self.account_results.get(account.name)
                status = "pending"
                if result:
                    status = "completed" if result.success else "failed"
                elif batch.status == BatchStatus.IN_PROGRESS:
                    status = "in_progress"

                status_icon = self._get_account_status_icon(status)
                progress_info = ""
                if result:
                    progress_info = f" ({result.migrated_count} migrated, {result.failed_count} failed)"

                list_view.append(
                    ListItem(
                        Label(f"{status_icon} {account.name} - {status}{progress_info}")
                    )
                )

    def _get_status_icon(self, status: BatchStatus) -> str:
        """Get icon for batch status."""
        icons = {
            BatchStatus.PENDING: "⏳",
            BatchStatus.IN_PROGRESS: "🔄",
            BatchStatus.COMPLETED: "✅",
            BatchStatus.FAILED: "❌",
        }
        return icons.get(status, "❓")

    def _get_account_status_icon(self, status: str) -> str:
        """Get icon for account status."""
        icons = {
            "pending": "⏳",
            "in_progress": "🔄",
            "completed": "✅",
            "failed": "❌",
        }
        return icons.get(status, "❓")

    def _calculate_batch_progress(self, batch: DomainBatch) -> float:
        """Calculate progress percentage for a batch."""
        if batch.total_accounts == 0:
            return 0.0
        return (batch.accounts_completed / batch.total_accounts) * 100.0

    def log_message(self, message: str, level: str = "info", domain: Optional[str] = None):
        """Log a message to the log widget with optional domain context."""
        log_widget = self.query_one("#migration_log", Log)
        timestamp = datetime.now().strftime("%H:%M:%S")
        domain_prefix = f"[{domain}] " if domain else ""

        if level == "error":
            log_widget.write(f"[{timestamp}] [red]ERROR: {domain_prefix}{message}[/red]")
        elif level == "warning":
            log_widget.write(f"[{timestamp}] [yellow]WARNING: {domain_prefix}{message}[/yellow]")
        elif level == "success":
            log_widget.write(f"[{timestamp}] [green]SUCCESS: {domain_prefix}{message}[/green]")
        else:
            log_widget.write(f"[{timestamp}] {domain_prefix}{message}")

    async def start_migration(self, batch_processor: Optional[DomainBatchProcessor] = None):
        """Start the email migration process.

        Args:
            batch_processor: Optional DomainBatchProcessor instance
        """
        if self.is_migrating:
            self.log_message("Migration already in progress", "warning")
            return

        if batch_processor:
            self.batch_processor = batch_processor
        elif not self.batch_processor:
            self.log_message("No batch processor configured", "error")
            return

        self.is_migrating = True
        self.is_paused = False
        self.should_stop = False
        self.start_time = datetime.now()
        self.log_message("Starting email migration...", "success")

        # Initialize batches from processor
        if hasattr(self.batch_processor, "domain_batches"):
            self.batches = self.batch_processor.domain_batches.copy()
        else:
            self.log_message("Batch processor has no domain batches", "error")
            self.is_migrating = False
            return

        # Setup progress callback
        def progress_callback(current: int, total: int, message: str):
            """Progress callback for migration."""
            domain = None
            if "[" in message and "]" in message:
                # Extract domain from message like "[domain] message"
                start = message.find("[")
                end = message.find("]")
                if start >= 0 and end > start:
                    domain = message[start + 1 : end]
                    message = message[end + 1 :].strip()

            self.log_message(message, domain=domain)
            self.completed_messages = current
            self.total_messages = total

        # Set processor's progress callback if not already set
        if self.batch_processor.progress_callback is None:
            self.batch_processor.progress_callback = progress_callback

        # Start migration in background
        self.migration_worker = self.run_worker(
            self._run_migration, name="migration", exclusive=False
        )

    async def _run_migration(self) -> None:
        """Run migration in background worker."""
        worker = get_current_worker()
        migration_id = f"migration_{int(time.time())}"

        try:
            # Process batches
            completed_batches = await asyncio.to_thread(
                self.batch_processor.process_batches, migration_id
            )

            # Update batches with results
            self.batches = completed_batches

            # Also sync with processor's domain_batches
            if hasattr(self.batch_processor, "domain_batches"):
                self.batches = self.batch_processor.domain_batches.copy()

            if not worker.is_cancelled:
                self.log_message("Migration complete!", "success")
                self.is_migrating = False

        except Exception as e:
            if not worker.is_cancelled:
                self.log_message(f"Migration error: {str(e)}", "error")
                self.is_migrating = False

    def action_pause_resume(self) -> None:
        """Toggle pause/resume migration."""
        if not self.is_migrating:
            self.log_message("No migration in progress", "warning")
            return

        self.is_paused = not self.is_paused
        if self.is_paused:
            self.log_message("Migration paused", "warning")
        else:
            self.log_message("Migration resumed", "success")

    def action_stop(self) -> None:
        """Gracefully stop migration."""
        if not self.is_migrating:
            self.log_message("No migration in progress", "warning")
            return

        self.should_stop = True
        self.log_message("Stopping migration after current operations...", "warning")

        # Cancel worker if running
        if self.migration_worker:
            self.migration_worker.cancel()

        self.is_migrating = False
        self.log_message("Migration stopped", "warning")

    def action_retry_failed(self) -> None:
        """Retry failed accounts."""
        if self.is_migrating:
            self.log_message("Cannot retry during active migration", "warning")
            return

        failed_accounts = []
        for batch in self.batches.values():
            for account in batch.accounts:
                result = self.account_results.get(account.name)
                if result and not result.success:
                    failed_accounts.append(account)

        if not failed_accounts:
            self.log_message("No failed accounts to retry", "warning")
            return

        self.log_message(f"Retrying {len(failed_accounts)} failed accounts...", "success")
        # Retry logic would be implemented here
        # For now, just log the action

    def action_toggle_view(self) -> None:
        """Toggle between domain batch view and account view."""
        domain_table = self.query_one("#domain_table", DataTable)
        account_list = self.query_one("#account_list", ListView)
        view_label = self.query_one("#view_label", Label)

        if self.view_mode == "domain":
            self.view_mode = "account"
            domain_table.add_class("hidden")
            account_list.remove_class("hidden")
            view_label.update("Account View")
            self._update_account_list()
        else:
            self.view_mode = "domain"
            domain_table.remove_class("hidden")
            account_list.add_class("hidden")
            view_label.update("Domain Batch View")
            self._update_domain_table()

    def action_quit(self) -> None:
        """Quit the application with confirmation."""
        if self.is_migrating:
            self.log_message("Migration in progress. Use 's' to stop first.", "warning")
            return

        self.exit()


def run_dashboard(batch_processor: Optional[DomainBatchProcessor] = None):
    """Run the migration dashboard.

    Args:
        batch_processor: Optional DomainBatchProcessor instance
    """
    app = MigrationDashboard(batch_processor=batch_processor)
    app.run()


if __name__ == "__main__":
    run_dashboard()
