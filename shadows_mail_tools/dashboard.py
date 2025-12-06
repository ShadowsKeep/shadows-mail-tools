"""Terminal dashboard for email migration using Textual."""
import asyncio
import logging
import sys
import time
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional

from rich.console import Console
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, ScrollableContainer, Vertical
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    ListItem,
    ListView,
    Log,
    ProgressBar,
    Select,
    Static,
)
from textual.worker import Worker, get_current_worker

from shadows_mail_tools.config_schema import AccountConfig
from shadows_mail_tools.domain_batch_processor import (
    AccountResult,
    BatchStatus,
    DomainBatch,
    DomainBatchProcessor,
)
from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.maildir_operations import MaildirBackup, MaildirRestore
from shadows_mail_tools.migration import EmailMigration
from shadows_mail_tools.notification_service import NotificationService
from shadows_mail_tools.platform_utils import PlatformUtils
from shadows_mail_tools.state_manager import StateManager
from shadows_mail_tools.sync_operations import SyncOperation, SyncStrategy

logger = logging.getLogger(__name__)

# Configure console (rich Console handles encoding automatically)
console = Console()

# Ensure stdout/stderr use correct encoding
encoding = PlatformUtils.get_terminal_encoding()
if sys.stdout:
    try:
        sys.stdout.reconfigure(encoding=encoding)
    except (AttributeError, ValueError):
        # Python < 3.7 or encoding not changeable
        pass


