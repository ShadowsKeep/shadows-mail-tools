"""Command-line interface for shadows-mail-tools."""
import logging
import sys
from pathlib import Path
from typing import Optional

import click

from shadows_mail_tools.config_loader import ConfigLoadError, ConfigLoader, ConfigValidationError
from shadows_mail_tools.config_schema import AccountConfig, Config
from shadows_mail_tools.credential_provider import CredentialProvider
from shadows_mail_tools.dashboard import run_dashboard
from shadows_mail_tools.domain_batch_processor import DomainBatchProcessor
from shadows_mail_tools.logging_config import get_log_file_path, setup_logging
from shadows_mail_tools.maildir_operations import MaildirBackup, MaildirRestore
from shadows_mail_tools.notification_service import NotificationService
from shadows_mail_tools.state_manager import StateManager
from shadows_mail_tools.sync_operations import SyncOperation, SyncStrategy

# Logger will be configured in CLI group function
logger = logging.getLogger(__name__)

# Default config location
DEFAULT_CONFIG_PATH = Path.home() / ".shadows-mail-tools" / "config.yaml"


def load_config(config_path: Optional[str] = None) -> Config:
    """
    Load and validate configuration from file.

    Args:
        config_path: Path to config file (default: ~/.shadows-mail-tools/config.yaml)

    Returns:
        Loaded and validated Config object

    Raises:
        click.ClickException: If config loading or validation fails
    """
    if config_path is None:
        config_path = str(DEFAULT_CONFIG_PATH)

    try:
        loader = ConfigLoader(config_path)
        config = loader.load()
        return config
    except ConfigLoadError as e:
        raise click.ClickException(f"Failed to load configuration: {e}")
    except ConfigValidationError as e:
        raise click.ClickException(f"Configuration validation failed: {e}")


def load_credentials_for_account(
    account: AccountConfig, credential_provider: CredentialProvider
) -> AccountConfig:
    """
    Load credentials for an account using CredentialProvider.

    If account credentials are empty or look like credential references,
    attempt to load from CredentialProvider.

    Args:
        account: Account configuration
        credential_provider: CredentialProvider instance

    Returns:
        AccountConfig with credentials loaded
    """
    # Try to load source credentials if they look like a reference
    # (e.g., if password is empty or looks like a reference pattern)
    if not account.source_password or account.source_password.startswith("${"):
        try:
            # Use account name as credential reference
            username, password = credential_provider.get_credential(account.name)
            account.source_username = username
            account.source_password = password
        except Exception as e:
            logger.debug(f"Could not load credentials for {account.name}: {e}")
            # Continue with existing credentials if any

    # Try to load destination credentials similarly
    if not account.dest_password or account.dest_password.startswith("${"):
        try:
            # Try account name with _dest suffix
            dest_ref = f"{account.name}_dest"
            username, password = credential_provider.get_credential(dest_ref)
            account.dest_username = username
            account.dest_password = password
        except Exception:
            # If dest credentials not found, use source credentials
            if account.source_password:
                account.dest_username = account.source_username
                account.dest_password = account.source_password

    return account


@click.group()
@click.version_option(version="0.1.0")
@click.option(
    "--log-file",
    type=click.Path(),
    default=None,
    help="Path to log file (default: ~/.shadows-mail-tools/logs/shadows-mail-tools.log)",
)
@click.option(
    "--log-level",
    type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], case_sensitive=False),
    default="INFO",
    help="Logging level (default: INFO)",
)
@click.pass_context
def cli(ctx, log_file, log_level):
    """Shadows Mail Tools - Email migration, backup, restore, and sync."""
    # Ensure context object exists
    ctx.ensure_object(dict)
    
    # Convert log level string to logging constant
    log_level_map = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
    }
    log_level_int = log_level_map.get(log_level.upper(), logging.INFO)
    
    # Setup logging with file output
    log_file_path = Path(log_file) if log_file else None
    setup_logging(log_level=log_level_int, log_file=log_file_path)
    
    # Store in context for subcommands
    ctx.obj["log_file"] = log_file_path
    ctx.obj["log_level"] = log_level_int


