"""Email migration logic."""
import logging
import time
from typing import Callable, Dict, List, Optional, Union, Tuple

from imap_tools import MailBox
from shadows_mail_tools.folder_mapping import FolderMapping
from shadows_mail_tools.imap_utils import create_mailbox

logger = logging.getLogger(__name__)


class EmailMigration:
    """Handles email migration between source and destination servers."""

    def __init__(
        self,
        source_mailbox: MailBox,
        dest_mailbox: MailBox,
        progress_callback: Optional[Callable] = None,
        source_credentials: Optional[Tuple[str, str, str, int, bool]] = None,
        dest_credentials: Optional[Tuple[str, str, str, int, bool]] = None,
    ):
        """Initialize email migration.

        Args:
            source_mailbox: Source MailBox instance (already logged in)
            dest_mailbox: Destination MailBox instance (already logged in)
            progress_callback: Optional callback for progress updates.
                              Signature: (current: int, total: int, message: str, 
                                         migrated_count: int, failed_count: int, folder: str)
                              All args after message are optional keyword arguments.
            source_credentials: Optional tuple (host, username, password, port, use_ssl) for reconnection
            dest_credentials: Optional tuple (host, username, password, port, use_ssl) for reconnection
        """
        self.source_mailbox = source_mailbox
        self.dest_mailbox = dest_mailbox
        self.progress_callback = progress_callback
        self.migrated_count = 0
        self.failed_count = 0
        self.errors: List[str] = []
        self.source_credentials = source_credentials
        self.dest_credentials = dest_credentials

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
        
    def _is_connection_error(self, error: Exception) -> bool:
        """Check if error indicates connection closure.
        
        Args:
            error: Exception to check
            
        Returns:
            True if error indicates connection closure
        """
        error_str = str(error).upper()
        error_type = type(error).__name__.upper()
        error_repr = repr(error).upper()
        
        # Check for TLS/SSL connection closure
        if "TLS/SSL" in error_str or "SSL" in error_str:
            if "CLOSED" in error_str or "EOF" in error_str or "SHUTDOWN" in error_str:
                return True
        
        # Check for server shutdown (case-insensitive, check both error string and repr)
        if "SHUTTING DOWN" in error_str or "SHUTTING DOWN" in error_repr:
            return True
        
        # Check for connection errors
        if "CONNECTION" in error_str and ("CLOSED" in error_str or "RESET" in error_str or "EOF" in error_str):
            return True
        
        # Check for IMAP abort errors that indicate connection issues
        # Handle both "IMAP4.abort" and "IMAP4.ABORT" formats
        if "IMAP4" in error_type and "ABORT" in error_type:
            # If it's an IMAP abort, check if it's a connection-related abort
            if "SHUTTING DOWN" in error_str or "CLOSED" in error_str or "EOF" in error_str:
                return True
            # Also check for "command: SELECT => Server shutting down" pattern
            if "COMMAND:" in error_str and "SELECT" in error_str and "SHUTTING" in error_str:
                return True
        
        # Check for abort in error string (for cases where error_type might not be available)
        if "ABORT" in error_str:
            if "SHUTTING DOWN" in error_str or "CLOSED" in error_str:
                return True
        
        return False
    
    def _reconnect_mailbox(self, mailbox: MailBox, credentials: Optional[Tuple[str, str, str, int, bool]], is_source: bool) -> Optional[MailBox]:
        """Reconnect a MailBox after connection closure.
        
        Args:
            mailbox: The MailBox to reconnect
            credentials: Tuple (host, username, password, port, use_ssl) for reconnection
            is_source: True if reconnecting source mailbox, False for destination
            
        Returns:
            New MailBox instance if reconnection successful, None otherwise
        """
        if not credentials:
            logger.warning(f"Cannot reconnect {'source' if is_source else 'destination'} mailbox: no credentials stored")
            return None
        
        host, username, password, port, use_ssl = credentials
        
        try:
            # Close old connection gracefully
            try:
                mailbox.logout()
            except Exception:
                pass  # Ignore errors during logout
            
            # Create new MailBox
            new_mailbox = create_mailbox(host, port, use_ssl)
            
            # Login
            new_mailbox.login(username, password)
            
            logger.info(f"Successfully reconnected {'source' if is_source else 'destination'} mailbox for {username}")
            return new_mailbox
        except Exception as e:
            logger.error(f"Failed to reconnect {'source' if is_source else 'destination'} mailbox: {e}")
            return None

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
        
        # #region agent log
        try:
            import json
            import time
            with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                f.write(json.dumps({
                    "location": "migration.py:68",
                    "message": "Before source_mailbox.folder.set",
                    "data": {
                        "source_folder": source_folder,
                        "has_client": hasattr(self.source_mailbox, 'client'),
                        "client_state": str(self.source_mailbox.client.state) if hasattr(self.source_mailbox, 'client') and hasattr(self.source_mailbox.client, 'state') else "unknown"
                    },
                    "timestamp": time.time(),
                    "sessionId": "debug-session",
                    "runId": "current",
                    "hypothesisId": "A"
                }) + "\n")
        except Exception:
            pass
        # #endregion agent log
        
        # Retry folder.set with reconnection on connection errors
        max_retries = 2
        for retry_attempt in range(max_retries + 1):
            try:
                self.source_mailbox.folder.set(source_folder)
                break  # Success
            except Exception as folder_error:
                if self._is_connection_error(folder_error) and retry_attempt < max_retries:
                    logger.warning(f"Connection error during source folder.set, attempting reconnect (attempt {retry_attempt + 1}/{max_retries + 1}): {folder_error}")
                    # Try to reconnect
                    new_mailbox = self._reconnect_mailbox(self.source_mailbox, self.source_credentials, is_source=True)
                    if new_mailbox:
                        self.source_mailbox = new_mailbox
                        time.sleep(0.5)  # Brief delay before retry
                        continue
                # If not a connection error or reconnection failed, re-raise
                raise
        
        # #region agent log
        try:
            import json
            import time
            with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                f.write(json.dumps({
                    "location": "migration.py:68",
                    "message": "After source_mailbox.folder.set",
                    "data": {
                        "source_folder": source_folder,
                        "success": True
                    },
                    "timestamp": time.time(),
                    "sessionId": "debug-session",
                    "runId": "current",
                    "hypothesisId": "A"
                }) + "\n")
        except Exception:
            pass
        # #endregion agent log
        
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
        
        # Iterate through fetch generator to show progress with retry and reconnection
        fetch_retry_count = 0
        max_fetch_retries = 2
        while fetch_count < total_messages and fetch_retry_count <= max_fetch_retries:
            try:
                for msg in self.source_mailbox.fetch():
                    messages.append(msg)
                    fetch_count += 1
                    fetch_retry_count = 0  # Reset retry count on successful fetch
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
                
                # If we've fetched all messages, break out of retry loop
                break
            except Exception as fetch_error:
                if self._is_connection_error(fetch_error) and fetch_retry_count < max_fetch_retries:
                    fetch_retry_count += 1
                    logger.warning(f"Connection error during fetch, attempting reconnect (attempt {fetch_retry_count}/{max_fetch_retries + 1}): {fetch_error}")
                    # Try to reconnect
                    new_mailbox = self._reconnect_mailbox(self.source_mailbox, self.source_credentials, is_source=True)
                    if new_mailbox:
                        self.source_mailbox = new_mailbox
                        # Re-select folder after reconnection
                        try:
                            self.source_mailbox.folder.set(source_folder)
                        except Exception as folder_error:
                            logger.error(f"Failed to set folder after reconnection: {folder_error}")
                            break  # Can't continue without folder selection
                        time.sleep(0.5)  # Brief delay before retry
                        continue
                # If not a connection error or reconnection failed, log and break
                logger.error(f"Error during message fetch: {fetch_error}")
                break  # Continue with whatever we've fetched so far
        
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
                # #region agent log
                try:
                    import json
                    import time
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "migration.py:197",
                            "message": "Before processing message",
                            "data": {
                                "message_idx": idx,
                                "message_uid": msg.uid,
                                "total_messages": len(messages),
                                "has_dest_client": hasattr(self.dest_mailbox, 'client'),
                                "dest_client_state": str(self.dest_mailbox.client.state) if hasattr(self.dest_mailbox, 'client') and hasattr(self.dest_mailbox.client, 'state') else "unknown",
                                "has_source_client": hasattr(self.source_mailbox, 'client'),
                                "source_client_state": str(self.source_mailbox.client.state) if hasattr(self.source_mailbox, 'client') and hasattr(self.source_mailbox.client, 'state') else "unknown"
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "B"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
                
                # Get full message data including attachments
                message_data = msg.obj.as_bytes()
                
                # #region agent log
                try:
                    import json
                    import time
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "migration.py:202",
                            "message": "After getting message data",
                            "data": {
                                "message_idx": idx,
                                "message_uid": msg.uid,
                                "message_size_bytes": len(message_data)
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "B"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
                
                # Set destination folder (should already exist from pre-check, but try anyway)
                try:
                    # #region agent log
                    try:
                        import json
                        import time
                        with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                            f.write(json.dumps({
                                "location": "migration.py:206",
                                "message": "Before dest_mailbox.folder.set",
                                "data": {
                                    "message_idx": idx,
                                    "dest_folder": dest_folder,
                                    "has_client": hasattr(self.dest_mailbox, 'client'),
                                    "client_state": str(self.dest_mailbox.client.state) if hasattr(self.dest_mailbox, 'client') and hasattr(self.dest_mailbox.client, 'state') else "unknown"
                                },
                                "timestamp": time.time(),
                                "sessionId": "debug-session",
                                "runId": "current",
                                "hypothesisId": "C"
                            }) + "\n")
                    except Exception:
                        pass
                    # #endregion agent log
                    
                    # Retry folder.set with reconnection on connection errors
                    max_retries = 2
                    for retry_attempt in range(max_retries + 1):
                        try:
                            self.dest_mailbox.folder.set(dest_folder)
                            break  # Success
                        except Exception as folder_error:
                            if self._is_connection_error(folder_error) and retry_attempt < max_retries:
                                logger.warning(f"Connection error during folder.set, attempting reconnect (attempt {retry_attempt + 1}/{max_retries + 1}): {folder_error}")
                                # Try to reconnect
                                new_mailbox = self._reconnect_mailbox(self.dest_mailbox, self.dest_credentials, is_source=False)
                                if new_mailbox:
                                    self.dest_mailbox = new_mailbox
                                    time.sleep(0.5)  # Brief delay before retry
                                    continue
                            # If not a connection error or reconnection failed, re-raise
                            raise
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
                
                # #region agent log
                try:
                    import json
                    import time
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "migration.py:236",
                            "message": "Before dest_mailbox.append",
                            "data": {
                                "message_idx": idx,
                                "message_uid": msg.uid,
                                "dest_folder": dest_folder,
                                "has_client": hasattr(self.dest_mailbox, 'client'),
                                "client_state": str(self.dest_mailbox.client.state) if hasattr(self.dest_mailbox, 'client') and hasattr(self.dest_mailbox.client, 'state') else "unknown"
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "D"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
                
                # Append message to destination with retry and reconnection
                max_retries = 2
                append_success = False
                for retry_attempt in range(max_retries + 1):
                    try:
                        self.dest_mailbox.append(
                            message_data, 
                            folder=dest_folder, 
                            flag_set=filtered_flags if filtered_flags else None
                        )
                        append_success = True
                        break  # Success
                    except Exception as append_error:
                        if self._is_connection_error(append_error) and retry_attempt < max_retries:
                            logger.warning(f"Connection error during append, attempting reconnect (attempt {retry_attempt + 1}/{max_retries + 1}): {append_error}")
                            # Try to reconnect
                            new_mailbox = self._reconnect_mailbox(self.dest_mailbox, self.dest_credentials, is_source=False)
                            if new_mailbox:
                                self.dest_mailbox = new_mailbox
                                # Re-select folder after reconnection
                                try:
                                    self.dest_mailbox.folder.set(dest_folder)
                                except Exception as folder_error:
                                    logger.error(f"Failed to set folder after reconnection: {folder_error}")
                                    raise
                                time.sleep(0.5)  # Brief delay before retry
                                continue
                        # If not a connection error or reconnection failed, re-raise
                        raise
                
                if not append_success:
                    raise Exception("Failed to append message after reconnection attempts")
                
                # #region agent log
                try:
                    import json
                    import time
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "migration.py:242",
                            "message": "After dest_mailbox.append (success)",
                            "data": {
                                "message_idx": idx,
                                "message_uid": msg.uid,
                                "migrated_count": self.migrated_count + 1
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "D"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
                
                self.migrated_count += 1
            except Exception as e:
                # #region agent log
                try:
                    import json
                    import time
                    error_str = str(e)
                    error_type = type(e).__name__
                    is_ssl_error = "TLS/SSL" in error_str or "EOF" in error_str or "SSL" in error_str
                    is_server_shutdown = "Server shutting down" in error_str or "shutting down" in error_str.lower()
                    with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                        f.write(json.dumps({
                            "location": "migration.py:243",
                            "message": "Exception during message migration",
                            "data": {
                                "message_idx": idx,
                                "message_uid": msg.uid if 'msg' in locals() else "unknown",
                                "error_type": error_type,
                                "error_message": error_str[:500],
                                "is_ssl_error": is_ssl_error,
                                "is_server_shutdown": is_server_shutdown,
                                "has_dest_client": hasattr(self.dest_mailbox, 'client'),
                                "dest_client_state": str(self.dest_mailbox.client.state) if hasattr(self.dest_mailbox, 'client') and hasattr(self.dest_mailbox.client, 'state') else "unknown",
                                "has_source_client": hasattr(self.source_mailbox, 'client'),
                                "source_client_state": str(self.source_mailbox.client.state) if hasattr(self.source_mailbox, 'client') and hasattr(self.source_mailbox.client, 'state') else "unknown"
                            },
                            "timestamp": time.time(),
                            "sessionId": "debug-session",
                            "runId": "current",
                            "hypothesisId": "E"
                        }) + "\n")
                except Exception:
                    pass
                # #endregion agent log
                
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
        # List all folders from source with retry and reconnection
        if self.progress_callback:
            self.progress_callback(0, 0, "Listing folders from source mailbox...")
        
        max_retries = 2
        source_folders = []
        for retry_attempt in range(max_retries + 1):
            try:
                source_folders = [f.name for f in self.source_mailbox.folder.list()]
                break  # Success
            except Exception as list_error:
                if self._is_connection_error(list_error) and retry_attempt < max_retries:
                    logger.warning(f"Connection error during folder.list, attempting reconnect (attempt {retry_attempt + 1}/{max_retries + 1}): {list_error}")
                    # Try to reconnect
                    new_mailbox = self._reconnect_mailbox(self.source_mailbox, self.source_credentials, is_source=True)
                    if new_mailbox:
                        self.source_mailbox = new_mailbox
                        time.sleep(0.5)  # Brief delay before retry
                        continue
                # If not a connection error or reconnection failed, re-raise
                raise
        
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

            # #region agent log
            try:
                import json
                import time
                with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                    f.write(json.dumps({
                        "location": "migration.py:404",
                        "message": "Before migrate_folder call",
                        "data": {
                            "source_folder": source_folder,
                            "dest_folder": dest_folder,
                            "has_source_client": hasattr(self.source_mailbox, 'client'),
                            "source_client_state": str(self.source_mailbox.client.state) if hasattr(self.source_mailbox, 'client') and hasattr(self.source_mailbox.client, 'state') else "unknown",
                            "has_dest_client": hasattr(self.dest_mailbox, 'client'),
                            "dest_client_state": str(self.dest_mailbox.client.state) if hasattr(self.dest_mailbox, 'client') and hasattr(self.dest_mailbox.client, 'state') else "unknown"
                        },
                        "timestamp": time.time(),
                        "sessionId": "debug-session",
                        "runId": "current",
                        "hypothesisId": "F"
                    }) + "\n")
            except Exception:
                pass
            # #endregion agent log
            
            # Wrap migrate_folder call with retry and reconnection for connection errors
            max_folder_retries = 2
            result = None
            for folder_retry_attempt in range(max_folder_retries + 1):
                try:
                    result = self.migrate_folder(source_folder, dest_folder)
                    break  # Success
                except Exception as folder_error:
                    if self._is_connection_error(folder_error) and folder_retry_attempt < max_folder_retries:
                        logger.warning(f"Connection error during migrate_folder for {source_folder}, attempting reconnect (attempt {folder_retry_attempt + 1}/{max_folder_retries + 1}): {folder_error}")
                        # Try to reconnect both mailboxes
                        if self.source_credentials:
                            new_source = self._reconnect_mailbox(self.source_mailbox, self.source_credentials, is_source=True)
                            if new_source:
                                self.source_mailbox = new_source
                        if self.dest_credentials:
                            new_dest = self._reconnect_mailbox(self.dest_mailbox, self.dest_credentials, is_source=False)
                            if new_dest:
                                self.dest_mailbox = new_dest
                        time.sleep(0.5)  # Brief delay before retry
                        continue
                    # If not a connection error or reconnection failed, re-raise
                    raise
            
            # #region agent log
            try:
                import json
                import time
                with open('/root/shadows-mail-tools/.cursor/debug.log', 'a') as f:
                    f.write(json.dumps({
                        "location": "migration.py:404",
                        "message": "After migrate_folder call",
                        "data": {
                            "source_folder": source_folder,
                            "dest_folder": dest_folder,
                            "migrated": result.get("migrated", 0),
                            "failed": result.get("failed", 0),
                            "total": result.get("total", 0)
                        },
                        "timestamp": time.time(),
                        "sessionId": "debug-session",
                        "runId": "current",
                        "hypothesisId": "F"
                    }) + "\n")
            except Exception:
                pass
            # #endregion agent log
            
            if result:
                total_migrated += result["migrated"]
                total_failed += result["failed"]
                all_errors.extend(result["errors"])
            else:
                # If all retries failed, add error
                all_errors.append(f"Failed to migrate folder {source_folder} after reconnection attempts")
                total_failed += 1

        return {
            "folders": len(source_folders),
            "total_messages": total_migrated + total_failed,
            "migrated": total_migrated,
            "failed": total_failed,
            "errors": all_errors,
        }
