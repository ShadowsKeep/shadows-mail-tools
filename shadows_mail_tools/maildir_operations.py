"""Maildir backup and restore operations."""
import email
import email.utils
import logging
import os
import socket
import stat
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.platform_utils import PlatformUtils

logger = logging.getLogger(__name__)

# IMAP flag to Maildir flag mapping
IMAP_TO_MAILDIR_FLAGS = {
    "\\Seen": "S",
    "\\Answered": "R",
    "\\Flagged": "F",
    "\\Deleted": "T",
    "\\Draft": "D",
}

# Maildir to IMAP flag mapping (reverse)
MAILDIR_TO_IMAP_FLAGS = {v: k for k, v in IMAP_TO_MAILDIR_FLAGS.items()}


def _get_hostname() -> str:
    """Get hostname for Maildir filename."""
    try:
        return socket.gethostname()
    except Exception:
        return "localhost"


def _sanitize_filename_for_windows(filename: str) -> str:
    """
    Sanitize Maildir filename for Windows (replace invalid characters).
    
    Windows doesn't allow: < > : " | ? * \\
    Maildir format uses ':' which is invalid on Windows.
    We replace ':' with ';' which is valid on Windows.
    
    Args:
        filename: Original Maildir filename
        
    Returns:
        Windows-safe filename
    """
    if PlatformUtils.is_windows():
        # Replace colon with semicolon (valid on Windows, can be converted back)
        return filename.replace(":", ";")
    return filename


def _restore_filename_from_windows(filename: str) -> str:
    """
    Restore Maildir filename from Windows-safe format.
    
    Converts ';' back to ':' for proper Maildir format.
    
    Args:
        filename: Windows-safe filename
        
    Returns:
        Original Maildir filename format
    """
    if PlatformUtils.is_windows():
        # Convert semicolon back to colon
        return filename.replace(";", ":")
    return filename


def _generate_maildir_filename(flags: str = "") -> str:
    """
    Generate unique Maildir filename.

    Args:
        flags: Maildir flags string (e.g., "S" for Seen)

    Returns:
        Maildir filename in format: {timestamp}.M{microseconds}P{pid}.{hostname}:2,{flags}
        On Windows, colon is replaced with semicolon for filename compatibility
    """
    timestamp = int(time.time())
    microseconds = int((time.time() - timestamp) * 1000000)
    pid = os.getpid()
    hostname = _get_hostname()

    filename = f"{timestamp}.M{microseconds}P{pid}.{hostname}"
    if flags:
        filename += f":2,{flags}"
    
    # Sanitize for Windows if needed (replace : with ;)
    return _sanitize_filename_for_windows(filename)


def _convert_imap_flags_to_maildir(imap_flags: List[str]) -> str:
    """
    Convert IMAP flags to Maildir flag string.

    Args:
        imap_flags: List of IMAP flags (e.g., ["\\Seen", "\\Flagged"])

    Returns:
        Maildir flag string (e.g., "SF")
    """
    maildir_flags = []
    for imap_flag in imap_flags:
        if imap_flag in IMAP_TO_MAILDIR_FLAGS:
            maildir_flags.append(IMAP_TO_MAILDIR_FLAGS[imap_flag])

    return "".join(sorted(maildir_flags))


def _convert_maildir_flags_to_imap(maildir_flags: str) -> List[str]:
    """
    Convert Maildir flag string to IMAP flags.

    Args:
        maildir_flags: Maildir flag string (e.g., "SF")

    Returns:
        List of IMAP flags (e.g., ["\\Seen", "\\Flagged"])
    """
    imap_flags = []
    for flag_char in maildir_flags:
        if flag_char in MAILDIR_TO_IMAP_FLAGS:
            imap_flags.append(MAILDIR_TO_IMAP_FLAGS[flag_char])

    return imap_flags


def _folder_to_maildir_path(folder: str) -> str:
    """
    Convert IMAP folder name to Maildir++ path (dots for hierarchy).

    Args:
        folder: IMAP folder name (e.g., "INBOX.Sent")

    Returns:
        Maildir++ path (e.g., ".INBOX.Sent")
    """
    # Maildir++ uses dots for hierarchy, prefix with dot
    if not folder.startswith("."):
        return f".{folder}"
    return folder