@cli.command()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True, readable=True),
    default=None,
    help=f"Path to configuration file (default: {DEFAULT_CONFIG_PATH})",
)
def dashboard(config: Optional[str]):
    """Launch the interactive terminal dashboard."""
    try:
        # Log file location info
        log_file = get_log_file_path()
        logger.info(f"Log file: {log_file}")
        
        # Load config if provided
        batch_processor = None
        accounts = None
        notification_service = None
        if config:
            cfg = load_config(config)
            # Create batch processor from config
            credential_provider = CredentialProvider()
            accounts = [
                load_credentials_for_account(acc, credential_provider)
                for acc in cfg.accounts
            ]
            batch_processor = DomainBatchProcessor(
                accounts=accounts,
                concurrency=cfg.settings.concurrency,
            )
            # Create notification service if configured
            if cfg.notifications and cfg.notifications.discord_webhook_url:
                notification_service = NotificationService(cfg.notifications.discord_webhook_url)

        run_dashboard(
            batch_processor=batch_processor,
            accounts=accounts,
            notification_service=notification_service,
        )
    except KeyboardInterrupt:
        click.echo("\nDashboard closed by user.")
        sys.exit(0)
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        logger.exception("Dashboard error")
        sys.exit(1)


@cli.command()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True, readable=True),
    default=None,
    help=f"Path to configuration file (default: {DEFAULT_CONFIG_PATH})",
)
@click.option(
    "--concurrency",
    type=int,
    default=None,
    help="Number of domain batches to process in parallel (overrides config)",
)
@click.option(
    "--checkpoint-interval",
    type=int,
    default=None,
    help="Checkpoint interval in seconds (overrides config)",
)
@click.option(
    "--resume",
    is_flag=True,
    default=False,
    help="Resume migration from last checkpoint",
)
@click.option(
    "--migration-id",
    type=str,
    default=None,
    help="Migration ID for checkpoint resume (required with --resume)",
)
def migrate(
    config: Optional[str],
    concurrency: Optional[int],
    checkpoint_interval: Optional[int],
    resume: bool,
    migration_id: Optional[str],
):
    """Migrate emails between accounts using domain batch processing."""
    try:
        # Load configuration
        cfg = load_config(config)

        # Apply command-line overrides
        if concurrency is not None:
            cfg.settings.concurrency = concurrency
        if checkpoint_interval is not None:
            cfg.settings.checkpoint_interval = checkpoint_interval

        # Validate resume parameters
        if resume and not migration_id:
            raise click.ClickException("--migration-id is required when using --resume")

        # Initialize components
        credential_provider = CredentialProvider()

        # Load credentials for all accounts
        accounts = [load_credentials_for_account(acc, credential_provider) for acc in cfg.accounts]

        # Create notification service if configured
        notification_service = None
        if cfg.notifications and cfg.notifications.discord_webhook_url:
            notification_service = NotificationService(cfg.notifications.discord_webhook_url)

        # Create state manager
        state_manager = StateManager(
            migration_id=migration_id,
            checkpoint_interval=cfg.settings.checkpoint_interval,
        )

        # Load checkpoint if resuming
        if resume:
            checkpoint = state_manager.load_checkpoint(migration_id)
            if checkpoint:
                click.echo(f"Resuming migration {migration_id} from checkpoint...")
                click.echo(
                    f"Last processed: account={checkpoint.get('account_id')}, "
                    f"folder={checkpoint.get('current_folder')}, "
                    f"message={checkpoint.get('last_message_id')}"
                )
            else:
                raise click.ClickException(f"No checkpoint found for migration {migration_id}")

        # Create domain batch processor
        processor = DomainBatchProcessor(
            accounts=accounts,
            concurrency=cfg.settings.concurrency,
            notification_service=notification_service,
            state_manager=state_manager,
        )

        # Process batches
        click.echo(f"Starting migration with concurrency={cfg.settings.concurrency}...")
        results = processor.process_batches(migration_id=migration_id)

        # Display results
        total_completed = sum(
            1 for b in results.values() if b.status.value == "completed"
        )
        total_failed = sum(1 for b in results.values() if b.status.value == "failed")

        click.echo(f"\nMigration complete!")
        click.echo(f"Batches completed: {total_completed}")
        click.echo(f"Batches failed: {total_failed}")

        for domain, batch in results.items():
            click.echo(
                f"  {domain}: {batch.accounts_completed}/{batch.total_accounts} accounts "
                f"({batch.status.value})"
            )

    except click.ClickException:
        raise
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        logger.exception("Migration error")
        sys.exit(1)


