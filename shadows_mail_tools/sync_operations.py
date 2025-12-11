"""Synchronization operations for email accounts."""
import email
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional, Set, Tuple

from imap_tools import MailBox
from shadows_mail_tools.state_manager import StateManager

logger = logging.getLogger(__name__)


class SyncStrategy(Enum):
    """Synchronization strategy types."""

    ONE_WAY = "one_way"  # Source → Destination only
    INCREMENTAL = "incremental"  # Only new messages since last sync


@dataclass
class SyncState:
    """Sync state for a folder."""

    folder: str
    last_sync_timestamp: float
    last_uid_synced: Optional[str] = None
    synced_uids: Set[str] = field(default_factory=set)
    synced_message_ids: Set[str] = field(default_factory=set)


def _extract_message_id(message_data: bytes) -> Optional[str]:
    """
    Extract Message-ID header from message.

    Args:
        message_data: Raw message data

    Returns:
        Message-ID string or None
    """
    try:
        msg = email.message_from_bytes(message_data)
        message_id = msg.get("Message-ID", "").strip()
        return message_id if message_id else None
    except Exception as e:
        logger.warning(f"Failed to extract Message-ID: {e}")
        return None


def _fetch_uids(mailbox: MailBox, folder: str) -> List[str]:
    """
    Fetch UIDs for all messages in folder.

    Args:
        mailbox: MailBox instance
        folder: Folder name

    Returns:
        List of UID strings
    """
    try:
        mailbox.folder.set(folder)
        uids = mailbox.uids()
        return [str(uid) for uid in uids]
    except Exception as e:
        logger.error(f"Error fetching UIDs for {folder}: {e}")
        return []


def _fetch_message_by_uid(mailbox: MailBox, folder: str, uid: str) -> Optional[bytes]:
    """
    Fetch message data by UID.

    Args:
        mailbox: MailBox instance
        folder: Folder name
        uid: Message UID

    Returns:
        Message data bytes or None
    """
    try:
        mailbox.folder.set(folder)
        # Fetch message by UID using imap-tools
        # Fetch messages and find the one with matching UID
        messages = list(mailbox.fetch())
        for msg in messages:
            if str(msg.uid) == str(uid):
                return msg.obj.as_bytes()
        return None
    except Exception as e:
        logger.error(f"Error fetching message UID {uid}: {e}")
        return None