def _maildir_path_to_folder(maildir_path: str) -> str:
    """
    Convert Maildir++ path to IMAP folder name.

    Args:
        maildir_path: Maildir++ path (e.g., ".INBOX.Sent")

    Returns:
        IMAP folder name (e.g., "INBOX.Sent")
    """
    # Remove leading dot
    if maildir_path.startswith("."):
        return maildir_path[1:]
    return maildir_path


class MaildirBackup:
    """Backup emails from IMAP to Maildir++ format."""

    def __init__(self, maildir_root: Path, incremental: bool = False):
        """
        Initialize Maildir backup.

        Args:
            maildir_root: Root directory for Maildir backup
            incremental: If True, skip existing messages (default: False)
        """
        self.maildir_root = Path(maildir_root)
        self.incremental = incremental
        self._existing_files: Set[str] = set()

    def _ensure_maildir_structure(self, folder_path: Path) -> None:
        """
        Ensure Maildir structure exists (cur/, new/, tmp/).

        Args:
            folder_path: Path to Maildir folder
        """
        for subdir in ["cur", "new", "tmp"]:
            subdir_path = folder_path / subdir
            # Use PlatformUtils for cross-platform directory creation
            mode = (
                stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR
                if not PlatformUtils.is_windows()
                else None
            )
            PlatformUtils.ensure_dir(subdir_path, mode=mode)

    def _get_existing_files(self, folder_path: Path) -> Set[str]:
        """
        Get set of existing message filenames in Maildir.

        Args:
            folder_path: Path to Maildir folder

        Returns:
            Set of existing filenames (without flags)
        """
        existing = set()
        for subdir in ["cur", "new"]:
            subdir_path = folder_path / subdir
            if subdir_path.exists():
                for file_path in subdir_path.iterdir():
                    if file_path.is_file():
                        # Remove flags from filename for comparison
                        # Handle both : (standard) and ; (Windows-safe) separators
                        filename = file_path.name
                        separator = ":" if ":" in filename else (";" if ";" in filename else None)
                        if separator:
                            filename = filename.split(separator)[0]
                        existing.add(filename)
        return existing

    def _add_metadata_headers(self, message_data: bytes, flags: List[str], internal_date: Optional[str] = None) -> bytes:
        """
        Add metadata headers to message.

        Args:
            message_data: Original message data
            flags: IMAP flags
            internal_date: Optional internal date

        Returns:
            Message data with metadata headers
        """
        try:
            # Parse existing message
            msg = email.message_from_bytes(message_data)

            # Add metadata headers
            if flags:
                msg["X-Maildir-Flags"] = ",".join(flags)
            if internal_date:
                msg["X-Maildir-Internal-Date"] = internal_date

            # Return serialized message
            return msg.as_bytes()
        except Exception as e:
            logger.warning(f"Failed to add metadata headers: {e}, using original message")
            return message_data

    def _fetch_message_with_flags(self, client: EmailClient, folder: str, msg_id: str) -> Tuple[bytes, List[str], Optional[str]]:
        """
        Fetch message with flags and internal date.

        Args:
            client: Email client
            folder: Folder name
            msg_id: Message ID

        Returns:
            Tuple of (message_data, flags, internal_date)
        """
        if not client.authenticated or not client.connection:
            return (b"", [], None)

        try:
            # Fetch message body
            status, data = client.connection.fetch(msg_id, "(RFC822)")
            if status != "OK" or not data:
                return (b"", [], None)

            message_data = b""
            if isinstance(data[0], tuple) and len(data[0]) > 1:
                message_data = data[0][1] if isinstance(data[0][1], bytes) else b""

            # Fetch flags
            flags = []
            try:
                status, flag_data = client.connection.fetch(msg_id, "(FLAGS)")
                if status == "OK" and flag_data:
                    # Parse flags from response
                    flag_str = flag_data[0].decode() if isinstance(flag_data[0], bytes) else str(flag_data[0])
                    # Extract flags (format: "1 (FLAGS (\\Seen \\Flagged))")
                    if "FLAGS" in flag_str:
                        flag_parts = flag_str.split("FLAGS")[1].strip()
                        flag_parts = flag_parts.strip("()")
                        flags = [f.strip() for f in flag_parts.split() if f.strip().startswith("\\")]
            except Exception as e:
                logger.warning(f"Failed to fetch flags for message {msg_id}: {e}")

            # Fetch internal date
            internal_date = None
            try:
                status, date_data = client.connection.fetch(msg_id, "(INTERNALDATE)")
                if status == "OK" and date_data:
                    date_str = date_data[0].decode() if isinstance(date_data[0], bytes) else str(date_data[0])
                    # Extract date (format: "1 (INTERNALDATE \"01-Jan-2024 12:00:00 +0000\")")
                    if "INTERNALDATE" in date_str:
                        date_parts = date_str.split("INTERNALDATE")[1].strip()
                        date_parts = date_parts.strip('"').strip("()")
                        internal_date = date_parts
            except Exception as e:
                logger.warning(f"Failed to fetch internal date for message {msg_id}: {e}")

            return (message_data, flags, internal_date)

        except Exception as e:
            logger.error(f"Error fetching message {msg_id}: {e}")
            return (b"", [], None)

    def export_to_maildir(
        self, client: EmailClient, folder: str, progress_callback: Optional[Callable[[int, int, str], None]] = None
    ) -> Dict[str, int]:
        """
        Export messages from IMAP folder to Maildir.

        Args:
            client: Email client connected to IMAP server
            folder: Folder name to export
            progress_callback: Optional callback (current, total, message)

        Returns:
            Dictionary with export statistics
        """
        if not client.authenticated:
            logger.error("Client not authenticated")
            return {"exported": 0, "skipped": 0, "failed": 0}

        try:
            # Validate folder name before attempting to select
            if not folder or folder == "." or len(folder.strip()) == 0:
                logger.warning(f"Skipping invalid folder name: {repr(folder)}")
                return {"exported": 0, "skipped": 0, "failed": 0}
            
            # Select folder
            status, response = client.connection.select(folder, readonly=True)
            if status != "OK":
                error_msg = response[0].decode('utf-8', errors='replace') if isinstance(response, tuple) and len(response) > 0 and isinstance(response[0], bytes) else str(response)
                logger.error(f"Failed to select folder '{folder}': {error_msg}")
                return {"exported": 0, "skipped": 0, "failed": 0}

            # Get message count
            status, data = client.connection.search(None, "ALL")
            if status != "OK":
                return {"exported": 0, "skipped": 0, "failed": 0}

            message_ids = data[0].split()
            total_messages = len(message_ids)

            if total_messages == 0:
                return {"exported": 0, "skipped": 0, "failed": 0}

            # Create Maildir structure
            maildir_path = _folder_to_maildir_path(folder)
            folder_path = self.maildir_root / maildir_path
            self._ensure_maildir_structure(folder_path)

            # Get existing files for incremental backup
            if self.incremental:
                self._existing_files = self._get_existing_files(folder_path)

            exported = 0
            skipped = 0
            failed = 0

            # Export each message
            for idx, msg_id in enumerate(message_ids, 1):
                if progress_callback:
                    progress_callback(idx, total_messages, f"Exporting message {idx}/{total_messages}")

                try:
                    # Fetch message with flags
                    message_data, flags, internal_date = self._fetch_message_with_flags(
                        client, folder, msg_id
                    )

                    if not message_data:
                        failed += 1
                        continue

                    # Add metadata headers
                    message_data = self._add_metadata_headers(message_data, flags, internal_date)

                    # Convert IMAP flags to Maildir flags
                    maildir_flags = _convert_imap_flags_to_maildir(flags)

                    # Generate filename
                    filename = _generate_maildir_filename(maildir_flags)

                    # Check if file already exists (incremental backup)
                    if self.incremental:
                        # Extract base filename (before separator) - handle both : and ; (Windows)
                        separator = ":" if ":" in filename else (";" if ";" in filename else None)
                        filename_base = filename.split(separator)[0] if separator else filename
                        if filename_base in self._existing_files:
                            skipped += 1
                            continue

                    # Atomic write: write to tmp/, then move to new/
                    tmp_file = folder_path / "tmp" / filename
                    new_file = folder_path / "new" / filename

                    try:
                        # Write to tmp/
                        tmp_file.write_bytes(message_data)
                        # Set restrictive permissions
                        # Set permissions on Unix systems only
                        if not PlatformUtils.is_windows():
                            try:
                                os.chmod(tmp_file, stat.S_IRUSR | stat.S_IWUSR)
                            except OSError:
                                pass

                        # Atomic move to new/
                        tmp_file.replace(new_file)

                        exported += 1
                        logger.debug(f"Exported message {msg_id} to {new_file}")

                    except Exception as e:
                        logger.error(f"Failed to write message {msg_id}: {e}")
                        failed += 1
                        # Clean up tmp file
                        if tmp_file.exists():
                            try:
                                tmp_file.unlink()
                            except OSError:
                                pass

                except Exception as e:
                    logger.error(f"Error exporting message {msg_id}: {e}")
                    failed += 1

            logger.info(
                f"Export complete for {folder}: {exported} exported, {skipped} skipped, {failed} failed"
            )

            return {"exported": exported, "skipped": skipped, "failed": failed}

        except Exception as e:
            logger.error(f"Error exporting folder {folder}: {e}")
            return {"exported": 0, "skipped": 0, "failed": 0}

    def export_all_folders(
        self, client: EmailClient, progress_callback: Optional[Callable[[str, int, int], None]] = None
    ) -> Dict[str, Dict[str, int]]:
        """
        Export all folders from IMAP to Maildir.

        Args:
            client: Email client connected to IMAP server
            progress_callback: Optional callback (folder, current, total)

        Returns:
            Dictionary mapping folder to export statistics
        """
        folders = client.list_folders()
        results = {}

        if not folders:
            logger.warning("No folders found to export")
            return results

        logger.info(f"Found {len(folders)} folder(s) to export")
        
        for folder_idx, folder in enumerate(folders, 1):
            try:
                if progress_callback:
                    progress_callback(folder, folder_idx - 1, len(folders))

                # Create a wrapper callback that adapts the signature
                # export_to_maildir expects: (current: int, total: int, message: str)
                # export_all_folders provides: (folder: str, current: int, total: int)
                # We need to wrap it so export_to_maildir's callback signature matches
                folder_callback = None
                if progress_callback:
                    # Capture folder name in closure
                    folder_name = folder
                    def folder_progress_wrapper(current: int, total: int, message: str):
                        """Wrapper that adapts callback signature from export_to_maildir to export_all_folders."""
                        # Call the outer callback with folder name and current/total from message progress
                        progress_callback(folder_name, current, total)
                    folder_callback = folder_progress_wrapper
                result = self.export_to_maildir(client, folder, folder_callback)
                results[folder] = result
            except Exception as e:
                logger.error(f"Error exporting folder '{folder}': {e}", exc_info=True)
                results[folder] = {"exported": 0, "skipped": 0, "failed": 0}

        return results


