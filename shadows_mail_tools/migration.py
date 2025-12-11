"""Email migration logic."""
import logging
import time
from typing import Callable, Dict, List, Optional, Union

from imap_tools import MailBox
from shadows_mail_tools.folder_mapping import FolderMapping

logger = logging.getLogger(__name__)


class EmailMigration:
    """Handles email migration between source and destination servers."""

    def __init__(
        self,
        source_mailbox: MailBox,
        dest_mailbox: MailBox,
        progress_callback: Optional[Callable] = None,
    ):
        """Initialize email migration.

        Args:
            source_mailbox: Source MailBox instance (already logged in)
            dest_mailbox: Destination MailBox instance (already logged in)
            progress_callback: Optional callback for progress updates.
                              Signature: (current: int, total: int, message: str, 
                                         migrated_count: int, failed_count: int, folder: str)
                              All args after message are optional keyword arguments.
        """
        self.source_mailbox = source_mailbox
        self.dest_mailbox = dest_mailbox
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
            try:
                self.progress_callback(0, 0, f"Starting migration from {source_folder}", folder=source_folder)
            except TypeError:
                self.progress_callback(0, 0, f"Starting migration from {source_folder}")

        # Set source folder and get message count
        if self.progress_callback:
            try:
                self.progress_callback(0, 0, f"Connecting to folder {source_folder}...", folder=source_folder)
            except TypeError:
                self.progress_callback(0, 0, f"Connecting to folder {source_folder}...")
        
        self.source_mailbox.folder.set(source_folder)
        
        if self.progress_callback:
            try:
                self.progress_callback(0, 0, f"Counting messages in {source_folder}...", folder=source_folder)
            except TypeError:
                self.progress_callback(0, 0, f"Counting messages in {source_folder}...")
        
        uids = self.source_mailbox.uids()
        total_messages = len(uids)
        
        if self.progress_callback:
            try:
                self.progress_callback(0, total_messages, f"Found {total_messages} messages in {source_folder}", folder=source_folder)
            except TypeError:
                self.progress_callback(0, total_messages, f"Found {total_messages} messages in {source_folder}")
        
        if limit:
            total_messages = min(total_messages, limit)
            uids = uids[:limit]

        if total_messages == 0:
            if self.progress_callback:
                try:
                    self.progress_callback(0, 0, f"No messages found in {source_folder}", folder=source_folder)
                except TypeError:
                    self.progress_callback(0, 0, f"No messages found in {source_folder}")
            return {
                "total": 0,
                "migrated": 0,
                "failed": 0,
                "errors": [],
            }

        # Fetch messages using imap-tools with progress updates
        if self.progress_callback:
            try:
                self.progress_callback(0, total_messages, f"Fetching messages from {source_folder}", folder=source_folder)
            except TypeError:
                self.progress_callback(0, total_messages, f"Fetching messages from {source_folder}")

        # Fetch messages with progress updates
        messages = []
        fetch_log_interval = 10  # Update dashboard every 10 messages during fetch
        fetch_heartbeat_interval = 15.0  # Show heartbeat every 15 seconds if no progress
        fetch_count = 0
        last_fetch_log_time = time.time()
        last_fetch_log_count = 0
        
        try:
            # Iterate through fetch generator to show progress
            for msg in self.source_mailbox.fetch():
                messages.append(msg)
                fetch_count += 1
                current_time = time.time()
                
                # Update dashboard progress every N messages OR if too much time has passed (heartbeat)
                time_since_last_log = current_time - last_fetch_log_time
                should_update = (
                    fetch_count % fetch_log_interval == 0 or 
                    fetch_count == 1 or 
                    fetch_count == total_messages or
                    time_since_last_log >= fetch_heartbeat_interval
                )
                
                if should_update and self.progress_callback:
                    fetch_progress_pct = (fetch_count / total_messages * 100) if total_messages > 0 else 0
                    
                    if time_since_last_log >= fetch_heartbeat_interval and fetch_count == last_fetch_log_count:
                        # Heartbeat - still working but no new messages
                        message = f"Fetching {source_folder}: Still working... ({fetch_count}/{total_messages} fetched, {fetch_progress_pct:.1f}%)"
                    else:
                        message = f"Fetching messages from {source_folder}: {fetch_count}/{total_messages} ({fetch_progress_pct:.1f}%)"
                    
                    try:
                        self.progress_callback(
                            fetch_count,
                            total_messages,
                            message,
                            folder=source_folder
                        )
                    except TypeError:
                        # Fallback to old signature
                        self.progress_callback(
                            fetch_count,
                            total_messages,
                            f"Fetching message {fetch_count}/{total_messages} from {source_folder}"
                        )
                    
                    last_fetch_log_time = current_time
                    last_fetch_log_count = fetch_count
        except Exception as fetch_error:
            logger.error(f"Error during message fetch: {fetch_error}")
            # Continue with whatever we've fetched so far
        
        if not messages:
            if self.progress_callback:
                try:
                    self.progress_callback(0, total_messages, "No messages to migrate", folder=source_folder)
                except TypeError:
                    self.progress_callback(0, total_messages, "No messages to migrate")
            return {
                "total": total_messages,
                "migrated": 0,
                "failed": 0,
                "errors": [],
            }

        # Ensure destination folder exists
        try:
            dest_folders = [f.name for f in self.dest_mailbox.folder.list()]
            if dest_folder not in dest_folders:
                logger.info(f"Creating destination folder: {dest_folder}")
                status, response = self.dest_mailbox.client.create(dest_folder)
                if status != "OK":
                    logger.warning(f"Failed to create folder {dest_folder}: {response}")
                    # Continue anyway - might work if folder was created by another process
                else:
                    logger.debug(f"Successfully created folder: {dest_folder}")
        except Exception as e:
            logger.warning(f"Error checking/creating folder {dest_folder}: {e}")
            # Continue anyway - folder might already exist

        # Migrate each message
        log_interval = 10  # Update dashboard every 10 messages
        heartbeat_interval = 15.0  # Show heartbeat every 15 seconds if no progress
        last_log_time = time.time()
        last_log_count = 0
        
        for idx, msg in enumerate(messages, 1):
            # Progress callback is called at log intervals now, not for every message

            try:
                # Get full message data including attachments
                message_data = msg.obj.as_bytes()
                
                # Set destination folder (should already exist from pre-check, but try anyway)
                try:
                    self.dest_mailbox.folder.set(dest_folder)
                except Exception as folder_error:
                    # Folder might not exist, try to create it
                    if "doesn't exist" in str(folder_error) or "NO" in str(folder_error):
                        logger.info(f"Folder {dest_folder} doesn't exist, creating it...")
                        status, response = self.dest_mailbox.client.create(dest_folder)
                        if status == "OK" or "ALREADYEXISTS" in str(response):
                            # Folder created or already exists - both are fine
                            if status == "OK":
                                logger.info(f"Successfully created folder: {dest_folder}")
                            # Try to set folder again after creation
                            try:
                                self.dest_mailbox.folder.set(dest_folder)
                            except Exception:
                                # If it still fails after creation, log and continue
                                logger.warning(f"Could not set folder {dest_folder} even after creation attempt")
                                raise
                        else:
                            raise Exception(f"Failed to create folder {dest_folder}: {response}")
                    else:
                        raise
                
                # Filter out system flags that can't be set (like \RECENT)
                # Only settable flags are: \Seen, \Answered, \Flagged, \Deleted, \Draft
                settable_flags = {"\\Seen", "\\Answered", "\\Flagged", "\\Deleted", "\\Draft"}
                # Convert msg.flags to set if it's not already, then filter
                flags_set = set(msg.flags) if msg.flags else set()
                filtered_flags = {flag for flag in flags_set if flag in settable_flags}
                
                # Append message to destination
                self.dest_mailbox.append(
                    message_data, 
                    folder=dest_folder, 
                    flag_set=filtered_flags if filtered_flags else None
                )
                
                self.migrated_count += 1
            except Exception as e:
                self.failed_count += 1
                error_msg = f"Failed to migrate message {msg.uid}: {e}"
                self.errors.append(error_msg)
                logger.error(error_msg)
            
            # Update dashboard progress every N messages, at start, at completion, or if too much time passed (heartbeat)
            current_time = time.time()
            time_since_last_log = current_time - last_log_time
            should_update = (
                idx % log_interval == 0 or 
                idx == 1 or 
                idx == total_messages or
                time_since_last_log >= heartbeat_interval
            )
            
            if should_update and self.progress_callback:
                progress_pct = (idx / total_messages * 100) if total_messages > 0 else 0
                
                # Check if this is a heartbeat (time-based) vs actual progress
                if time_since_last_log >= heartbeat_interval and idx == last_log_count:
                    # Heartbeat - still working but on same message (large email being processed)
                    message = (
                        f"Migration {dest_folder}: Still processing... ({idx}/{total_messages} processed, "
                        f"{progress_pct:.1f}%, {self.migrated_count} migrated, {self.failed_count} failed)"
                    )
                else:
                    message = (
                        f"Migration progress for {dest_folder}: {idx}/{total_messages} messages "
                        f"processed ({progress_pct:.1f}%) - {self.migrated_count} migrated, {self.failed_count} failed"
                    )
                
                # Update progress callback with detailed info
                try:
                    # Try calling with kwargs if callback supports it
                    self.progress_callback(
                        idx, total_messages, 
                        message,
                        migrated_count=self.migrated_count,
                        failed_count=self.failed_count,
                        folder=dest_folder
                    )
                except TypeError:
                    # Fallback to old signature if callback doesn't accept kwargs
                    self.progress_callback(
                        idx, total_messages, 
                        f"Migrating message {idx}/{total_messages} in {dest_folder}"
                    )
                
                last_log_time = current_time
                last_log_count = idx

        if self.progress_callback:
            try:
                # Try calling with kwargs if callback supports it
                self.progress_callback(
                    total_messages,
                    total_messages,
                    f"Migration complete for {dest_folder}: {self.migrated_count} migrated, {self.failed_count} failed",
                    migrated_count=self.migrated_count,
                    failed_count=self.failed_count,
                    folder=dest_folder
                )
            except TypeError:
                # Fallback to old signature if callback doesn't accept kwargs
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
        # List all folders from source
        if self.progress_callback:
            self.progress_callback(0, 0, "Listing folders from source mailbox...")
        
        source_folders = [f.name for f in self.source_mailbox.folder.list()]
        
        if self.progress_callback:
            folder_list = ', '.join(source_folders[:5])
            if len(source_folders) > 5:
                folder_list += f" and {len(source_folders) - 5} more"
            self.progress_callback(0, len(source_folders), f"Found {len(source_folders)} folders to migrate: {folder_list}")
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

        for folder_idx, source_folder in enumerate(source_folders, 1):
            if self.progress_callback:
                try:
                    self.progress_callback(
                        folder_idx - 1,
                        len(source_folders),
                        f"Processing folder {folder_idx}/{len(source_folders)}: {source_folder}",
                        folder=source_folder
                    )
                except TypeError:
                    # Fallback to old signature
                    self.progress_callback(
                        folder_idx - 1,
                        len(source_folders),
                        f"Processing folder {folder_idx}/{len(source_folders)}: {source_folder}"
                    )
            
            # #region agent log
            try:
                import json
                import time
                with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                    f.write(json.dumps({
                        "location": "migration.py:357",
                        "message": "Processing folder in migrate_all_folders",
                        "data": {
                            "folder_idx": folder_idx,
                            "total_folders": len(source_folders),
                            "source_folder": source_folder,
                            "all_folders": source_folders[:10]  # First 10 for debugging
                        },
                        "timestamp": time.time(),
                        "sessionId": "debug-session",
                        "runId": "current",
                        "hypothesisId": "D"
                    }) + "\n")
            except Exception:
                pass
            # #endregion agent log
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
