"""Domain batch processor for parallel email migration."""
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional

from imap_tools import MailBox

from shadows_mail_tools.config_schema import AccountConfig
from shadows_mail_tools.imap_utils import create_mailbox
from shadows_mail_tools.migration import EmailMigration
from shadows_mail_tools.notification_service import NotificationService
from shadows_mail_tools.state_manager import StateManager

logger = logging.getLogger(__name__)


class BatchStatus(Enum):
    """Status of a domain batch."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class DomainBatch:
    """Represents a batch of accounts for a domain."""

    domain: str
    accounts: List[AccountConfig] = field(default_factory=list)
    status: BatchStatus = BatchStatus.PENDING
    accounts_completed: int = 0
    accounts_failed: int = 0
    total_accounts: int = 0
    errors: List[str] = field(default_factory=list)

    def __post_init__(self):
        """Initialize total_accounts from accounts list."""
        self.total_accounts = len(self.accounts)


@dataclass
class AccountResult:
    """Result of processing a single account."""

    account_name: str
    success: bool
    migrated_count: int = 0
    failed_count: int = 0
    error: Optional[str] = None


def extract_domain_from_username(username: str) -> str:
    """
    Extract domain from email username.

    Args:
        username: Email username (e.g., "user@gmail.com")

    Returns:
        Domain name (e.g., "gmail.com")

    Raises:
        ValueError: If username doesn't contain '@'
    """
    if "@" not in username:
        raise ValueError(f"Invalid email username format: {username}")

    return username.split("@", 1)[1].lower()


class DomainBatchProcessor:
    """Processes email account migrations grouped by domain in parallel."""

    def __init__(
        self,
        accounts: List[AccountConfig],
        concurrency: int = 3,
        notification_service: Optional[NotificationService] = None,
        state_manager: Optional[StateManager] = None,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
    ):
        """
        Initialize the domain batch processor.

        Args:
            accounts: List of account configurations to process
            concurrency: Number of domain batches to process in parallel (default: 3)
            notification_service: Optional notification service for batch completion
            state_manager: Optional state manager for checkpoint persistence
            progress_callback: Optional callback for progress updates
        """
        self.accounts = accounts
        self.concurrency = concurrency
        self.notification_service = notification_service
        self.state_manager = state_manager
        self.progress_callback = progress_callback
        self.domain_batches: Dict[str, DomainBatch] = {}
        self._group_accounts_by_domain()

    def _group_accounts_by_domain(self) -> None:
        """Group accounts by their source domain."""
        for account in self.accounts:
            try:
                # Extract domain from source username
                domain = extract_domain_from_username(account.source_username)

                if domain not in self.domain_batches:
                    self.domain_batches[domain] = DomainBatch(domain=domain)

                self.domain_batches[domain].accounts.append(account)
            except ValueError as e:
                logger.warning(f"Skipping account {account.name}: {e}")
                continue

        # Update total_accounts for each batch
        for batch in self.domain_batches.values():
            batch.total_accounts = len(batch.accounts)

        logger.info(f"Grouped {len(self.accounts)} accounts into {len(self.domain_batches)} domain batches")

    def _process_account(
        self, account: AccountConfig, migration_id: str, account_progress_callback: Optional[Callable] = None
    ) -> AccountResult:
        """
        Process a single account migration.

        Args:
            account: Account configuration to process
            migration_id: Unique migration identifier for state tracking
            account_progress_callback: Optional progress callback for this account

        Returns:
            AccountResult with processing outcome
        """
        account_migration_id = f"{migration_id}_{account.name}"
        logger.info(f"Processing account: {account.name} ({account.source_username})")

        try:
            # Create MailBox instances using imap-tools
            source_mailbox = create_mailbox(
                account.source_host,
                account.source_port,
                account.source_use_ssl,
            )
            dest_mailbox = create_mailbox(
                account.dest_host,
                account.dest_port,
                account.dest_use_ssl,
            )

            # Connect and login to source
            try:
                # #region agent log
                try:
                    import json
                    import time
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "domain_batch_processor.py:158",
                            "message": "Before source_mailbox.login",
                            "data": {
                                "account_name": account.name,
                                "source_host": account.source_host,
                                "source_port": account.source_port,
                                "source_username": account.source_username
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "G"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
                
                source_mailbox.login(account.source_username, account.source_password)
                
                # #region agent log
                try:
                    import json
                    import time
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "domain_batch_processor.py:158",
                            "message": "After source_mailbox.login (success)",
                            "data": {
                                "account_name": account.name,
                                "has_client": hasattr(source_mailbox, 'client'),
                                "client_state": str(source_mailbox.client.state) if hasattr(source_mailbox, 'client') and hasattr(source_mailbox.client, 'state') else "unknown"
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "G"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
            except Exception as e:
                # #region agent log
                try:
                    import json
                    import time
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "domain_batch_processor.py:158",
                            "message": "source_mailbox.login failed",
                            "data": {
                                "account_name": account.name,
                                "error_type": type(e).__name__,
                                "error_message": str(e)[:500]
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "G"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
                
                error_msg = f"Failed to connect to source server for {account.name}: {e}"
                logger.error(error_msg)
                return AccountResult(account_name=account.name, success=False, error=error_msg)

            # Connect and login to destination
            try:
                # #region agent log
                try:
                    import json
                    import time
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "domain_batch_processor.py:166",
                            "message": "Before dest_mailbox.login",
                            "data": {
                                "account_name": account.name,
                                "dest_host": account.dest_host,
                                "dest_port": account.dest_port,
                                "dest_username": account.dest_username
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "H"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
                
                dest_mailbox.login(account.dest_username, account.dest_password)
                
                # #region agent log
                try:
                    import json
                    import time
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "domain_batch_processor.py:166",
                            "message": "After dest_mailbox.login (success)",
                            "data": {
                                "account_name": account.name,
                                "has_client": hasattr(dest_mailbox, 'client'),
                                "client_state": str(dest_mailbox.client.state) if hasattr(dest_mailbox, 'client') and hasattr(dest_mailbox.client, 'state') else "unknown"
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "H"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
            except Exception as e:
                # #region agent log
                try:
                    import json
                    import time
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "domain_batch_processor.py:166",
                            "message": "dest_mailbox.login failed",
                            "data": {
                                "account_name": account.name,
                                "error_type": type(e).__name__,
                                "error_message": str(e)[:500]
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "H"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
                
                error_msg = f"Failed to connect to destination server for {account.name}: {e}"
                logger.error(error_msg)
                source_mailbox.logout()
                return AccountResult(account_name=account.name, success=False, error=error_msg)

            try:
                # Use account-specific callback if provided, otherwise use domain batch processor callback
                migration_callback = account_progress_callback if account_progress_callback else (
                    self.progress_callback if self.progress_callback else None
                )
                
                # Store credentials for reconnection
                source_credentials = (
                    account.source_host,
                    account.source_username,
                    account.source_password,
                    account.source_port,
                    account.source_use_ssl
                )
                dest_credentials = (
                    account.dest_host,
                    account.dest_username,
                    account.dest_password,
                    account.dest_port,
                    account.dest_use_ssl
                )
                
                # Create migration instance with progress callback and credentials for reconnection
                migration = EmailMigration(
                    source_mailbox, 
                    dest_mailbox,
                    progress_callback=migration_callback,
                    source_credentials=source_credentials,
                    dest_credentials=dest_credentials
                )

                # Migrate all folders
                result = migration.migrate_all_folders()

                return AccountResult(
                    account_name=account.name,
                    success=True,
                    migrated_count=result.get("migrated", 0),
                    failed_count=result.get("failed", 0),
                )

            finally:
                # Cleanup connections
                try:
                    source_mailbox.logout()
                except Exception:
                    pass
                try:
                    dest_mailbox.logout()
                except Exception:
                    pass

        except Exception as e:
            error_msg = f"Error processing account {account.name}: {e}"
            logger.error(error_msg, exc_info=True)
            return AccountResult(account_name=account.name, success=False, error=error_msg)

    def _process_domain_batch(self, batch: DomainBatch, migration_id: str) -> DomainBatch:
        """
        Process all accounts in a domain batch.

        Args:
            batch: Domain batch to process
            migration_id: Unique migration identifier

        Returns:
            Updated domain batch with results
        """
        batch.status = BatchStatus.IN_PROGRESS
        logger.info(f"Processing domain batch: {batch.domain} ({batch.total_accounts} accounts)")

        if self.progress_callback:
            self.progress_callback(
                0,
                batch.total_accounts,
                f"Starting domain batch: {batch.domain}",
            )

        batch.accounts_completed = 0
        batch.accounts_failed = 0
        batch.errors = []

        # Process each account in the batch
        for idx, account in enumerate(batch.accounts, 1):
            if self.progress_callback:
                try:
                    self.progress_callback(
                        idx - 1,
                        batch.total_accounts,
                        f"Processing {account.name} in {batch.domain}",
                        folder=None  # No folder yet, just account level
                    )
                except TypeError:
                    # Fallback to old signature
                    self.progress_callback(
                        idx - 1,
                        batch.total_accounts,
                        f"Processing {account.name} in {batch.domain}",
                    )

            # Save checkpoint if state manager available
            if self.state_manager:
                try:
                    self.state_manager.save_checkpoint(
                        account_id=account.name,
                        current_folder="",  # Will be updated during migration
                        last_message_id="",
                        migrated_count=0,
                        failed_count=0,
                    )
                except Exception as e:
                    logger.warning(f"Failed to save checkpoint for {account.name}: {e}")

            # Process account (pass domain and account info via closure in wrapper)
            # Create account-specific wrapper callback
            account_name = account.name
            account_domain = batch.domain
            
            def account_progress_wrapper(
                current: int, 
                total: int, 
                message: str, 
                migrated_count: Optional[int] = None,
                failed_count: Optional[int] = None,
                folder: Optional[str] = None
            ):
                """Wrapper callback that adds account/domain context to folder progress."""
                if self.progress_callback:
                    try:
                        # Try calling with kwargs including account/domain info if callback supports it
                        self.progress_callback(
                            current,
                            total,
                            message,
                            migrated_count=migrated_count,
                            failed_count=failed_count,
                            folder=folder,
                            account=account_name,
                            domain=account_domain
                        )
                    except TypeError:
                        # Fallback to old signature (positional args only)
                        self.progress_callback(current, total, message)
            
            # Store account/domain context for use in _process_account
            # #region agent log
            try:
                import json
                import time
                with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                    f.write(json.dumps({
                        "location": "domain_batch_processor.py:300",
                        "message": "Starting account processing",
                        "data": {
                            "account_name": account.name,
                            "account_domain": batch.domain,
                            "batch_domain": batch.domain,
                            "batch_account_count": len(batch.accounts),
                            "all_accounts_in_batch": [acc.name for acc in batch.accounts]
                        },
                        "timestamp": time.time(),
                        "sessionId": "debug-session",
                        "runId": "current",
                        "hypothesisId": "E"
                    }) + "\n")
            except Exception:
                pass
            # #endregion agent log
            
            result = self._process_account(account, migration_id, account_progress_wrapper)

            if result.success:
                batch.accounts_completed += 1
                logger.info(
                    f"Account {account.name} completed: "
                    f"{result.migrated_count} migrated, {result.failed_count} failed"
                )
                # Send notification for successful account migration
                if self.notification_service:
                    try:
                        total_messages = result.migrated_count + result.failed_count
                        self.notification_service.send_account_complete(
                            account_name=account.name,
                            migrated=result.migrated_count,
                            failed=result.failed_count,
                            total=total_messages if total_messages > 0 else result.migrated_count,
                        )
                    except Exception as e:
                        logger.warning(f"Failed to send account completion notification: {e}")
            else:
                batch.accounts_failed += 1
                error_msg = f"Account {account.name} failed: {result.error}"
                batch.errors.append(error_msg)
                logger.error(error_msg)

                # Check if rate limited - pause batch
                # Note: This would need access to the clients to check is_rate_limited
                # For now, check error message for rate limit indicators
                if any(
                    pattern in error_msg.upper()
                    for pattern in ["RATE LIMIT", "THROTTLED", "OVERQUOTA", "QUOTA"]
                ):
                    batch.status = BatchStatus.FAILED
                    logger.warning(f"Domain batch {batch.domain} paused due to rate limit")
                    # Send notification if available
                    if self.notification_service:
                        try:
                            self.notification_service.send_error(
                                error_type="Domain Batch Rate Limited",
                                message=f"Domain batch {batch.domain} paused due to rate limit on account {account.name}",
                                account_name=account.name,
                            )
                        except Exception as e:
                            logger.warning(f"Failed to send rate limit notification: {e}")
                    break  # Stop processing this batch, continue with others

                # Continue processing other accounts (don't block batch)

        # Determine batch status
        if batch.accounts_failed == batch.total_accounts:
            batch.status = BatchStatus.FAILED
        elif batch.accounts_completed == batch.total_accounts:
            batch.status = BatchStatus.COMPLETED
        else:
            # Partial success
            batch.status = BatchStatus.COMPLETED if batch.accounts_completed > 0 else BatchStatus.FAILED

        logger.info(
            f"Domain batch {batch.domain} completed: "
            f"{batch.accounts_completed}/{batch.total_accounts} accounts succeeded"
        )

        # Send notification if service available
        if self.notification_service:
            try:
                self.notification_service.send_domain_batch_complete(
                    domain=batch.domain,
                    accounts_completed=batch.accounts_completed,
                    total_accounts=batch.total_accounts,
                )
            except Exception as e:
                logger.warning(f"Failed to send notification for {batch.domain}: {e}")

        return batch

    def process_batches(self, migration_id: Optional[str] = None) -> Dict[str, DomainBatch]:
        """
        Process all domain batches in parallel.

        Args:
            migration_id: Optional unique migration identifier (default: timestamp-based)

        Returns:
            Dictionary mapping domain to DomainBatch with results
        """
        if not self.domain_batches:
            logger.warning("No domain batches to process")
            return {}

        if migration_id is None:
            migration_id = f"migration_{int(time.time())}"

        logger.info(
            f"Starting batch processing: {len(self.domain_batches)} batches, "
            f"concurrency={self.concurrency}"
        )

        # Send migration started notification
        total_accounts = sum(b.total_accounts for b in self.domain_batches.values())
        if self.notification_service:
            try:
                self.notification_service.send_migration_started(
                    total_accounts=total_accounts,
                    total_batches=len(self.domain_batches),
                    migration_id=migration_id,
                )
            except Exception as e:
                logger.warning(f"Failed to send migration started notification: {e}")

        # Process batches in parallel using ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=self.concurrency) as executor:
            # Submit all batches
            future_to_batch = {
                executor.submit(self._process_domain_batch, batch, migration_id): batch
                for batch in self.domain_batches.values()
            }

            # Process completed batches
            for future in as_completed(future_to_batch):
                batch = future_to_batch[future]
                try:
                    completed_batch = future.result()
                    logger.info(
                        f"Batch {completed_batch.domain} finished: "
                        f"status={completed_batch.status.value}, "
                        f"completed={completed_batch.accounts_completed}/{completed_batch.total_accounts}"
                    )
                except Exception as e:
                    logger.error(f"Batch {batch.domain} raised exception: {e}", exc_info=True)
                    batch.status = BatchStatus.FAILED
                    batch.errors.append(f"Batch processing error: {e}")

        # Summary
        total_completed = sum(
            1 for b in self.domain_batches.values() if b.status == BatchStatus.COMPLETED
        )
        total_failed = sum(
            1 for b in self.domain_batches.values() if b.status == BatchStatus.FAILED
        )

        logger.info(
            f"Batch processing complete: {total_completed} succeeded, {total_failed} failed"
        )

        return self.domain_batches

    def get_batch_status(self, domain: str) -> Optional[BatchStatus]:
        """
        Get status of a domain batch.

        Args:
            domain: Domain name

        Returns:
            BatchStatus or None if domain not found
        """
        batch = self.domain_batches.get(domain)
        return batch.status if batch else None

    def get_overall_progress(self) -> Dict[str, int]:
        """
        Get overall progress across all batches.

        Returns:
            Dictionary with total accounts, completed, and failed counts
        """
        total_accounts = sum(b.total_accounts for b in self.domain_batches.values())
        total_completed = sum(b.accounts_completed for b in self.domain_batches.values())
        total_failed = sum(b.accounts_failed for b in self.domain_batches.values())

        return {
            "total_accounts": total_accounts,
            "completed": total_completed,
            "failed": total_failed,
            "total_batches": len(self.domain_batches),
            "completed_batches": sum(
                1 for b in self.domain_batches.values() if b.status == BatchStatus.COMPLETED
            ),
            "failed_batches": sum(
                1 for b in self.domain_batches.values() if b.status == BatchStatus.FAILED
            ),
        }