class MaildirRestore:
    """Restore emails from Maildir++ format to IMAP."""

    def __init__(self, maildir_root: Path):
        """
        Initialize Maildir restore.

        Args:
            maildir_root: Root directory of Maildir backup
        """
        self.maildir_root = Path(maildir_root)

    def _parse_maildir_filename(self, filename: str) -> Tuple[str, str]:
        """
        Parse Maildir filename to extract base name and flags.
        
        Handles both standard format (:) and Windows-safe format (;).

        Args:
            filename: Maildir filename (may use ; instead of : on Windows)

        Returns:
            Tuple of (base_filename, flags)
        """
        # Check for both colon (standard) and semicolon (Windows-safe)
        separator = ":" if ":" in filename else (";" if ";" in filename else None)
        
        if separator:
            parts = filename.split(separator)
            base = parts[0]
            flags_part = parts[1] if len(parts) > 1 else ""
            # Extract flags (format: "2,SF")
            if "," in flags_part:
                flags = flags_part.split(",")[1] if len(flags_part.split(",")) > 1 else ""
            else:
                flags = ""
            return (base, flags)
        return (filename, "")

    def _extract_metadata_from_message(self, message_data: bytes) -> Tuple[List[str], Optional[str]]:
        """
        Extract metadata from message headers.

        Args:
            message_data: Message data

        Returns:
            Tuple of (flags, internal_date)
        """
        flags = []
        internal_date = None

        try:
            msg = email.message_from_bytes(message_data)

            # Extract flags
            if "X-Maildir-Flags" in msg:
                flags_str = msg["X-Maildir-Flags"]
                flags = [f.strip() for f in flags_str.split(",") if f.strip()]

            # Extract internal date
            if "X-Maildir-Internal-Date" in msg:
                internal_date = msg["X-Maildir-Internal-Date"]

        except Exception as e:
            logger.warning(f"Failed to extract metadata: {e}")

        return (flags, internal_date)

    def _restore_message_flags(self, client: EmailClient, folder: str, msg_id: str, flags: List[str]) -> bool:
        """
        Restore IMAP flags for a message.

        Args:
            client: Email client
            folder: Folder name
            msg_id: Message ID
            flags: List of IMAP flags

        Returns:
            True if successful
        """
        if not flags or not client.authenticated or not client.connection:
            return True

        try:
            # Convert flags to IMAP format
            flag_str = " ".join(flags)
            status, _ = client.connection.store(msg_id, "+FLAGS", f"({flag_str})")
            return status == "OK"
        except Exception as e:
            logger.warning(f"Failed to restore flags for message {msg_id}: {e}")
            return False

    def import_from_maildir(
        self, client: EmailClient, folder: str, progress_callback: Optional[Callable[[int, int, str], None]] = None
    ) -> Dict[str, int]:
        """
        Import messages from Maildir to IMAP folder.

        Args:
            client: Email client connected to IMAP server
            folder: Folder name to import to
            progress_callback: Optional callback (current, total, message)

        Returns:
            Dictionary with import statistics
        """
        if not client.authenticated:
            logger.error("Client not authenticated")
            return {"imported": 0, "failed": 0}

        # Find Maildir folder
        maildir_path = _folder_to_maildir_path(folder)
        folder_path = self.maildir_root / maildir_path

        if not folder_path.exists():
            logger.warning(f"Maildir folder not found: {folder_path}")
            return {"imported": 0, "failed": 0}

        imported = 0
        failed = 0

        # Process messages from new/ and cur/ directories
        for subdir in ["new", "cur"]:
            subdir_path = folder_path / subdir
            if not subdir_path.exists():
                continue

            messages = list(subdir_path.iterdir())
            total_messages = len(messages)

            for idx, msg_file in enumerate(messages, 1):
                if not msg_file.is_file():
                    continue

                if progress_callback:
                    progress_callback(idx, total_messages, f"Importing message {idx}/{total_messages}")

                try:
                    # Read message
                    message_data = msg_file.read_bytes()

                    # Parse filename for flags
                    _, maildir_flags = self._parse_maildir_filename(msg_file.name)

                    # Extract metadata from headers
                    header_flags, internal_date = self._extract_metadata_from_message(message_data)

                    # Use header flags if available, otherwise use filename flags
                    if header_flags:
                        imap_flags = header_flags
                    else:
                        imap_flags = _convert_maildir_flags_to_imap(maildir_flags)

                    # Upload message to IMAP
                    if client.upload_message(folder, message_data):
                        # Get the message ID (last uploaded message)
                        # Note: This is a simplification - in practice, you'd need to
                        # track the message ID from the upload response
                        # For now, we'll use a workaround: select folder and get last message
                        try:
                            status, _ = client.connection.select(folder, readonly=False)
                            if status == "OK":
                                status, data = client.connection.search(None, "ALL")
                                if status == "OK" and data:
                                    msg_ids = data[0].split()
                                    if msg_ids:
                                        last_msg_id = msg_ids[-1]
                                        # Restore flags
                                        self._restore_message_flags(client, folder, last_msg_id, imap_flags)
                        except Exception as e:
                            logger.warning(f"Failed to restore flags: {e}")

                        imported += 1
                        logger.debug(f"Imported message from {msg_file}")

                        # Move from new/ to cur/ if it was in new/
                        if subdir == "new":
                            cur_file = folder_path / "cur" / msg_file.name
                            try:
                                msg_file.replace(cur_file)
                            except Exception as e:
                                logger.warning(f"Failed to move message to cur/: {e}")

                    else:
                        failed += 1
                        logger.error(f"Failed to upload message from {msg_file}")

                except Exception as e:
                    logger.error(f"Error importing message from {msg_file}: {e}")
                    failed += 1

        logger.info(f"Import complete for {folder}: {imported} imported, {failed} failed")
        return {"imported": imported, "failed": failed}

    def import_all_folders(
        self, client: EmailClient, progress_callback: Optional[Callable[[str, int, int], None]] = None
    ) -> Dict[str, Dict[str, int]]:
        """
        Import all folders from Maildir to IMAP.

        Args:
            client: Email client connected to IMAP server
            progress_callback: Optional callback (folder, current, total)

        Returns:
            Dictionary mapping folder to import statistics
        """
        results = {}

        # Find all Maildir folders
        for item in self.maildir_root.iterdir():
            if item.is_dir() and item.name.startswith("."):
                folder = _maildir_path_to_folder(item.name)
                if (item / "cur").exists() or (item / "new").exists():
                    if progress_callback:
                        progress_callback(folder, 0, len(list(self.maildir_root.iterdir())))

                    result = self.import_from_maildir(client, folder, progress_callback)
                    results[folder] = result

        return results
