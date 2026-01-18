"""Terminal dashboard for email migration using Textual."""
import asyncio
import json
import logging
import sys
import time
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional

from rich.console import Console
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    ListItem,
    ListView,
    ProgressBar,
    RichLog,
    Select,
    Static,
)
from textual.worker import Worker, get_current_worker

from imap_tools import MailBox, MailBoxUnencrypted

from shadows_mail_tools.config_schema import AccountConfig
from shadows_mail_tools.domain_batch_processor import (
    AccountResult,
    BatchStatus,
    DomainBatch,
    DomainBatchProcessor,
    extract_domain_from_username,
)
from shadows_mail_tools.maildir_operations import MaildirBackup, MaildirRestore
from shadows_mail_tools.migration import EmailMigration
from shadows_mail_tools.notification_service import NotificationService
from shadows_mail_tools.platform_utils import PlatformUtils
from shadows_mail_tools.state_manager import StateManager
from shadows_mail_tools.sync_operations import SyncOperation, SyncStrategy

logger = logging.getLogger(__name__)

# Configure console (rich Console handles encoding automatically)
# Use force_terminal=False to allow graceful degradation in non-terminal environments
# Use legacy_windows=False for better Windows terminal support
console = Console(
    force_terminal=False,
    legacy_windows=False,
    width=None,  # Auto-detect width
    height=None,  # Auto-detect height
)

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
        min-width: 40;
        min-height: 20;
    }

    #header {
        height: 3;
        border: solid $primary;
        background: $primary 20%;
    }

    #main_container {
        height: 1fr;
        width: 1fr;
        overflow-y: auto;
        overflow-x: auto;
    }

    #stats_container {
        height: auto;
        max-height: 7;
        min-height: 4;
        border: solid $accent;
        padding: 0 1;
    }
    
    #stats_container > Label {
        height: 1;
    }
    
    #stats_container > Vertical {
        height: auto;
        max-height: 6;
    }
    
    #stats_container > Vertical > Horizontal {
        height: auto;
        min-height: 1;
        max-height: 3;
    }

    #main_view {
        height: 1fr;
        min-height: 6;
        border: solid $success;
        padding: 1;
    }

    #log_container {
        height: 1fr;
        min-height: 6;
        max-height: 40%;
        border: solid $warning;
        padding: 1;
    }

    #migration_log {
        height: 1fr;
        overflow-y: auto;
        overflow-x: auto;
    }

    Button {
        width: auto;
        min-width: 10;
        max-width: 1fr;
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
        min-height: 5;
        overflow-x: auto;
    }

    #account_list {
        height: 1fr;
        min-height: 5;
        overflow-y: auto;
    }

    .hidden {
        display: none;
    }

    #mode_selector_container {
        height: auto;
        min-height: 4;
        max-height: 6;
        border: solid $primary;
        padding: 0 1;
        background: $primary 10%;
    }

    #config_container {
        height: auto;
        min-height: 3;
        border: solid $accent;
        padding: 0 1;
        overflow-y: auto;
    }

    #config_form {
        height: auto;
        border: solid $accent;
    }
    
    #config_form > * {
        height: auto;
    }
    
    #config_form Static {
        height: auto;
        min-height: 1;
    }
    
    #config_form Label {
        height: auto;
        min-height: 1;
    }

    .operation-form {
        display: block;
        border: solid $accent;
        padding: 1;
    }

    .operation-form.hidden {
        display: none;
    }

    Input {
        width: 1fr;
        min-width: 20;
    }

    #mode_selector {
        width: 1fr;
        min-width: 15;
    }

    Static {
        text-wrap: wrap;
        overflow: hidden;
    }

    Label {
        text-wrap: wrap;
        overflow: hidden;
    }

    Horizontal {
        width: 1fr;
    }

    Horizontal > Static {
        width: auto;
        min-width: 8;
        max-width: 1fr;
    }
    
    #stats_container Static {
        height: auto;
        min-height: 1;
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
        self.fetched_messages = 0  # Track messages fetched from source (fetching phase)
        self.current_phase = "idle"  # Track current phase: "idle", "fetching", "migrating"
        self.migration_worker: Optional[Worker] = None
        # Mode-specific configuration
        self.backup_path: Optional[Path] = None
        self.restore_path: Optional[Path] = None
        self.sync_strategy = SyncStrategy.INCREMENTAL
        # Domain/account tracking for stats
        self.total_domains = 0
        self.total_accounts = 0
        self.current_account: Optional[str] = None
        self.current_domain: Optional[str] = None
        self.current_folder: Optional[str] = None
        # Track folder-level progress: folder_key -> {account, source_domain, dest_domain, folder, fetched, total, migrated, failed, status}
        self.folder_progress: Dict[str, Dict[str, any]] = {}
        # Map account names to account configs for lookup (handle duplicates by using source_username as key)
        self._account_map: Dict[str, AccountConfig] = {}
        if self.accounts:
            for acc in self.accounts:
                # Use source_username as key since account names can be duplicates
                self._account_map[acc.source_username] = acc
        # Flag to prevent concurrent table updates
        self._table_updating = False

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
                    Vertical(
                        Horizontal(
                            Static("Phase: - ", id="stat_phase"),
                            Static("Total: 0 ", id="stat_total"),
                            Static("Fetched: 0 ", id="stat_fetched"),
                            Static("Migrated: 0 ", id="stat_completed"),
                            Static("Failed: 0 ", id="stat_failed"),
                        ),
                        Horizontal(
                            Static("Remaining: 0 ", id="stat_remaining"),
                            Static("Throughput: 0 msg/min ", id="stat_throughput"),
                            Static("Domains: 0 ", id="stat_domains"),
                            Static("Accounts: 0 ", id="stat_accounts"),
                        ),
                        Horizontal(
                            Static("Current Account: - ", id="stat_current_account"),
                            Static("Current Domain: - ", id="stat_current_domain"),
                            Static("Current Folder: - ", id="stat_current_folder"),
                        ),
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
                    RichLog(id="migration_log", markup=True, auto_scroll=True),
                    id="log_container",
                ),
            ),
            id="main_container",
        )
        yield Footer()

    def on_mount(self) -> None:
        """Called when app starts."""
        # Check terminal size and warn if too small
        terminal_size = self.size
        # Also check Rich console terminal capabilities
        console_width = console.width if console.width else terminal_size.width
        console_height = console.height if console.height else terminal_size.height
        
        if terminal_size.width < 40 or terminal_size.height < 20:
            self.log_message(
                f"Warning: Terminal size ({terminal_size.width}x{terminal_size.height}) is small. "
                "Minimum recommended: 40x20. Some content may be truncated.",
                "warning"
            )
        else:
            # Show terminal info with Rich formatting
            size_info = f"[dim]Terminal: {terminal_size.width}x{terminal_size.height}[/dim]"
            if console_width != terminal_size.width or console_height != terminal_size.height:
                size_info += f" [dim](Console: {console_width}x{console_height})[/dim]"
            self.log_message(
                f"Dashboard initialized. {size_info} Select operation mode to begin."
            )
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
                    Static(f"[dim]Will backup {len(self.accounts)} account(s) from configuration.[/dim]")
                )
            else:
                self._safe_mount(config_form, Static("[dim]No accounts configured. Load config file first.[/dim]"))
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
                    Static(f"[dim]Will restore to {len(self.accounts)} account(s) from configuration.[/dim]")
                )
            else:
                self._safe_mount(config_form, Static("[dim]No accounts configured. Load config file first.[/dim]"))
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
        """Setup domain batch table with responsive columns."""
        table = self.query_one("#domain_table", DataTable)
        # Show individual folders with their progress including account and domain info
        table.add_columns(
            "Account",
            "Source Domain",
            "Dest Domain",
            "Folder",
            "Fetched",
            "Migrated",
            "Total",
            "Status"
        )
        table.cursor_type = "row"

    def _setup_account_list(self) -> None:
        """Setup account list view."""
        # Account list is populated dynamically
        pass

    def _update_display(self) -> None:
        """Update dashboard display at 250ms intervals."""
        # Allow updates if migrating OR if there's folder progress data to display
        # This ensures the table updates even if is_migrating flag gets reset incorrectly
        has_progress_data = len(self.folder_progress) > 0
        
        if not self.is_migrating and not has_progress_data:
            return

        try:
            # Update statistics (only if migrating, to avoid unnecessary work)
            if self.is_migrating:
                self._update_statistics()

            # Always update view if there's progress data or if migrating
            # This ensures the domain table shows data even if is_migrating flag is incorrect
            if self.view_mode == "domain":
                self._update_domain_table()
            else:
                self._update_account_list()
        except Exception as e:
            # Handle errors gracefully to prevent dashboard crashes
            logger.debug(f"Error updating display: {e}", exc_info=True)

    def _safe_query_one(self, selector: str, widget_type=None):
        """Safely query for a widget, returning None if not found instead of raising."""
        try:
            widgets = list(self.query(selector))
            if widget_type:
                widgets = [w for w in widgets if isinstance(w, widget_type)]
            return widgets[0] if widgets else None
        except Exception:
            return None
    
    def _update_statistics(self) -> None:
        """Update statistics panel."""
        # Early return if app is not mounted - widgets may not be accessible yet
        if not hasattr(self, '_mounted') or not self._mounted:
            return
        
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

        # Update labels based on operation mode with Rich formatting
        # Use defensive query instead of query_one
        stats_label = self._safe_query_one("#stats_label", Label)
        if not stats_label:
            return
        throughput_widget = self._safe_query_one("#stat_throughput", Static)
        if self.operation_mode == OperationMode.BACKUP:
            stats_label.update("[bold]Backup Statistics[/bold]")
            if throughput_widget:
                throughput_widget.update(f"Throughput: [bold blue]{throughput:.1f}[/bold blue] files/min")
        elif self.operation_mode == OperationMode.RESTORE:
            stats_label.update("[bold]Restore Statistics[/bold]")
            if throughput_widget:
                throughput_widget.update(f"Throughput: [bold blue]{throughput:.1f}[/bold blue] msg/min")
        elif self.operation_mode == OperationMode.SYNC:
            stats_label.update("[bold]Sync Statistics[/bold]")
            if throughput_widget:
                throughput_widget.update(f"Throughput: [bold blue]{throughput:.1f}[/bold blue] msg/min")
        else:
            stats_label.update("[bold]Migration Statistics[/bold]")
            if throughput_widget:
                throughput_widget.update(f"Throughput: [bold blue]{throughput:.1f}[/bold blue] msg/min")

        # Format numbers with Rich markup for better readability
        # Use thousands separators for large numbers
        def format_number(num: int) -> str:
            """Format number with thousands separators."""
            return f"{num:,}" if num >= 1000 else str(num)
        
        # Update phase indicator with color coding
        phase_display = self.current_phase.title() if self.current_phase != "idle" else "-"
        if self.current_phase == "fetching":
            phase_text = f"Phase: [bold yellow]{phase_display}[/bold yellow]"
        elif self.current_phase == "migrating":
            phase_text = f"Phase: [bold cyan]{phase_display}[/bold cyan]"
        else:
            phase_text = f"Phase: [dim]{phase_display}[/dim]"
        phase_widget = self._safe_query_one("#stat_phase", Static)
        if phase_widget:
            phase_widget.update(phase_text)
        
        total_widget = self._safe_query_one("#stat_total", Static)
        if total_widget:
            total_widget.update(f"Total: [bold]{format_number(total)}[/bold]")
        
        # Show fetched count with percentage only during migration mode
        fetched_widget = self._safe_query_one("#stat_fetched", Static)
        if fetched_widget:
            if self.operation_mode == OperationMode.MIGRATE:
                fetched_display = format_number(self.fetched_messages)
                # Calculate percentage if we have a total
                if total > 0:
                    fetched_pct = (self.fetched_messages / total) * 100
                    fetched_display = f"{fetched_display} ({fetched_pct:.1f}%)"
                else:
                    fetched_display = f"{fetched_display} (-%)"
                
                if self.current_phase == "fetching":
                    fetched_widget.update(f"Fetched: [bold yellow]{fetched_display}[/bold yellow]")
                else:
                    fetched_widget.update(f"Fetched: [dim]{fetched_display}[/dim]")
            else:
                fetched_widget.update(f"Fetched: [dim]-[/dim]")
        
        # Completed messages are actually migrated messages during migration
        completed_widget = self._safe_query_one("#stat_completed", Static)
        if completed_widget:
            if self.operation_mode == OperationMode.MIGRATE:
                migrated_display = format_number(completed)
                # Calculate percentage if we have a total
                if total > 0:
                    migrated_pct = (completed / total) * 100
                    migrated_display = f"{migrated_display} ({migrated_pct:.1f}%)"
                else:
                    migrated_display = f"{migrated_display} (-%)"
                completed_widget.update(f"Migrated: [bold green]{migrated_display}[/bold green]")
            else:
                completed_display = format_number(completed)
                # Calculate percentage if we have a total
                if total > 0:
                    completed_pct = (completed / total) * 100
                    completed_display = f"{completed_display} ({completed_pct:.1f}%)"
                else:
                    completed_display = f"{completed_display} (-%)"
                completed_widget.update(f"Completed: [bold green]{completed_display}[/bold green]")
        
        failed_widget = self._safe_query_one("#stat_failed", Static)
        if failed_widget:
            failed_widget.update(f"Failed: [bold red]{format_number(failed)}[/bold red]")
        
        remaining_widget = self._safe_query_one("#stat_remaining", Static)
        if remaining_widget:
            remaining_widget.update(f"Remaining: [bold yellow]{format_number(remaining)}[/bold yellow]")
        
        # Update domain/account stats with Rich markup
        domains_widget = self._safe_query_one("#stat_domains", Static)
        if domains_widget:
            domains_widget.update(f"Domains: [bold cyan]{format_number(self.total_domains)}[/bold cyan]")
        
        accounts_widget = self._safe_query_one("#stat_accounts", Static)
        if accounts_widget:
            accounts_widget.update(f"Accounts: [bold cyan]{format_number(self.total_accounts)}[/bold cyan]")
        
        current_account_display = self.current_account or "-"
        current_domain_display = self.current_domain or "-"
        current_folder_display = self.current_folder or "-"
        
        current_account_widget = self._safe_query_one("#stat_current_account", Static)
        if current_account_widget:
            current_account_widget.update(f"Current Account: [bold]{current_account_display}[/bold]")
        
        current_domain_widget = self._safe_query_one("#stat_current_domain", Static)
        if current_domain_widget:
            current_domain_widget.update(f"Current Domain: [bold]{current_domain_display}[/bold]")
        
        current_folder_widget = self._safe_query_one("#stat_current_folder", Static)
        if current_folder_widget:
            current_folder_widget.update(f"Current Folder: [bold cyan]{current_folder_display}[/bold cyan]")

    def _update_domain_table(self) -> None:
        """Update domain batch table with Rich formatting - shows individual folders."""
        # Prevent concurrent updates
        if self._table_updating:
            return
        
        try:
            table = self.query_one("#domain_table", DataTable)
        except Exception:
            # Table not found yet, skip update
            return
        
        # Removed _mounted check - the try/except above already handles widget availability
        # If table.query_one succeeds, the widget is available and we can proceed
        
        # Build rows from folder progress tracking
        rows_to_add = []
        
        # If no folder progress yet, show batches as fallback
        if not self.folder_progress:
            # Clear table if empty but handle errors gracefully
            try:
                if table.row_count > 0:
                    table.clear()
            except Exception:
                pass
            return
        
        # Display each folder as a row
        for folder_key, folder_data in sorted(self.folder_progress.items()):
            folder_name = folder_data.get("folder", folder_key.split(":", 1)[-1] if ":" in folder_key else folder_key)
            account = folder_data.get("account", "-")
            source_domain = folder_data.get("source_domain", folder_data.get("domain", "-"))
            dest_domain = folder_data.get("dest_domain", "-")
            fetched = folder_data.get("fetched", 0)
            total = folder_data.get("total", 0)
            migrated = folder_data.get("migrated", 0)
            failed = folder_data.get("failed", 0)
            status = folder_data.get("status", "pending")
            
            # Calculate percentages
            fetched_pct = (fetched / total * 100) if total > 0 else 0
            migrated_pct = (migrated / total * 100) if total > 0 else 0
            
            # Format fetched count with percentage
            if fetched > 0:
                fetched_str = f"[yellow]{fetched:,} ({fetched_pct:.1f}%)[/yellow]"
            else:
                fetched_str = f"[dim]{fetched:,} ({fetched_pct:.1f}%)[/dim]"
            
            # Format migrated count with percentage
            if migrated > 0:
                migrated_str = f"[green]{migrated:,} ({migrated_pct:.1f}%)[/green]"
            else:
                migrated_str = f"[dim]{migrated:,} ({migrated_pct:.1f}%)[/dim]"
            
            # Format status
            status_icon = self._get_folder_status_icon(status)
            if status == "completed":
                status_str = f"[green]{status_icon} {status}[/green]"
            elif status == "failed":
                status_str = f"[red]{status_icon} {status}[/red]"
            elif status == "fetching" or status == "migrating":
                status_str = f"[yellow]{status_icon} {status}[/yellow]"
            else:
                status_str = f"[dim]{status_icon} {status}[/dim]"
            
            # Truncate long folder/account names for display
            folder_display = folder_name
            if len(folder_display) > 25:
                folder_display = folder_display[:22] + "..."
            
            account_display = account
            if len(account_display) > 30:
                account_display = account_display[:27] + "..."
            
            # Truncate domain names if needed
            source_domain_display = source_domain
            if len(source_domain_display) > 20:
                source_domain_display = source_domain_display[:17] + "..."
            
            dest_domain_display = dest_domain
            if len(dest_domain_display) > 20:
                dest_domain_display = dest_domain_display[:17] + "..."
            
            rows_to_add.append((
                f"[bold]{account_display}[/bold]",
                f"[cyan]{source_domain_display}[/cyan]",
                f"[yellow]{dest_domain_display}[/yellow]",
                f"[bold]{folder_display}[/bold]",
                fetched_str,
                migrated_str,
                f"{total:,}",
                status_str,
            ))
        
        # Update table atomically: clear then add all rows
        # Use call_later to defer update to next render cycle to avoid race conditions
        self._table_updating = True
        try:
            # Check current row count to avoid race conditions
            current_row_count = table.row_count
            
            # Instead of clearing immediately, we'll replace rows more carefully
            # First, remove rows that are no longer needed, then add new ones
            # This reduces the chance of rendering a row that was just cleared
            
            # If we have rows to add, clear and rebuild
            if rows_to_add:
                # Clear table only if it has rows, and do it atomically
                if current_row_count > 0:
                    try:
                        # Use a small delay to let any ongoing render complete
                        # But since we're already on the main thread, just clear directly
                        table.clear()
                    except (KeyError, AttributeError) as e:
                        # If clear fails due to race condition, try to recover
                        logger.debug(f"Error clearing domain table (race condition): {e}")
                        # Try to clear by removing rows individually
                        try:
                            while table.row_count > 0:
                                # Get first row key and remove it
                                row_keys = list(table.rows.keys())
                                if row_keys:
                                    table.remove_row(row_keys[0])
                                else:
                                    break
                        except Exception:
                            pass  # If that also fails, just continue
            
            # Add all new rows
            for row in rows_to_add:
                try:
                    table.add_row(*row)
                except (KeyError, AttributeError) as e:
                    # If adding a row fails due to race condition, log and continue
                    logger.debug(f"Error adding row to domain table (race condition): {e}")
                    continue
                except Exception as e:
                    # Other errors - log and continue
                    logger.debug(f"Error adding row to domain table: {e}", exc_info=True)
                    continue
        except (KeyError, AttributeError) as e:
            # Handle race conditions gracefully - table might be in transition
            logger.debug(f"Error updating domain table (race condition): {e}")
            # Try to recover by adding rows without clearing if clear failed
            try:
                for row in rows_to_add:
                    try:
                        table.add_row(*row)
                    except Exception:
                        continue  # Skip this row and continue
            except Exception:
                pass  # If this also fails, just skip this update cycle
        except Exception as e:
            # Handle other errors
            logger.debug(f"Error updating domain table: {e}", exc_info=True)
        finally:
            self._table_updating = False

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

    def _get_folder_status_icon(self, status: str) -> str:
        """Get icon for folder status."""
        icons = {
            "pending": "⏳",
            "fetching": "⬇️",
            "migrating": "⬆️",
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
        """Log a message to the RichLog widget with optional domain context.
        
        Uses Rich Text objects for better performance and styling control.
        RichLog properly handles multi-line messages and Rich markup.
        """
        try:
            log_widget = self.query_one("#migration_log", RichLog)
        except Exception:
            # Widget not available (e.g., called from background thread or UI not ready)
            logger.debug(f"Could not access log widget: {message}")
            return
        timestamp = datetime.now().strftime("%H:%M:%S")
        
        # Build the message using Rich Text object for better performance
        # and more precise styling control
        text = Text()
        
        # Add timestamp with dim style
        text.append(f"[{timestamp}] ", style="dim")
        
        # Add domain prefix if provided
        if domain:
            text.append(f"[{domain}] ", style="cyan dim")
        
        # Add level prefix with appropriate styling
        if level == "error":
            text.append("ERROR: ", style="bold red")
            text.append(message, style="red")
        elif level == "warning":
            text.append("WARNING: ", style="bold yellow")
            text.append(message, style="yellow")
        elif level == "success":
            text.append("SUCCESS: ", style="bold green")
            text.append(message, style="green")
        else:
            text.append(message)
        
        # RichLog handles multi-line messages automatically when markup=True
        # Using Text object provides better performance than markup strings
        log_widget.write(text)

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
        # Reset progress tracking
        self.fetched_messages = 0
        self.completed_messages = 0
        self.failed_messages = 0
        self.total_messages = 0
        self.current_phase = "idle"
        self.folder_progress = {}  # Reset folder progress tracking
        self.log_message("Starting email migration...", "success")

        # Initialize batches from processor
        if hasattr(self.batch_processor, "domain_batches"):
            self.batches = self.batch_processor.domain_batches.copy()
            # Update account map from batches if accounts weren't set in __init__
            if not self._account_map and self.batch_processor.accounts:
                for acc in self.batch_processor.accounts:
                    self._account_map[acc.source_username] = acc
        else:
            self.log_message("Batch processor has no domain batches", "error")
            self.is_migrating = False
            return

        # Setup progress callback
        def progress_callback(
            current: int, 
            total: int, 
            message: str, 
            migrated_count: Optional[int] = None,
            failed_count: Optional[int] = None,
            folder: Optional[str] = None,
            account: Optional[str] = None,
            domain: Optional[str] = None
        ):
            """Progress callback for migration."""
            # Preserve passed domain parameter - don't overwrite it!
            # Only extract from message if domain was not provided
            extracted_domain = None
            if "[" in message and "]" in message:
                start = message.find("[")
                end = message.find("]")
                if start >= 0 and end > start:
                    extracted_domain = message[start + 1 : end]
                    message = message[end + 1 :].strip()
            
            # Use explicitly passed domain first, then extracted from message
            domain_to_use = domain if domain is not None else extracted_domain
            
            # Use explicitly passed account/domain, or extract from message
            if account:
                self.current_account = account
            elif "processing" in message.lower() and "in" in message.lower():
                # Extract account name from messages like "Processing {account.name} in {domain}"
                parts = message.split(" in ")
                if len(parts) >= 2:
                    account_part = parts[0].replace("Processing", "").strip()
                    if account_part:
                        self.current_account = account_part
            
            if domain_to_use:
                self.current_domain = domain_to_use
            elif "processing" in message.lower() and "in" in message.lower():
                parts = message.split(" in ")
                if len(parts) >= 2:
                    domain_part = parts[1].strip()
                    if domain_part:
                        self.current_domain = domain_part

            # Determine current phase based on message content
            message_lower = message.lower()
            is_fetching = "fetching" in message_lower and "migration" not in message_lower
            is_migrating = "migration" in message_lower or (migrated_count is not None)
            is_found_messages = "found" in message_lower and "messages" in message_lower
            
            # Update phase indicator
            if is_fetching:
                self.current_phase = "fetching"
            elif is_migrating:
                self.current_phase = "migrating"
            elif "complete" in message_lower or "finished" in message_lower:
                # Keep current phase until next operation starts
                pass
            elif "starting" in message_lower or "connecting" in message_lower or "counting" in message_lower:
                self.current_phase = "fetching"  # Starting operations begin with fetching
            
            # Update statistics with detailed info if provided
            # Track fetching and migration separately
            if is_fetching:
                # Fetching phase - track fetched messages
                self.fetched_messages = current
                self.total_messages = total
                # Don't update completed_messages during fetch
                if migrated_count is None:
                    # Keep previous completed count if not provided
                    pass
            elif migrated_count is not None:
                # Migration phase - use actual migrated count
                self.completed_messages = migrated_count
                self.total_messages = total
                # Preserve fetched_messages from fetch phase
                # Only update if it's still 0 (fetch phase wasn't tracked properly)
                if self.fetched_messages == 0 and total > 0:
                    # If we didn't track fetching properly, use total as fetched
                    # (since all messages were fetched before migration starts)
                    self.fetched_messages = total
            else:
                # Default: assume progress means processed (for backward compatibility)
                # If message indicates migration, treat as migrated; otherwise as fetched
                if is_migrating:
                    self.completed_messages = current
                else:
                    self.fetched_messages = current
                self.total_messages = total
                
            if failed_count is not None:
                self.failed_messages = failed_count
                
            # Update current folder being processed and track folder-level progress
            if folder:
                self.current_folder = folder
                # Extract domain from folder or use current_domain
                folder_domain = self.current_domain
                if not folder_domain:
                    # Try to extract domain from folder name or account
                    folder_domain = folder.split('.')[-1] if '.' in folder else None
                    if not folder_domain and self.current_account:
                        # Try to extract from account name if it contains @
                        try:
                            folder_domain = extract_domain_from_username(self.current_account)
                        except Exception:
                            pass
                
                # Use explicitly passed account/domain if available
                account_for_key = account if account else self.current_account
                # Use domain_to_use (which preserves passed domain parameter) or fallback to folder_domain
                domain_for_key = domain_to_use if domain_to_use else (domain if domain else folder_domain)
                
                # Find account config to get source/dest domains and unique identifier
                account_config = None
                source_domain = domain_for_key or "-"
                dest_domain = "-"
                account_display = account_for_key or "-"
                
                # Try to find account config by name or source_username
                if account_for_key:
                    # First try to find by account name
                    matching_accounts = [acc for acc in self.accounts if acc.name == account_for_key]
                    if matching_accounts:
                        # If multiple accounts with same name, MUST match by domain to avoid collisions
                        if len(matching_accounts) > 1:
                            if domain_for_key:
                                for acc in matching_accounts:
                                    try:
                                        acc_source_domain = extract_domain_from_username(acc.source_username)
                                        if acc_source_domain == domain_for_key:
                                            account_config = acc
                                            break
                                    except:
                                        pass
                            # If domain matching failed, log warning but still use first match
                            if not account_config:
                                account_config = matching_accounts[0]
                        else:
                            account_config = matching_accounts[0]
                
                # If we found account config, extract domains
                if account_config:
                    try:
                        source_domain = extract_domain_from_username(account_config.source_username)
                    except:
                        source_domain = domain_for_key or "-"
                    try:
                        dest_domain = extract_domain_from_username(account_config.dest_username)
                    except:
                        dest_domain = "-"
                    # Use source_username as unique identifier (handles duplicate account names)
                    account_key = account_config.source_username
                    account_display = f"{account_config.name} ({account_config.source_username})"
                else:
                    # Fallback: use account name or domain
                    account_key = account_for_key or domain_for_key or "unknown"
                
                # Create unique key for folder tracking: source_username:folder
                # This ensures folders with same name from different accounts don't overwrite each other
                folder_key = f"{account_key}:{folder}"
                
                # Initialize or update folder progress tracking
                if folder_key not in self.folder_progress:
                    self.folder_progress[folder_key] = {
                        "folder": folder,  # Store original folder name for display
                        "account": account_display,
                        "source_domain": source_domain,
                        "dest_domain": dest_domain,
                        "fetched": 0,
                        "total": total if total > 0 else 0,
                        "migrated": 0,
                        "failed": 0,
                        "status": "pending",
                    }
                # Update folder progress based on phase
                folder_data = self.folder_progress[folder_key]
                
                # If we found messages, initialize total
                if is_found_messages and total > 0:
                    folder_data["total"] = total
                    folder_data["status"] = "pending"  # Will switch to fetching next
                
                if is_fetching:
                    folder_data["fetched"] = current
                    if total > 0:
                        folder_data["total"] = total
                    folder_data["status"] = "fetching"
                elif is_migrating or migrated_count is not None:
                    folder_data["status"] = "migrating"
                    if migrated_count is not None:
                        folder_data["migrated"] = migrated_count
                    if failed_count is not None:
                        folder_data["failed"] = failed_count
                    # Update total if provided
                    if total > 0:
                        folder_data["total"] = total
                    # If fetching wasn't tracked, set fetched to total
                    if folder_data["fetched"] == 0 and total > 0:
                        folder_data["fetched"] = total
                elif "complete" in message_lower or "finished" in message_lower:
                    folder_data["status"] = "completed"
                elif "failed" in message_lower or "error" in message_lower:
                    folder_data["status"] = "failed"
                
                # Update current account/domain for display
                if account_for_key and not self.current_account:
                    self.current_account = account_for_key
                if domain_for_key and not self.current_domain:
                    self.current_domain = domain_for_key
            
            # Only log important messages (errors, completion, starting), not progress updates
            # Progress is shown in statistics and domain batch view only
            # Specifically exclude fetching/migration progress messages
            should_log = (
                any(keyword in message_lower for keyword in ["error", "failed", "starting migration", "no messages"]) or
                ("complete" in message_lower and "progress" not in message_lower)
            )
            if should_log:
                self.log_message(message, domain=domain)
            
            # Update statistics display (this shows progress in the stats panel)
            # Note: _update_display() also calls _update_statistics(), but calling it here ensures immediate update
            self._update_statistics()
            
            # Update domain/account views to show progress
            self._update_display()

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
        """Run backup in background worker using imap-tools."""
        worker = get_current_worker()

        try:
            total_exported = 0
            
            # Group accounts by domain for domain-level notifications
            # Build domain tracking
            domain_accounts: Dict[str, List[AccountConfig]] = {}
            domain_completed: Dict[str, int] = {}
            domain_total: Dict[str, int] = {}
            domain_exported: Dict[str, int] = {}
            
            for account in self.accounts:
                try:
                    domain = extract_domain_from_username(account.source_username)
                except ValueError:
                    # If domain extraction fails, use "unknown"
                    domain = "unknown"
                
                if domain not in domain_accounts:
                    domain_accounts[domain] = []
                    domain_completed[domain] = 0
                    domain_total[domain] = 0
                    domain_exported[domain] = 0
                domain_accounts[domain].append(account)
                domain_total[domain] += 1
            
            # Update stats for display
            self.total_domains = len(domain_accounts)
            self.total_accounts = len(self.accounts)
            
            for account in self.accounts:
                if worker.is_cancelled:
                    break

                self.log_message(f"Backing up account: {account.name} ({account.source_username})...")
                
                # Update current account/domain for stats display
                try:
                    self.current_domain = extract_domain_from_username(account.source_username)
                except ValueError:
                    self.current_domain = "unknown"
                self.current_account = account.name
                
                # Sanitize email address for filesystem path
                # Replace @ with _at_ and other problematic characters
                sanitized_email = account.source_username.replace("@", "_at_").replace("/", "_").replace("\\", "_")
                account_backup_path = self.backup_path / sanitized_email

                # Create MailBox connection using imap-tools
                mailbox = None
                try:
                    # Determine MailBox class based on SSL/TLS settings
                    if account.source_use_ssl:
                        mailbox = MailBox(account.source_host, port=account.source_port)
                    else:
                        from imap_tools import MailBoxUnencrypted
                        mailbox = MailBoxUnencrypted(account.source_host, port=account.source_port)
                    
                    # Login to mailbox
                    mailbox.login(account.source_username, account.source_password)
                except Exception as e:
                    error_msg = f"Failed to connect to source for {account.name}: {str(e)}"
                    self.log_message(error_msg, "error")
                    self.failed_messages += 1
                    
                    # Send error notification
                    if not worker.is_cancelled and self.notification_service:
                        self.notification_service.send_error(
                            error_type="Backup Connection Error",
                            message=str(e),
                            account_name=f"{account.name} ({account.source_username})"
                        )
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
                        backup_op.export_all_folders, mailbox, progress_callback
                    )

                    account_exported = sum(
                        folder_stats.get("exported", 0) for folder_stats in results.values()
                    )
                    total_exported += account_exported
                    self.log_message(
                        f"Backed up {account_exported} messages from {account.name}", "success"
                    )
                    
                    # Track domain progress
                    try:
                        domain = extract_domain_from_username(account.source_username)
                    except ValueError:
                        domain = "unknown"
                    
                    domain_completed[domain] += 1
                    domain_exported[domain] += account_exported
                    
                    # Send notification for each account as it completes
                    if not worker.is_cancelled and self.notification_service:
                        self.notification_service.send_account_complete(
                            account_name=f"Backup for {account.name} ({account.source_username})",
                            migrated=account_exported,
                            failed=0,
                            total=account_exported,
                        )
                    
                    # Check if all accounts for this domain are complete
                    if not worker.is_cancelled and domain_completed[domain] >= domain_total[domain]:
                        if self.notification_service:
                            self.notification_service.send_domain_batch_complete(
                                domain=domain,
                                accounts_completed=domain_completed[domain],
                                total_accounts=domain_total[domain],
                            )
                        self.log_message(
                            f"Domain {domain} backup complete: {domain_exported[domain]} messages from {domain_completed[domain]} accounts",
                            "success"
                        )
                except Exception as e:
                    # Handle backup operation failures
                    error_msg = f"Backup failed for {account.name}: {str(e)}"
                    self.log_message(error_msg, "error")
                    self.failed_messages += 1
                    
                    # Track domain failure
                    try:
                        domain = extract_domain_from_username(account.source_username)
                    except ValueError:
                        domain = "unknown"
                    
                    # Send error notification with full error details
                    if not worker.is_cancelled and self.notification_service:
                        self.notification_service.send_error(
                            error_type="Backup Operation Error",
                            message=str(e),
                            account_name=f"{account.name} ({account.source_username})"
                        )
                finally:
                    if mailbox:
                        try:
                            mailbox.logout()
                        except Exception:
                            pass  # Ignore logout errors

            if not worker.is_cancelled:
                self.log_message(f"Backup complete! Total: {total_exported} messages", "success")
                self.is_migrating = False

        except Exception as e:
            if not worker.is_cancelled:
                self.log_message(f"Backup error: {str(e)}", "error")
                if self.notification_service:
                    self.notification_service.send_error(
                        error_type="Backup Error", message=str(e), account_name=f"Backup for {account.source_username}"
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

                # Sanitize email address for filesystem path (same as backup)
                sanitized_email = account.source_username.replace("@", "_at_").replace("/", "_").replace("\\", "_")
                account_backup_path = self.restore_path / sanitized_email
                if not account_backup_path.exists():
                    self.log_message(f"Backup not found for {account.name}, skipping...", "warning")
                    continue

                self.log_message(f"Restoring account: {account.name}...")

                # Create MailBox connection using imap-tools
                try:
                    if account.dest_use_ssl:
                        dest_mailbox = MailBox(account.dest_host, port=account.dest_port)
                    else:
                        dest_mailbox = MailBoxUnencrypted(account.dest_host, port=account.dest_port)
                    
                    # Login to mailbox
                    dest_mailbox.login(account.dest_username, account.dest_password)
                except Exception as e:
                    self.log_message(f"Failed to connect to destination for {account.name}: {e}", "error")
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
                        restore_op.import_all_folders, dest_mailbox, progress_callback
                    )

                    account_imported = sum(
                        folder_stats.get("imported", 0) for folder_stats in results.values()
                    )
                    total_imported += account_imported
                    self.log_message(
                        f"Restored {account_imported} messages to {account.name}", "success"
                    )
                finally:
                    dest_mailbox.logout()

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

                # Create MailBox connections using imap-tools
                try:
                    if account.source_use_ssl:
                        source_mailbox = MailBox(account.source_host, port=account.source_port)
                    else:
                        source_mailbox = MailBoxUnencrypted(account.source_host, port=account.source_port)
                    
                    if account.dest_use_ssl:
                        dest_mailbox = MailBox(account.dest_host, port=account.dest_port)
                    else:
                        dest_mailbox = MailBoxUnencrypted(account.dest_host, port=account.dest_port)
                    
                    # Login to mailboxes
                    source_mailbox.login(account.source_username, account.source_password)
                    dest_mailbox.login(account.dest_username, account.dest_password)
                except Exception as e:
                    self.log_message(f"Failed to connect for {account.name}: {e}", "error")
                    continue

                try:
                    sync_op = SyncOperation(
                        source_mailbox=source_mailbox,
                        dest_mailbox=dest_mailbox,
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
                    try:
                        source_mailbox.logout()
                    except Exception:
                        pass
                    try:
                        dest_mailbox.logout()
                    except Exception:
                        pass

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