@cli.command()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True, readable=True),
    default=None,
    help=f"Path to configuration file (default: {DEFAULT_CONFIG_PATH})",
)
@click.option(
    "--output-dir",
    "-o",
    type=click.Path(file_okay=False, dir_okay=True),
    required=True,
    help="Output directory for Maildir backup",
)
@click.option(
    "--account",
    type=str,
    default=None,
    help="Specific account name to backup (default: all accounts)",
)
def backup(config: Optional[str], output_dir: str, account: Optional[str]):
    """Backup emails to Maildir++ format."""
    try:
        # Load configuration
        cfg = load_config(config)

        # Initialize components
        credential_provider = CredentialProvider()
        accounts = [load_credentials_for_account(acc, credential_provider) for acc in cfg.accounts]

        # Filter by account if specified
        if account:
            accounts = [acc for acc in accounts if acc.name == account]
            if not accounts:
                raise click.ClickException(f"Account '{account}' not found in configuration")

        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        click.echo(f"Starting backup to {output_path}...")

        for acc in accounts:
            click.echo(f"Backing up account: {acc.name}...")

            from imap_tools import MailBox, MailBoxUnencrypted

            # Create MailBox connection using imap-tools
            try:
                if acc.source_use_ssl:
                    mailbox = MailBox(acc.source_host, port=acc.source_port)
                else:
                    mailbox = MailBoxUnencrypted(acc.source_host, port=acc.source_port)
                
                # Login to mailbox
                mailbox.login(acc.source_username, acc.source_password)
            except Exception as e:
                click.echo(f"Failed to connect to source for {acc.name}: {e}", err=True)
                continue

            try:
                # Sanitize email address for filesystem path
                sanitized_email = acc.source_username.replace("@", "_at_").replace("/", "_").replace("\\", "_")
                backup_op = MaildirBackup(output_path / sanitized_email)
                results = backup_op.export_all_folders(mailbox)

                total_messages = sum(folder_stats.get("exported", 0) for folder_stats in results.values())
                click.echo(f"  Backed up {total_messages} messages from {len(results)} folders")
            finally:
                mailbox.logout()

        click.echo("Backup complete!")

    except click.ClickException:
        raise
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        logger.exception("Backup error")
        sys.exit(1)


@cli.command()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True, readable=True),
    default=None,
    help=f"Path to configuration file (default: {DEFAULT_CONFIG_PATH})",
)
@click.option(
    "--input-dir",
    "-i",
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    required=True,
    help="Input directory containing Maildir backup",
)
@click.option(
    "--account",
    type=str,
    default=None,
    help="Specific account name to restore (default: all accounts)",
)
def restore(config: Optional[str], input_dir: str, account: Optional[str]):
    """Restore emails from Maildir++ format."""
    try:
        # Load configuration
        cfg = load_config(config)

        # Initialize components
        credential_provider = CredentialProvider()
        accounts = [load_credentials_for_account(acc, credential_provider) for acc in cfg.accounts]

        # Filter by account if specified
        if account:
            accounts = [acc for acc in accounts if acc.name == account]
            if not accounts:
                raise click.ClickException(f"Account '{account}' not found in configuration")

        input_path = Path(input_dir)

        click.echo(f"Starting restore from {input_path}...")

        for acc in accounts:
            # Sanitize email address for filesystem path (same as backup)
            sanitized_email = acc.source_username.replace("@", "_at_").replace("/", "_").replace("\\", "_")
            account_backup_path = input_path / sanitized_email
            if not account_backup_path.exists():
                click.echo(f"Backup not found for {acc.name}, skipping...", err=True)
                continue

            click.echo(f"Restoring account: {acc.name}...")

            from imap_tools import MailBox, MailBoxUnencrypted

            # Create MailBox connection using imap-tools
            try:
                if acc.dest_use_ssl:
                    dest_mailbox = MailBox(acc.dest_host, port=acc.dest_port)
                else:
                    dest_mailbox = MailBoxUnencrypted(acc.dest_host, port=acc.dest_port)
                
                # Login to mailbox
                dest_mailbox.login(acc.dest_username, acc.dest_password)
            except Exception as e:
                click.echo(f"Failed to connect to destination for {acc.name}: {e}", err=True)
                continue

            try:
                restore_op = MaildirRestore(account_backup_path)
                results = restore_op.import_all_folders(dest_mailbox)

                total_messages = sum(
                    folder_stats.get("imported", 0) for folder_stats in results.values()
                )
                click.echo(f"  Restored {total_messages} messages to {len(results)} folders")
            finally:
                dest_mailbox.logout()

        click.echo("Restore complete!")

    except click.ClickException:
        raise
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        logger.exception("Restore error")
        sys.exit(1)