class SyncOperation:
    """Synchronizes email accounts with configurable strategies."""

    def __init__(
        self,
        source_mailbox: MailBox,
        dest_mailbox: MailBox,
        strategy: SyncStrategy = SyncStrategy.ONE_WAY,
        state_manager: Optional[StateManager] = None,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
    ):
        """
        Initialize sync operation.

        Args:
            source_mailbox: Source MailBox instance (already logged in)
            dest_mailbox: Destination MailBox instance (already logged in)
            strategy: Sync strategy (default: ONE_WAY)
            state_manager: Optional state manager for sync state persistence
            progress_callback: Optional callback for progress updates
        """
        self.source_mailbox = source_mailbox
        self.dest_mailbox = dest_mailbox
        self.strategy = strategy
        self.state_manager = state_manager
        self.progress_callback = progress_callback
        self.sync_states: Dict[str, SyncState] = {}

    def _load_sync_state(self, folder: str) -> SyncState:
        """
        Load sync state for folder from StateManager or create new.

        Args:
            folder: Folder name

        Returns:
            SyncState object
        """
        if folder in self.sync_states:
            return self.sync_states[folder]

        # Try to load from state manager
        if self.state_manager:
            checkpoint = self.state_manager.load_checkpoint()
            if checkpoint and checkpoint.get("current_folder") == folder:
                # Extract sync state from checkpoint
                last_sync = checkpoint.get("timestamp", 0)
                last_uid = checkpoint.get("last_message_id")  # Reuse last_message_id field
                state = SyncState(
                    folder=folder,
                    last_sync_timestamp=last_sync,
                    last_uid_synced=last_uid,
                )
                self.sync_states[folder] = state
                return state

        # Create new state
        state = SyncState(folder=folder, last_sync_timestamp=0)
        self.sync_states[folder] = state
        return state

    def _save_sync_state(self, folder: str, state: SyncState) -> None:
        """
        Save sync state to StateManager.

        Args:
            folder: Folder name
            state: SyncState to save
        """
        if self.state_manager:
            try:
                self.state_manager.save_checkpoint(
                    account_id=f"sync_{folder}",
                    current_folder=folder,
                    last_message_id=state.last_uid_synced or "",
                    migrated_count=len(state.synced_uids),
                    failed_count=0,
                )
            except Exception as e:
                logger.warning(f"Failed to save sync state for {folder}: {e}")

    def _get_new_uids(
        self, source_uids: List[str], sync_state: SyncState
    ) -> List[str]:
        """
        Get list of new UIDs that haven't been synced.

        Args:
            source_uids: All UIDs from source
            sync_state: Current sync state

        Returns:
            List of new UIDs to sync
        """
        if self.strategy == SyncStrategy.ONE_WAY:
            # One-way: sync all messages not yet synced
            return [uid for uid in source_uids if uid not in sync_state.synced_uids]
        elif self.strategy == SyncStrategy.INCREMENTAL:
            # Incremental: only sync UIDs after last_synced_uid
            if sync_state.last_uid_synced:
                try:
                    last_uid_num = int(sync_state.last_uid_synced)
                    new_uids = []
                    for uid in source_uids:
                        try:
                            uid_num = int(uid)
                            if uid_num > last_uid_num:
                                new_uids.append(uid)
                        except ValueError:
                            # If UID is not numeric, include it
                            new_uids.append(uid)
                    return new_uids
                except ValueError:
                    # If last_uid_synced is not numeric, sync all
                    return [uid for uid in source_uids if uid not in sync_state.synced_uids]
            else:
                # No previous sync, sync all
                return source_uids

        return []

    def _is_duplicate(
        self, message_data: bytes, sync_state: SyncState
    ) -> bool:
        """
        Check if message is a duplicate based on Message-ID.

        Args:
            message_data: Message data
            sync_state: Sync state

        Returns:
            True if duplicate
        """
        message_id = _extract_message_id(message_data)
        if message_id:
            return message_id in sync_state.synced_message_ids
        return False

    def sync_folder(
        self, source_folder: str, dest_folder: Optional[str] = None
    ) -> Dict[str, int]:
        """
        Synchronize a single folder.

        Args:
            source_folder: Source folder name
            dest_folder: Destination folder name (default: same as source)

        Returns:
            Dictionary with sync statistics
        """
        if dest_folder is None:
            dest_folder = source_folder

        logger.info(f"Syncing folder: {source_folder} → {dest_folder} (strategy: {self.strategy.value})")

        # Load sync state
        sync_state = self._load_sync_state(source_folder)

        # Get source UIDs
        source_uids = _fetch_uids(self.source_mailbox, source_folder)
        if not source_uids:
            logger.info(f"No messages in source folder {source_folder}")
            return {"synced": 0, "skipped": 0, "failed": 0}

        # Get new UIDs to sync
        new_uids = self._get_new_uids(source_uids, sync_state)

        if not new_uids:
            logger.info(f"No new messages to sync in {source_folder}")
            return {"synced": 0, "skipped": len(source_uids), "failed": 0}

        logger.info(f"Found {len(new_uids)} new messages to sync in {source_folder}")

        synced = 0
        skipped = 0
        failed = 0

        # Sync each new message
        for idx, uid in enumerate(new_uids, 1):
            if self.progress_callback:
                self.progress_callback(
                    idx, len(new_uids), f"Syncing message {idx}/{len(new_uids)}"
                )

            try:
                # Fetch message by UID
                message_data = _fetch_message_by_uid(self.source_mailbox, source_folder, uid)

                if not message_data:
                    failed += 1
                    logger.warning(f"Failed to fetch message UID {uid}")
                    continue

                # Check for duplicate by Message-ID
                if self._is_duplicate(message_data, sync_state):
                    skipped += 1
                    logger.debug(f"Skipping duplicate message UID {uid}")
                    continue

                # Upload to destination using imap-tools
                try:
                    # Get flags from source message if available
                    self.source_mailbox.folder.set(source_folder)
                    source_messages = list(self.source_mailbox.fetch())
                    flags = set()
                    for msg in source_messages:
                        if str(msg.uid) == str(uid):
                            flags = msg.flags
                            break
                    
                    # Filter out system flags that can't be set (like \RECENT)
                    settable_flags = {"\\Seen", "\\Answered", "\\Flagged", "\\Deleted", "\\Draft"}
                    flags_set = set(flags) if flags else set()
                    filtered_flags = {flag for flag in flags_set if flag in settable_flags}
                    
                    # Append to destination
                    self.dest_mailbox.folder.set(dest_folder)
                    self.dest_mailbox.append(
                        message_data, 
                        folder=dest_folder, 
                        flag_set=filtered_flags if filtered_flags else None
                    )
                    # Update sync state
                    sync_state.synced_uids.add(uid)
                    message_id = _extract_message_id(message_data)
                    if message_id:
                        sync_state.synced_message_ids.add(message_id)

                    # Update last synced UID
                    try:
                        uid_num = int(uid)
                        if sync_state.last_uid_synced is None:
                            sync_state.last_uid_synced = uid
                        else:
                            try:
                                last_num = int(sync_state.last_uid_synced)
                                if uid_num > last_num:
                                    sync_state.last_uid_synced = uid
                            except ValueError:
                                sync_state.last_uid_synced = uid
                    except ValueError:
                        # Non-numeric UID, just store it
                        sync_state.last_uid_synced = uid

                    synced += 1
                    logger.debug(f"Synced message UID {uid}")
                except Exception as upload_error:
                    failed += 1
                    logger.error(f"Failed to upload message UID {uid}: {upload_error}")

            except Exception as e:
                logger.error(f"Error syncing message UID {uid}: {e}")
                failed += 1

        # Update sync timestamp
        sync_state.last_sync_timestamp = time.time()

        # Save sync state
        self._save_sync_state(source_folder, sync_state)

        logger.info(
            f"Sync complete for {source_folder}: {synced} synced, {skipped} skipped, {failed} failed"
        )

        return {"synced": synced, "skipped": skipped, "failed": failed}

    def sync_all_folders(
        self, folder_mapping: Optional[Dict[str, str]] = None
    ) -> Dict[str, Dict[str, int]]:
        """
        Synchronize all folders.

        Args:
            folder_mapping: Optional dict mapping source folder names to dest folder names

        Returns:
            Dictionary mapping folder to sync statistics
        """
        # List all folders from source
        source_folders = [f.name for f in self.source_mailbox.folder.list()]
        if not source_folders:
            logger.warning("No folders found in source")
            return {}

        results = {}

        for source_folder in source_folders:
            dest_folder = (
                folder_mapping.get(source_folder, source_folder)
                if folder_mapping
                else source_folder
            )

            if self.progress_callback:
                self.progress_callback(
                    0, len(source_folders), f"Syncing folder: {source_folder}"
                )

            result = self.sync_folder(source_folder, dest_folder)
            results[source_folder] = result

        return results