class OperationMode(Enum):
    """Operation mode types."""

    MIGRATE = "migrate"
    BACKUP = "backup"
    RESTORE = "restore"
    SYNC = "sync"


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

    #mode_selector_container {
        height: auto;
        border: solid $primary;
        margin: 1;
        padding: 1;
        background: $primary 10%;
    }

    #config_container {
        height: auto;
        border: solid $accent;
        margin: 1;
        padding: 1;
    }

    #config_form {
        height: auto;
        border: solid $accent;
        margin: 1;
        padding: 1;
    }

    .operation-form {
        display: block;
        border: solid $accent;
        margin: 1;
        padding: 1;
    }

    .operation-form.hidden {
        display: none;
    }

    Input {
        width: 1fr;
        margin: 1;
    }

    #mode_selector {
        width: 1fr;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("p", "pause_resume", "Pause/Resume"),
        ("s", "stop", "Stop"),
        ("r", "retry_failed", "Retry Failed"),
        ("d", "toggle_view", "Toggle View"),
    ]

    def __init__(
        self,
        batch_processor: Optional[DomainBatchProcessor] = None,
        accounts: Optional[List[AccountConfig]] = None,
        notification_service: Optional[NotificationService] = None,
    ):
        """Initialize the dashboard.

        Args:
            batch_processor: Optional DomainBatchProcessor instance
            accounts: Optional list of account configurations
            notification_service: Optional notification service
        """
        super().__init__()
        self.batch_processor = batch_processor
        self.accounts = accounts or []
        self.notification_service = notification_service
        self.operation_mode = OperationMode.MIGRATE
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
        # Mode-specific configuration
        self.backup_path: Optional[Path] = None
        self.restore_path: Optional[Path] = None
        self.sync_strategy = SyncStrategy.INCREMENTAL

    def compose(self) -> ComposeResult:
        """Create child widgets for the app."""
        yield Header(show_clock=True)
        yield Container(
            Vertical(
                Container(
                    Label("Operation Mode", classes="status-label"),
                    Select(
                        [
                            ("Migrate", OperationMode.MIGRATE),
                            ("Backup", OperationMode.BACKUP),
                            ("Restore", OperationMode.RESTORE),
                            ("Sync", OperationMode.SYNC),
                        ],
                        value=OperationMode.MIGRATE,
                        id="mode_selector",
                        disabled=False,
                    ),
                    id="mode_selector_container",
                ),
                Container(
                    Label("Configuration", classes="status-label", id="config_label"),
                    Vertical(
                        Static("Select operation mode above to configure", id="config_placeholder"),
                        id="config_form",
                    ),
                    id="config_container",
                ),
                Container(
                    Label("Operation Statistics", id="stats_label", classes="status-label"),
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
                    Label("Operation Log", id="log_label", classes="status-label"),
                    Log(id="migration_log", max_lines=20),
                    id="log_container",
                ),
            ),
        )
        yield Footer()

    def on_mount(self) -> None:
        """Called when app starts."""
        self.log_message("Dashboard initialized. Select operation mode to begin.")
        self._setup_domain_table()
        self._setup_account_list()
        self._setup_mode_selector()
        self._update_config_form()  # Show initial form
        self.set_interval(0.25, self._update_display)  # 250ms refresh rate

    def _setup_mode_selector(self) -> None:
        """Setup mode selector event handler."""
        mode_selector = self.query_one("#mode_selector", Select)
        mode_selector.value = OperationMode.MIGRATE
        self.operation_mode = OperationMode.MIGRATE

    def on_select_changed(self, event: Select.Changed) -> None:
        """Handle mode selector change."""
        if event.select.id == "mode_selector":
            self.operation_mode = event.value
            self._update_config_form()
            mode_name = event.value.value.title()
            self.log_message(f"Operation mode changed to: {mode_name}")

    def _safe_mount(self, parent, widget) -> None:
        """Safely mount a widget, removing any existing widget with the same ID first."""
        from textual._node_list import DuplicateIds
        
        if widget.id:
            try:
                # Try to find and remove existing widget with this ID from parent
                try:
                    existing = parent.query_one(f"#{widget.id}")
                    existing.remove()
                except Exception:
                    # Widget not found, which is fine
                    pass
                # Also check app-level registry to catch any orphaned widgets
                app_widgets = list(self.query(f"#{widget.id}"))
                for app_widget in app_widgets:
                    if app_widget != widget and (app_widget in parent.walk_children() or app_widget.parent == parent):
                        app_widget.remove()
            except Exception:
                pass
        
        # Try to mount, and if we get a DuplicateIds error, force remove and retry
        try:
            parent.mount(widget)
        except DuplicateIds:
            # If we still get a duplicate ID error, force remove all widgets with this ID from parent
            if widget.id:
                # Get all children and remove any with matching ID
                for child in list(parent.children):
                    if hasattr(child, 'id') and child.id == widget.id:
                        try:
                            child.remove()
                        except Exception:
                            pass
                # Also try to clear from NodeList directly if possible
                # NOTE: Accessing private attributes - this may need updating if Textual's internals change
                try:
                    if hasattr(parent, '_nodes') and hasattr(parent._nodes, '_nodes_by_id'):
                        parent._nodes._nodes_by_id.pop(widget.id, None)
                except (AttributeError, TypeError):
                    pass
            # Retry mounting
            try:
                parent.mount(widget)
            except DuplicateIds:
                # If it still fails, log a warning but don't crash
                logger.warning(f"Failed to mount widget with ID '{widget.id}' due to duplicate ID issue")
                raise

    def _update_config_form(self) -> None:
        """Update configuration form based on selected mode."""
        config_form = self.query_one("#config_form", Vertical)
        config_label = self.query_one("#config_label", Label)

        # Clear existing form - manually remove all children to ensure proper cleanup
        # Remove widgets with known IDs first, then remove all remaining children
        widget_ids_to_remove = ["start_button", "backup_path_input", "restore_path_input", "sync_strategy_select"]
        for widget_id in widget_ids_to_remove:
            try:
                widget = config_form.query_one(f"#{widget_id}")
                widget.remove()
            except Exception:
                # Widget not found, which is fine
                pass
        
        # Remove all remaining children
        children_list = list(config_form.children)
        for child in children_list:
            try:
                child.remove()
            except Exception:
                pass
        
        # Force clear the NodeList's ID registry by accessing it directly if needed
        # This is a workaround for Textual's remove_children() not immediately updating _nodes_by_id
        # NOTE: Accessing private attributes - this may need updating if Textual's internals change
        try:
            if hasattr(config_form, '_nodes') and hasattr(config_form._nodes, '_nodes_by_id'):
                for widget_id in widget_ids_to_remove:
                    config_form._nodes._nodes_by_id.pop(widget_id, None)
        except (AttributeError, TypeError):
            # If internal structure changed, fall back to normal removal
            pass

        if self.operation_mode == OperationMode.MIGRATE:
            config_label.update("Migration Configuration")
            self._safe_mount(config_form, Static("Migration uses accounts from configuration file."))
            if self.batch_processor:
                self._safe_mount(config_form, Button("Start Migration", id="start_button", variant="success"))
            else:
                self._safe_mount(
                    config_form,
                    Static("No batch processor configured. Load config file with --config option.")
                )
        elif self.operation_mode == OperationMode.BACKUP:
            config_label.update("Backup Configuration")
            self._safe_mount(config_form, Static("Backup emails from configured accounts to Maildir format."))
            self._safe_mount(config_form, Label("Backup Directory Path:"))
            backup_input = Input(
                placeholder="/path/to/backup or C:\\backup", id="backup_path_input"
            )
            self._safe_mount(config_form, backup_input)
            if self.accounts:
                self._safe_mount(
                    config_form,
                    Static(f"Will backup {len(self.accounts)} account(s) from configuration.")
                )
            else:
                self._safe_mount(config_form, Static("No accounts configured. Load config file first."))
            self._safe_mount(config_form, Button("Start Backup", id="start_button", variant="success"))
        elif self.operation_mode == OperationMode.RESTORE:
            config_label.update("Restore Configuration")
            self._safe_mount(config_form, Static("Restore emails from Maildir format to configured accounts."))
            self._safe_mount(config_form, Label("Backup Directory Path:"))
            restore_input = Input(
                placeholder="/path/to/backup or C:\\backup", id="restore_path_input"
            )
            self._safe_mount(config_form, restore_input)
            if self.accounts:
                self._safe_mount(
                    config_form,
                    Static(f"Will restore to {len(self.accounts)} account(s) from configuration.")
                )
            else:
                self._safe_mount(config_form, Static("No accounts configured. Load config file first."))
            self._safe_mount(config_form, Button("Start Restore", id="start_button", variant="success"))
        elif self.operation_mode == OperationMode.SYNC:
            config_label.update("Sync Configuration")
            self._safe_mount(config_form, Static("Synchronize emails between source and destination accounts."))
            self._safe_mount(config_form, Label("Sync Strategy:"))
            strategy_select = Select(
                [("One-Way", SyncStrategy.ONE_WAY), ("Incremental", SyncStrategy.INCREMENTAL)],
                value=SyncStrategy.INCREMENTAL,
                id="sync_strategy_select",
            )
            self._safe_mount(config_form, strategy_select)
            if self.accounts:
                self._safe_mount(
                    config_form,
                    Static(f"Will sync {len(self.accounts)} account(s) from configuration.")
                )
            else:
                self._safe_mount(config_form, Static("No accounts configured. Load config file first."))
            self._safe_mount(config_form, Button("Start Sync", id="start_button", variant="success"))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle button press events."""
        if event.button.id == "start_button":
            if self.is_migrating:
                self.log_message("Operation already in progress", "warning")
                return
            self._start_operation()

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

        # Update labels based on operation mode
        stats_label = self.query_one("#stats_label", Label)
        if self.operation_mode == OperationMode.BACKUP:
            stats_label.update("Backup Statistics")
            self.query_one("#stat_throughput", Static).update(f"Throughput: {throughput:.1f} files/min")
        elif self.operation_mode == OperationMode.RESTORE:
            stats_label.update("Restore Statistics")
            self.query_one("#stat_throughput", Static).update(f"Throughput: {throughput:.1f} msg/min")
        elif self.operation_mode == OperationMode.SYNC:
            stats_label.update("Sync Statistics")
            self.query_one("#stat_throughput", Static).update(f"Throughput: {throughput:.1f} msg/min")
        else:
            stats_label.update("Migration Statistics")
            self.query_one("#stat_throughput", Static).update(f"Throughput: {throughput:.1f} msg/min")

        self.query_one("#stat_total", Static).update(f"Total: {total}")
        self.query_one("#stat_completed", Static).update(f"Completed: {completed}")
        self.query_one("#stat_failed", Static).update(f"Failed: {failed}")
        self.query_one("#stat_remaining", Static).update(f"Remaining: {remaining}")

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

    def _start_operation(self) -> None:
        """Start the selected operation."""
        if self.operation_mode == OperationMode.MIGRATE:
            self._start_migration()
        elif self.operation_mode == OperationMode.BACKUP:
            self._start_backup()
        elif self.operation_mode == OperationMode.RESTORE:
            self._start_restore()
        elif self.operation_mode == OperationMode.SYNC:
            self._start_sync()

    def _start_migration(self) -> None:
        """Start the email migration process."""
        if not self.batch_processor:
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
                start = message.find("[")
                end = message.find("]")
                if start >= 0 and end > start:
                    domain = message[start + 1 : end]
                    message = message[end + 1 :].strip()

            self.log_message(message, domain=domain)
            self.completed_messages = current
            self.total_messages = total

        if self.batch_processor.progress_callback is None:
            self.batch_processor.progress_callback = progress_callback

        self.migration_worker = self.run_worker(
            self._run_migration, name="migration", exclusive=False
        )

    def _start_backup(self) -> None:
        """Start backup operation."""
        try:
            backup_path_input = self.query_one("#backup_path_input", Input)
        except Exception:
            backup_path_input = None
        
        if not backup_path_input or not backup_path_input.value:
            self.log_message("Backup path is required", "error")
            return

        try:
            self.backup_path = Path(backup_path_input.value)
            self.backup_path.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            self.log_message(f"Invalid backup path: {e}", "error")
            return

        if not self.accounts:
            self.log_message("No accounts configured for backup", "error")
            return

        self.is_migrating = True
        self.start_time = datetime.now()
        self.log_message(f"Starting backup to {self.backup_path}...", "success")

        self.migration_worker = self.run_worker(
            self._run_backup, name="backup", exclusive=False
        )

    def _start_restore(self) -> None:
        """Start restore operation."""
        try:
            restore_path_input = self.query_one("#restore_path_input", Input)
        except Exception:
            restore_path_input = None
        
        if not restore_path_input or not restore_path_input.value:
            self.log_message("Restore path is required", "error")
            return

        try:
            self.restore_path = Path(restore_path_input.value)
            if not self.restore_path.exists():
                self.log_message("Restore path does not exist", "error")
                return
        except Exception as e:
            self.log_message(f"Invalid restore path: {e}", "error")
            return

        if not self.accounts:
            self.log_message("No accounts configured for restore", "error")
            return

        self.is_migrating = True
        self.start_time = datetime.now()
        self.log_message(f"Starting restore from {self.restore_path}...", "success")

        self.migration_worker = self.run_worker(
            self._run_restore, name="restore", exclusive=False
        )

    def _start_sync(self) -> None:
        """Start sync operation."""
        try:
            strategy_select = self.query_one("#sync_strategy_select", Select)
            self.sync_strategy = strategy_select.value
        except Exception:
            # Strategy select not found, use default
            pass

        if not self.accounts:
            self.log_message("No accounts configured for sync", "error")
            return

        self.is_migrating = True
        self.start_time = datetime.now()
        strategy_name = "incremental" if self.sync_strategy == SyncStrategy.INCREMENTAL else "one-way"
        self.log_message(f"Starting sync with {strategy_name} strategy...", "success")

        self.migration_worker = self.run_worker(
            self._run_sync, name="sync", exclusive=False
        )

    async def _run_migration(self) -> None:
        """Run migration in background worker."""
        worker = get_current_worker()
        migration_id = f"migration_{int(time.time())}"

        try:
            completed_batches = await asyncio.to_thread(
                self.batch_processor.process_batches, migration_id
            )

            self.batches = completed_batches

            if hasattr(self.batch_processor, "domain_batches"):
                self.batches = self.batch_processor.domain_batches.copy()

            if not worker.is_cancelled:
                self.log_message("Migration complete!", "success")
                if self.notification_service:
                    total = self.completed_messages + self.failed_messages
                    self.notification_service.send_account_complete(
                        account_name="All accounts",
                        migrated=self.completed_messages,
                        failed=self.failed_messages,
                        total=total if total > 0 else self.total_messages,
                    )
                self.is_migrating = False

        except Exception as e:
            if not worker.is_cancelled:
                self.log_message(f"Migration error: {str(e)}", "error")
                if self.notification_service:
                    self.notification_service.send_error(
                        error_type="Migration Error",
                        message=str(e),
                        account_name="Migration",
                    )
                self.is_migrating = False

    async def _run_backup(self) -> None:
        """Run backup in background worker."""
        worker = get_current_worker()

        try:
            total_exported = 0
            for account in self.accounts:
                if worker.is_cancelled:
                    break

                self.log_message(f"Backing up account: {account.name}...")
                account_backup_path = self.backup_path / account.name

                source_client = EmailClient(
                    account.source_host, account.source_port, account.source_use_ssl
                )
                if not source_client.connect(account.source_username, account.source_password):
                    self.log_message(f"Failed to connect to source for {account.name}", "error")
                    continue

                try:
                    backup_op = MaildirBackup(account_backup_path)

                    def progress_callback(folder: str, current: int, total: int):
                        """Progress callback for backup."""
                        if current > 0:
                            self.log_message(f"[{account.name}] {folder}: {current}/{total} messages")
                        self.completed_messages = total_exported + current
                        self.total_messages = max(self.total_messages, total_exported + total)

                    results = await asyncio.to_thread(
                        backup_op.export_all_folders, source_client, progress_callback
                    )

                    account_exported = sum(
                        folder_stats.get("exported", 0) for folder_stats in results.values()
                    )
                    total_exported += account_exported
                    self.log_message(
                        f"Backed up {account_exported} messages from {account.name}", "success"
                    )
                finally:
                    source_client.disconnect()

            if not worker.is_cancelled:
                self.log_message(f"Backup complete! Total: {total_exported} messages", "success")
                if self.notification_service:
                    self.notification_service.send_account_complete(
                        account_name="Backup",
                        migrated=total_exported,
                        failed=0,
                        total=total_exported,
                    )
                self.is_migrating = False

        except Exception as e:
            if not worker.is_cancelled:
                self.log_message(f"Backup error: {str(e)}", "error")
                if self.notification_service:
                    self.notification_service.send_error(
                        error_type="Backup Error", message=str(e), account_name="Backup"
                    )
                self.is_migrating = False

    async def _run_restore(self) -> None:
        """Run restore in background worker."""
        worker = get_current_worker()

        try:
            total_imported = 0
            for account in self.accounts:
                if worker.is_cancelled:
                    break

                account_backup_path = self.restore_path / account.name
                if not account_backup_path.exists():
                    self.log_message(f"Backup not found for {account.name}, skipping...", "warning")
                    continue

                self.log_message(f"Restoring account: {account.name}...")

                dest_client = EmailClient(account.dest_host, account.dest_port, account.dest_use_ssl)
                if not dest_client.connect(account.dest_username, account.dest_password):
                    self.log_message(f"Failed to connect to destination for {account.name}", "error")
                    continue

                try:
                    restore_op = MaildirRestore(account_backup_path)

                    def progress_callback(folder: str, current: int, total: int):
                        """Progress callback for restore."""
                        if current > 0:
                            self.log_message(f"[{account.name}] {folder}: {current}/{total} messages")
                        self.completed_messages = total_imported + current
                        self.total_messages = max(self.total_messages, total_imported + total)

                    results = await asyncio.to_thread(
                        restore_op.import_all_folders, dest_client, progress_callback
                    )

                    account_imported = sum(
                        folder_stats.get("imported", 0) for folder_stats in results.values()
                    )
                    total_imported += account_imported
                    self.log_message(
                        f"Restored {account_imported} messages to {account.name}", "success"
                    )
                finally:
                    dest_client.disconnect()

            if not worker.is_cancelled:
                self.log_message(f"Restore complete! Total: {total_imported} messages", "success")
                if self.notification_service:
                    self.notification_service.send_account_complete(
                        account_name="Restore",
                        migrated=total_imported,
                        failed=0,
                        total=total_imported,
                    )
                self.is_migrating = False

        except Exception as e:
            if not worker.is_cancelled:
                self.log_message(f"Restore error: {str(e)}", "error")
                if self.notification_service:
                    self.notification_service.send_error(
                        error_type="Restore Error", message=str(e), account_name="Restore"
                    )
                self.is_migrating = False

    async def _run_sync(self) -> None:
        """Run sync in background worker."""
        worker = get_current_worker()
        state_manager = StateManager(checkpoint_interval=30)

        try:
            total_synced = 0
            for account in self.accounts:
                if worker.is_cancelled:
                    break

                self.log_message(f"Syncing account: {account.name}...")

                source_client = EmailClient(
                    account.source_host, account.source_port, account.source_use_ssl
                )
                dest_client = EmailClient(account.dest_host, account.dest_port, account.dest_use_ssl)

                if not source_client.connect(account.source_username, account.source_password):
                    self.log_message(f"Failed to connect to source for {account.name}", "error")
                    continue

                if not dest_client.connect(account.dest_username, account.dest_password):
                    self.log_message(f"Failed to connect to destination for {account.name}", "error")
                    source_client.disconnect()
                    continue

                try:
                    sync_op = SyncOperation(
                        source_client=source_client,
                        dest_client=dest_client,
                        strategy=self.sync_strategy,
                        state_manager=state_manager,
                    )

                    def progress_callback(current: int, total: int, message: str):
                        """Progress callback for sync."""
                        self.log_message(f"[{account.name}] {message}")
                        self.completed_messages = total_synced + current
                        self.total_messages = max(self.total_messages, total_synced + total)

                    sync_op.progress_callback = progress_callback

                    results = await asyncio.to_thread(sync_op.sync_all_folders)

                    account_synced = sum(
                        folder_stats.get("synced", 0) for folder_stats in results.values()
                    )
                    total_synced += account_synced
                    self.log_message(
                        f"Synced {account_synced} messages for {account.name}", "success"
                    )
                finally:
                    source_client.disconnect()
                    dest_client.disconnect()

            if not worker.is_cancelled:
                self.log_message(f"Sync complete! Total: {total_synced} messages", "success")
                if self.notification_service:
                    self.notification_service.send_account_complete(
                        account_name="Sync",
                        migrated=total_synced,
                        failed=0,
                        total=total_synced,
                    )
                self.is_migrating = False

        except Exception as e:
            if not worker.is_cancelled:
                self.log_message(f"Sync error: {str(e)}", "error")
                if self.notification_service:
                    self.notification_service.send_error(
                        error_type="Sync Error", message=str(e), account_name="Sync"
                    )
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
            mode_name = self.operation_mode.value.title()
            self.log_message(f"{mode_name} in progress. Use 's' to stop first.", "warning")
            return

        self.exit()


def run_dashboard(
    batch_processor: Optional[DomainBatchProcessor] = None,
    accounts: Optional[List[AccountConfig]] = None,
    notification_service: Optional[NotificationService] = None,
):
    """Run the migration dashboard.

    Args:
        batch_processor: Optional DomainBatchProcessor instance
        accounts: Optional list of account configurations
        notification_service: Optional notification service
    """
    app = MigrationDashboard(
        batch_processor=batch_processor,
        accounts=accounts,
        notification_service=notification_service,
    )
    app.run()


if __name__ == "__main__":
    run_dashboard()