@cli.command()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True, readable=True),
    default=None,
    help=f"Path to configuration file (default: {DEFAULT_CONFIG_PATH})",
)
@click.option(
    "--strategy",
    type=click.Choice(["one-way", "incremental"], case_sensitive=False),
    default="incremental",
    help="Sync strategy: one-way or incremental",
)
@click.option(
    "--account",
    type=str,
    default=None,
    help="Specific account name to sync (default: all accounts)",
)
def sync(config: Optional[str], strategy: str, account: Optional[str]):
    """Synchronize emails between source and destination accounts."""
    try:
        # Load configuration
        cfg = load_config(config)

        # Initialize components
        credential_provider = CredentialProvider()
        accounts = [load_credentials_for_account(acc, credential_provider) for acc in cfg.accounts]

        # Filter by account if specified
        if account:
            accounts = [acc for acc in accounts if acc.name == account]
            if not accounts:
                raise click.ClickException(f"Account '{account}' not found in configuration")

        # Create state manager for sync state
        state_manager = StateManager(checkpoint_interval=cfg.settings.checkpoint_interval)

        # Determine sync strategy
        sync_strategy = (
            SyncStrategy.INCREMENTAL if strategy.lower() == "incremental" else SyncStrategy.ONE_WAY
        )

        click.echo(f"Starting sync with strategy: {sync_strategy.value}...")

        for acc in accounts:
            click.echo(f"Syncing account: {acc.name}...")

            from imap_tools import MailBox, MailBoxUnencrypted

            # Create MailBox connections using imap-tools
            try:
                if acc.source_use_ssl:
                    source_mailbox = MailBox(acc.source_host, port=acc.source_port)
                else:
                    source_mailbox = MailBoxUnencrypted(acc.source_host, port=acc.source_port)
                
                if acc.dest_use_ssl:
                    dest_mailbox = MailBox(acc.dest_host, port=acc.dest_port)
                else:
                    dest_mailbox = MailBoxUnencrypted(acc.dest_host, port=acc.dest_port)
                
                # Login to mailboxes
                source_mailbox.login(acc.source_username, acc.source_password)
                dest_mailbox.login(acc.dest_username, acc.dest_password)
            except Exception as e:
                click.echo(f"Failed to connect for {acc.name}: {e}", err=True)
                continue

            try:
                sync_op = SyncOperation(
                    source_mailbox=source_mailbox,
                    dest_mailbox=dest_mailbox,
                    strategy=sync_strategy,
                    state_manager=state_manager,
                )

                results = sync_op.sync_all_folders()

                total_synced = sum(folder_stats.get("synced", 0) for folder_stats in results.values())
                click.echo(f"  Synced {total_synced} messages across {len(results)} folders")
            finally:
                try:
                    source_mailbox.logout()
                except Exception:
                    pass
                try:
                    dest_mailbox.logout()
                except Exception:
                    pass

        click.echo("Sync complete!")

    except click.ClickException:
        raise
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        logger.exception("Sync error")
        sys.exit(1)


def main():
    """Main entry point."""
    cli()


if __name__ == "__main__":
    main()
