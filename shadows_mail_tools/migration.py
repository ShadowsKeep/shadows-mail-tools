"""Email migration logic."""
import logging
from typing import Callable, Dict, List, Optional, Union

from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.folder_mapping import FolderMapping

logger = logging.getLogger(__name__)


class EmailMigration:
    """Handles email migration between source and destination servers."""

    def __init__(
        self,
        source_client: EmailClient,
        dest_client: EmailClient,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
    ):
        """Initialize email migration.

        Args:
            source_client: Source email client
            dest_client: Destination email client
            progress_callback: Optional callback for progress updates
                              (current, total, status_message)
        """
        self.source_client = source_client
        self.dest_client = dest_client
        self.progress_callback = progress_callback
        self.migrated_count = 0
        self.failed_count = 0
        self.errors: List[str] = []

    def migrate_folder(
        self, source_folder: str, dest_folder: str, limit: Optional[int] = None
    ) -> dict:
        """Migrate messages from source folder to destination folder.

        Args:
            source_folder: Source folder name
            dest_folder: Destination folder name
            limit: Maximum number of messages to migrate (None for all)

        Returns:
            Dictionary with migration statistics
        """
        self.migrated_count = 0
        self.failed_count = 0
        self.errors = []

        if self.progress_callback:
            self.progress_callback(0, 0, f"Starting migration from {source_folder}")

        # Get message count
        total_messages = self.source_client.get_message_count(source_folder)
        if limit:
            total_messages = min(total_messages, limit)

        if total_messages == 0:
            if self.progress_callback:
                self.progress_callback(0, 0, f"No messages found in {source_folder}")
            return {
                "total": 0,
                "migrated": 0,
                "failed": 0,
                "errors": [],
            }

        # Fetch messages
        if self.progress_callback:
            self.progress_callback(0, total_messages, f"Fetching messages from {source_folder}")

        messages = self.source_client.fetch_messages(source_folder, limit=limit)

        if not messages:
            if self.progress_callback:
                self.progress_callback(0, total_messages, "No messages to migrate")
            return {
                "total": total_messages,
                "migrated": 0,
                "failed": 0,
                "errors": [],
            }

        # Check if rate limited before starting migration
        if self.source_client.is_rate_limited or self.dest_client.is_rate_limited:
            error_msg = "Rate limit detected, migration paused"
            self.errors.append(error_msg)
            logger.error(error_msg)
            return {
                "total": total_messages,
                "migrated": 0,
                "failed": 0,
                "errors": self.errors,
            }

        # Migrate each message
        for idx, (msg_id, msg_data) in enumerate(messages, 1):
            if self.progress_callback:
                self.progress_callback(
                    idx, total_messages, f"Migrating message {idx}/{total_messages}"
                )

            # Check for rate limit during migration
            if self.dest_client.is_rate_limited:
                error_msg = f"Rate limit detected during migration, stopping at message {idx}"
                self.errors.append(error_msg)
                logger.error(error_msg)
                break

            if self.dest_client.upload_message(dest_folder, msg_data):
                self.migrated_count += 1
            else:
                self.failed_count += 1
                error_msg = f"Failed to migrate message {msg_id}"
                self.errors.append(error_msg)
                logger.error(error_msg)

        if self.progress_callback:
            self.progress_callback(
                total_messages,
                total_messages,
                f"Migration complete: {self.migrated_count} migrated, {self.failed_count} failed",
            )

        return {
            "total": total_messages,
            "migrated": self.migrated_count,
            "failed": self.failed_count,
            "errors": self.errors,
        }

    def migrate_all_folders(
        self, folder_mapping: Optional[Union[Dict[str, str], FolderMapping]] = None
    ) -> dict:
        """Migrate all folders from source to destination.

        Args:
            folder_mapping: Optional dict or FolderMapping instance mapping source folder names
                          to dest folder names. If None, uses same folder names.

        Returns:
            Dictionary with overall migration statistics
        """
        source_folders = self.source_client.list_folders()
        if not source_folders:
            return {
                "folders": 0,
                "total_messages": 0,
                "migrated": 0,
                "failed": 0,
                "errors": [],
            }

        total_migrated = 0
        total_failed = 0
        all_errors = []

        for source_folder in source_folders:
            # Handle FolderMapping instance or dict
            if isinstance(folder_mapping, FolderMapping):
                dest_folder = folder_mapping.map_folder(source_folder)
            elif isinstance(folder_mapping, dict):
                dest_folder = folder_mapping.get(source_folder, source_folder)
            else:
                dest_folder = source_folder

            result = self.migrate_folder(source_folder, dest_folder)
            total_migrated += result["migrated"]
            total_failed += result["failed"]
            all_errors.extend(result["errors"])

        return {
            "folders": len(source_folders),
            "total_messages": total_migrated + total_failed,
            "migrated": total_migrated,
            "failed": total_failed,
            "errors": all_errors,
        }
