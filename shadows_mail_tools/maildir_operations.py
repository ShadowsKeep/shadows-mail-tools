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

from imap_tools import MailBox, MailMessage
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

    def _get_message_data_with_attachments(self, msg: MailMessage) -> bytes:
        """
        Get full message data including attachments from MailMessage.
        
        The MailMessage.obj is an EmailMessage that contains the full message
        including all attachments. Serializing it to bytes preserves everything.
        
        IMPORTANT: In Maildir format, attachments are embedded within the email message
        file itself as part of the MIME structure. They are NOT stored as separate files.
        Each message file in the Maildir (in cur/ or new/ directories) contains the
        complete email including all attachments encoded in the MIME structure.
        
        To access attachments:
        1. Parse the message file using email.message_from_bytes()
        2. Walk through the message parts to find parts with Content-Disposition: attachment
        3. Extract the payload from those parts

        Args:
            msg: MailMessage from imap-tools

        Returns:
            Full message data as bytes including attachments (complete MIME message)
        """
        try:
            # msg.obj is the EmailMessage object which contains the full message
            # including all attachments. Serializing it preserves everything.
            # This includes all MIME parts (text, html, attachments) in the proper structure.
            return msg.obj.as_bytes()
        except Exception as e:
            logger.error(f"Error serializing message: {e}")
            return b""

    def export_to_maildir(
        self, mailbox: MailBox, folder: str, progress_callback: Optional[Callable[[int, int, str], None]] = None
    ) -> Dict[str, int]:
        """
        Export messages from IMAP folder to Maildir using imap-tools.

        Args:
            mailbox: MailBox instance connected to IMAP server
            folder: Folder name to export
            progress_callback: Optional callback (current, total, message)

        Returns:
            Dictionary with export statistics
        """
        try:
            # Validate folder name
            if not folder or folder == "." or len(folder.strip()) == 0:
                logger.warning(f"Skipping invalid folder name: {repr(folder)}")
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

            # Set folder and get messages using imap-tools
            mailbox.folder.set(folder)
            
            # Fetch all messages - this includes full message with attachments
            messages = list(mailbox.fetch())
            total_messages = len(messages)

            if total_messages == 0:
                return {"exported": 0, "skipped": 0, "failed": 0}

            # Export each message
            for idx, msg in enumerate(messages, 1):
                if progress_callback:
                    progress_callback(idx, total_messages, f"Exporting message {idx}/{total_messages}")

                try:
                    # Get full message data including attachments
                    # msg.obj.as_bytes() returns the complete email message with all attachments
                    message_data = self._get_message_data_with_attachments(msg)
                    
                    if not message_data:
                        failed += 1
                        logger.warning(f"Failed to get message data for message {idx}")
                        continue
                    
                    # Verify attachments are included (log for debugging)
                    if hasattr(msg, 'attachments') and msg.attachments:
                        logger.debug(f"Message {idx} (UID: {msg.uid}) contains {len(msg.attachments)} attachment(s)")
                        for att in msg.attachments:
                            logger.debug(f"  - Attachment: {att.filename} ({len(att.payload)} bytes)")

                    # Get flags from MailMessage
                    flags = list(msg.flags) if msg.flags else []
                    
                    # Get internal date
                    internal_date = None
                    if msg.date:
                        internal_date = msg.date.strftime("%d-%b-%Y %H:%M:%S %z") if hasattr(msg.date, 'strftime') else str(msg.date)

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
                        logger.debug(f"Exported message {idx} (UID: {msg.uid}) to {new_file}")

                    except Exception as e:
                        logger.error(f"Failed to write message {idx}: {e}")
                        failed += 1
                        # Clean up tmp file
                        if tmp_file.exists():
                            try:
                                tmp_file.unlink()
                            except OSError:
                                pass

                except Exception as e:
                    logger.error(f"Error exporting message {idx}: {e}")
                    failed += 1

            logger.info(
                f"Export complete for {folder}: {exported} exported, {skipped} skipped, {failed} failed"
            )

            return {"exported": exported, "skipped": skipped, "failed": failed}

        except Exception as e:
            logger.error(f"Error exporting folder {folder}: {e}", exc_info=True)
            return {"exported": 0, "skipped": 0, "failed": 0}

    def export_all_folders(
        self, mailbox: MailBox, progress_callback: Optional[Callable[[str, int, int], None]] = None
    ) -> Dict[str, Dict[str, int]]:
        """
        Export all folders from IMAP to Maildir using imap-tools.

        Args:
            mailbox: MailBox instance connected to IMAP server
            progress_callback: Optional callback (folder, current, total)

        Returns:
            Dictionary mapping folder to export statistics
        """
        results = {}

        try:
            # List all folders using imap-tools
            folders = [f.name for f in mailbox.folder.list()]
            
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
                    result = self.export_to_maildir(mailbox, folder, folder_callback)
                    results[folder] = result
                except Exception as e:
                    logger.error(f"Error exporting folder '{folder}': {e}", exc_info=True)
                    results[folder] = {"exported": 0, "skipped": 0, "failed": 0}

        except Exception as e:
            logger.error(f"Error listing folders: {e}", exc_info=True)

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

    def _restore_message_flags(self, mailbox: MailBox, folder: str, uid: str, flags: List[str]) -> bool:
        """
        Restore IMAP flags for a message.

        Args:
            mailbox: MailBox instance
            folder: Folder name
            uid: Message UID
            flags: List of IMAP flags

        Returns:
            True if successful
        """
        if not flags:
            return True

        try:
            mailbox.folder.set(folder)
            # Convert flags list to set format expected by imap-tools
            flags_set = set(flags)
            # Use flag method to set flags
            mailbox.flag([uid], flags_set, True)  # True = add flags
            return True
        except Exception as e:
            logger.warning(f"Failed to restore flags for message {uid}: {e}")
            return False

    def import_from_maildir(
        self, mailbox: MailBox, folder: str, progress_callback: Optional[Callable[[int, int, str], None]] = None
    ) -> Dict[str, int]:
        """
        Import messages from Maildir to IMAP folder using imap-tools.

        Args:
            mailbox: MailBox instance connected to IMAP server
            folder: Folder name to import to
            progress_callback: Optional callback (current, total, message)

        Returns:
            Dictionary with import statistics
        """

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

                    # Upload message to IMAP using imap-tools
                    try:
                        mailbox.folder.set(folder)
                        # Convert flags list to set format
                        flags_set = set(imap_flags) if imap_flags else set()
                        # Append message with flags
                        mailbox.append(message_data, folder=folder, flag_set=flags_set)
                        
                        imported += 1
                        logger.debug(f"Imported message from {msg_file}")

                        # Move from new/ to cur/ if it was in new/
                        if subdir == "new":
                            cur_file = folder_path / "cur" / msg_file.name
                            try:
                                msg_file.replace(cur_file)
                            except Exception as e:
                                logger.warning(f"Failed to move message to cur/: {e}")

                    except Exception as upload_error:
                        failed += 1
                        logger.error(f"Failed to upload message from {msg_file}: {upload_error}")

                except Exception as e:
                    logger.error(f"Error importing message from {msg_file}: {e}")
                    failed += 1

        logger.info(f"Import complete for {folder}: {imported} imported, {failed} failed")
        return {"imported": imported, "failed": failed}

    def import_all_folders(
        self, mailbox: MailBox, progress_callback: Optional[Callable[[str, int, int], None]] = None
    ) -> Dict[str, Dict[str, int]]:
        """
        Import all folders from Maildir to IMAP using imap-tools.

        Args:
            mailbox: MailBox instance connected to IMAP server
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

                    result = self.import_from_maildir(mailbox, folder, progress_callback)
                    results[folder] = result

        return results
