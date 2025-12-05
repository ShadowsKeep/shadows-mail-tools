"""State manager for migration checkpoint persistence."""
import json
import logging
import os
import stat
import time
from pathlib import Path
from typing import Dict, Optional

from shadows_mail_tools.platform_utils import PlatformUtils

logger = logging.getLogger(__name__)

# Checkpoint interval (30 seconds)
CHECKPOINT_INTERVAL = 30

# Stale file cleanup threshold (30 days in seconds)
STALE_FILE_THRESHOLD = 30 * 24 * 60 * 60


class StateManager:
    """Manages migration state persistence with time-based checkpoints."""

    def __init__(
        self,
        migration_id: Optional[str] = None,
        state_dir: Optional[Path] = None,
        checkpoint_interval: int = CHECKPOINT_INTERVAL,
    ):
        """
        Initialize the state manager.

        Args:
            migration_id: Optional unique identifier for this migration session
                         (default: None, will be set when saving checkpoints)
            state_dir: Optional directory for state files (default: ~/.shadows-mail-tools/state)
            checkpoint_interval: Checkpoint interval in seconds (default: 30)
        """
        self.migration_id = migration_id or "default"
        self.state_dir = state_dir or (Path.home() / ".shadows-mail-tools" / "state")
        self.state_file = self.state_dir / f"migration_{self.migration_id}.json"
        self.tmp_file = self.state_dir / f"migration_{self.migration_id}.json.tmp"
        self.last_checkpoint_time: float = 0
        self._lock_handle: Optional[object] = None
        self.checkpoint_interval = checkpoint_interval

    def _ensure_state_dir(self) -> None:
        """Ensure state directory exists with proper permissions."""
        # Use PlatformUtils for cross-platform directory creation
        mode = stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR if not PlatformUtils.is_windows() else None
        PlatformUtils.ensure_dir(self.state_dir, mode=mode)

    def _acquire_lock(self, file_handle) -> bool:
        """
        Acquire file lock for exclusive access.

        Args:
            file_handle: File handle to lock

        Returns:
            True if lock acquired, False otherwise
        """
        return PlatformUtils.acquire_file_lock(file_handle, blocking=False)

    def _release_lock(self, file_handle) -> None:
        """
        Release file lock.

        Args:
            file_handle: File handle to unlock
        """
        PlatformUtils.release_file_lock(file_handle)

    def save_checkpoint(
        self,
        account_id: str,
        current_folder: str,
        last_message_id: str,
        migrated_count: int = 0,
        failed_count: int = 0,
    ) -> bool:
        """
        Save migration checkpoint (time-based, every 30 seconds).

        Args:
            account_id: Account identifier
            current_folder: Current folder being migrated
            last_message_id: Last processed message ID
            migrated_count: Number of messages migrated so far
            failed_count: Number of messages that failed

        Returns:
            True if checkpoint saved, False if skipped (too soon) or failed
        """
        current_time = time.time()

        # Check if enough time has passed since last checkpoint
        if current_time - self.last_checkpoint_time < self.checkpoint_interval:
            return False

        self._ensure_state_dir()

        state_data = {
            "migration_id": self.migration_id,
            "account_id": account_id,
            "current_folder": current_folder,
            "last_message_id": last_message_id,
            "migrated_count": migrated_count,
            "failed_count": failed_count,
            "timestamp": current_time,
            "checkpoint_time": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(current_time)),
        }

        # Atomic write: write to temp file first, then rename
        try:
            # Write to temporary file
            with open(self.tmp_file, "w", encoding="utf-8") as f:
                # Acquire lock
                if not self._acquire_lock(f):
                    logger.warning("Could not acquire lock for checkpoint save")
                    return False

                try:
                    json.dump(state_data, f, indent=2)
                    f.flush()
                    os.fsync(f.fileno())  # Ensure data is written to disk
                finally:
                    self._release_lock(f)

            # Atomic rename (this is atomic on most filesystems)
            self.tmp_file.replace(self.state_file)

            # Set restrictive file permissions (owner read/write only)
            try:
                os.chmod(self.state_file, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                # Permissions may not be changeable on all systems
                pass

            self.last_checkpoint_time = current_time
            logger.debug(f"Checkpoint saved: {current_folder}, last_message_id={last_message_id}")
            return True

        except (IOError, OSError, json.JSONEncodeError) as e:
            logger.error(f"Failed to save checkpoint: {e}")
            # Clean up temp file if it exists
            if self.tmp_file.exists():
                try:
                    self.tmp_file.unlink()
                except OSError:
                    pass
            return False

    def load_checkpoint(self, migration_id: Optional[str] = None) -> Optional[Dict]:
        """
        Load the last checkpoint state.

        Args:
            migration_id: Optional migration ID to load (default: use self.migration_id)

        Returns:
            Dictionary with checkpoint data, or None if no checkpoint exists
        """
        # Use provided migration_id or default
        if migration_id:
            state_file = self.state_dir / f"migration_{migration_id}.json"
        else:
            state_file = self.state_file

        if not state_file.exists():
            return None

        try:
            with open(state_file, "r", encoding="utf-8") as f:
                # Try to acquire lock (non-blocking)
                if not self._acquire_lock(f):
                    logger.warning("Could not acquire lock for checkpoint load, may be stale")
                    # Continue anyway, but log warning

                try:
                    state_data = json.load(f)
                finally:
                    self._release_lock(f)

            # Validate state data structure
            required_fields = [
                "migration_id",
                "account_id",
                "current_folder",
                "last_message_id",
                "timestamp",
            ]
            if not all(field in state_data for field in required_fields):
                logger.error("Invalid checkpoint file format")
                return None

            logger.info(
                f"Loaded checkpoint: account={state_data['account_id']}, "
                f"folder={state_data['current_folder']}, "
                f"last_message_id={state_data['last_message_id']}"
            )
            return state_data

        except (IOError, OSError, json.JSONDecodeError) as e:
            logger.error(f"Failed to load checkpoint: {e}")
            return None

    def should_checkpoint(self) -> bool:
        """
        Check if enough time has passed to trigger a checkpoint.

        Returns:
            True if checkpoint should be saved
        """
        current_time = time.time()
        return current_time - self.last_checkpoint_time >= self.checkpoint_interval

    def get_resume_info(self) -> Optional[Dict[str, str]]:
        """
        Get resume information from checkpoint.

        Returns:
            Dictionary with resume info (account_id, folder, last_message_id) or None
        """
        checkpoint = self.load_checkpoint()
        if not checkpoint:
            return None

        return {
            "account_id": checkpoint["account_id"],
            "current_folder": checkpoint["current_folder"],
            "last_message_id": checkpoint["last_message_id"],
            "migrated_count": str(checkpoint.get("migrated_count", 0)),
            "failed_count": str(checkpoint.get("failed_count", 0)),
        }

    def clear_checkpoint(self) -> None:
        """Clear the checkpoint file."""
        try:
            if self.state_file.exists():
                self.state_file.unlink()
            if self.tmp_file.exists():
                self.tmp_file.unlink()
            logger.debug("Checkpoint cleared")
        except OSError as e:
            logger.warning(f"Failed to clear checkpoint: {e}")

    def cleanup_stale_files(self, threshold_seconds: int = STALE_FILE_THRESHOLD) -> int:
        """
        Clean up stale state files older than threshold.

        Args:
            threshold_seconds: Age threshold in seconds (default: 30 days)

        Returns:
            Number of files cleaned up
        """
        if not self.state_dir.exists():
            return 0

        cleaned = 0
        current_time = time.time()

        try:
            for state_file in self.state_dir.glob("migration_*.json"):
                # Skip temp files
                if state_file.name.endswith(".tmp"):
                    continue

                try:
                    # Check file modification time
                    file_age = current_time - state_file.stat().st_mtime

                    if file_age > threshold_seconds:
                        # Try to load and validate before deleting
                        try:
                            with open(state_file, "r", encoding="utf-8") as f:
                                state_data = json.load(f)
                                # Only delete if it's actually stale
                                if "timestamp" in state_data:
                                    state_age = current_time - state_data["timestamp"]
                                    if state_age > threshold_seconds:
                                        state_file.unlink()
                                        cleaned += 1
                                        logger.debug(f"Cleaned up stale state file: {state_file.name}")
                        except (IOError, json.JSONDecodeError):
                            # If file is corrupted or unreadable, delete it
                            state_file.unlink()
                            cleaned += 1
                            logger.debug(f"Cleaned up corrupted state file: {state_file.name}")

                except OSError as e:
                    logger.warning(f"Failed to check/delete stale file {state_file}: {e}")

            # Also clean up any orphaned temp files
            for tmp_file in self.state_dir.glob("*.tmp"):
                try:
                    tmp_file.unlink()
                    cleaned += 1
                except OSError:
                    pass

        except OSError as e:
            logger.warning(f"Failed to cleanup stale files: {e}")

        if cleaned > 0:
            logger.info(f"Cleaned up {cleaned} stale state file(s)")

        return cleaned
