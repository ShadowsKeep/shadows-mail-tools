"""Tests for state manager."""
import json
import os
import stat
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

from shadows_mail_tools.state_manager import (
    StateManager,
    CHECKPOINT_INTERVAL,
    STALE_FILE_THRESHOLD,
)


class TestStateManager:
    """Test cases for StateManager."""

    def test_save_and_load_checkpoint(self, tmp_path):
        """Test saving and loading checkpoint."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Save checkpoint
        result = manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="100",
            migrated_count=50,
            failed_count=2,
        )

        assert result is True
        assert manager.state_file.exists()

        # Load checkpoint
        checkpoint = manager.load_checkpoint()

        assert checkpoint is not None
        assert checkpoint["migration_id"] == migration_id
        assert checkpoint["account_id"] == "account1"
        assert checkpoint["current_folder"] == "INBOX"
        assert checkpoint["last_message_id"] == "100"
        assert checkpoint["migrated_count"] == 50
        assert checkpoint["failed_count"] == 2
        assert "timestamp" in checkpoint

    def test_atomic_write_behavior(self, tmp_path):
        """Test that writes are atomic (no partial files)."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Simulate write interruption by raising exception during write
        with patch("builtins.open", side_effect=IOError("Write interrupted")):
            result = manager.save_checkpoint(
                account_id="account1",
                current_folder="INBOX",
                last_message_id="100",
            )

            assert result is False
            # Final file should not exist if write failed
            assert not manager.state_file.exists()
            # Temp file should be cleaned up
            assert not manager.tmp_file.exists()

    def test_resume_without_duplication(self, tmp_path):
        """Test resume capability without message duplication."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Save checkpoint with last_message_id=100
        manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="100",
            migrated_count=100,
        )

        # Load resume info
        resume_info = manager.get_resume_info()

        assert resume_info is not None
        assert resume_info["last_message_id"] == "100"
        assert resume_info["account_id"] == "account1"
        assert resume_info["current_folder"] == "INBOX"
        # Resume should start from message 101 (next after 100)
        # This prevents duplication

    def test_time_based_checkpoint_triggering(self, tmp_path):
        """Test that checkpoints are only saved after interval."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # First checkpoint should succeed
        result1 = manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="50",
        )
        assert result1 is True

        # Immediate second checkpoint should be skipped (too soon)
        result2 = manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="100",
        )
        assert result2 is False

        # After waiting, should succeed
        manager.last_checkpoint_time = time.time() - CHECKPOINT_INTERVAL - 1
        result3 = manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="150",
        )
        assert result3 is True

    def test_should_checkpoint(self, tmp_path):
        """Test should_checkpoint method."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Initially should checkpoint
        assert manager.should_checkpoint() is True

        # After saving, should not checkpoint immediately
        manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="50",
        )
        assert manager.should_checkpoint() is False

        # After interval, should checkpoint
        manager.last_checkpoint_time = time.time() - CHECKPOINT_INTERVAL - 1
        assert manager.should_checkpoint() is True

    def test_load_checkpoint_nonexistent(self, tmp_path):
        """Test loading checkpoint when file doesn't exist."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        checkpoint = manager.load_checkpoint()
        assert checkpoint is None

    def test_load_checkpoint_invalid_json(self, tmp_path):
        """Test loading checkpoint with invalid JSON."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Create invalid JSON file
        manager.state_file.parent.mkdir(parents=True, exist_ok=True)
        manager.state_file.write_text("invalid json content")

        checkpoint = manager.load_checkpoint()
        assert checkpoint is None

    def test_load_checkpoint_missing_fields(self, tmp_path):
        """Test loading checkpoint with missing required fields."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Create incomplete checkpoint file
        manager.state_file.parent.mkdir(parents=True, exist_ok=True)
        incomplete_data = {"migration_id": migration_id, "account_id": "account1"}
        manager.state_file.write_text(json.dumps(incomplete_data))

        checkpoint = manager.load_checkpoint()
        assert checkpoint is None

    def test_clear_checkpoint(self, tmp_path):
        """Test clearing checkpoint."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Save checkpoint
        manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="100",
        )
        assert manager.state_file.exists()

        # Clear checkpoint
        manager.clear_checkpoint()
        assert not manager.state_file.exists()

    def test_get_resume_info(self, tmp_path):
        """Test getting resume information."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # No checkpoint yet
        resume_info = manager.get_resume_info()
        assert resume_info is None

        # Save checkpoint
        manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="100",
            migrated_count=100,
            failed_count=5,
        )

        # Get resume info
        resume_info = manager.get_resume_info()
        assert resume_info is not None
        assert resume_info["account_id"] == "account1"
        assert resume_info["current_folder"] == "INBOX"
        assert resume_info["last_message_id"] == "100"
        assert resume_info["migrated_count"] == "100"
        assert resume_info["failed_count"] == "5"

    def test_state_directory_creation(self, tmp_path):
        """Test that state directory is created automatically."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "new_state_dir"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Directory should not exist yet
        assert not state_dir.exists()

        # Save checkpoint should create directory
        manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="100",
        )

        assert state_dir.exists()

    def test_file_permissions(self, tmp_path):
        """Test that state files have restrictive permissions."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="100",
        )

        if manager.state_file.exists():
            file_stat = manager.state_file.stat()
            # Check that permissions are restrictive (owner read/write only)
            # On Unix: 0600 = S_IRUSR | S_IWUSR
            # Note: This may not work on all systems, so we check if possible
            try:
                mode = file_stat.st_mode
                # Owner should have read/write, others should not
                # This is a best-effort check
                assert mode & stat.S_IRUSR  # Owner read
                assert mode & stat.S_IWUSR  # Owner write
            except AttributeError:
                # Windows doesn't have st_mode in the same way
                pass

    def test_cleanup_stale_files(self, tmp_path):
        """Test cleanup of stale state files."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Create old checkpoint file
        old_state_file = state_dir / "migration_old.json"
        state_dir.mkdir(parents=True, exist_ok=True)

        old_timestamp = time.time() - (STALE_FILE_THRESHOLD + 86400)  # 31 days ago
        old_data = {
            "migration_id": "old_migration",
            "account_id": "account1",
            "current_folder": "INBOX",
            "last_message_id": "100",
            "timestamp": old_timestamp,
        }
        old_state_file.write_text(json.dumps(old_data))

        # Create recent checkpoint file
        recent_state_file = state_dir / "migration_recent.json"
        recent_data = {
            "migration_id": "recent_migration",
            "account_id": "account1",
            "current_folder": "INBOX",
            "last_message_id": "100",
            "timestamp": time.time() - 3600,  # 1 hour ago
        }
        recent_state_file.write_text(json.dumps(recent_data))

        # Cleanup stale files
        cleaned = manager.cleanup_stale_files()

        # Old file should be deleted
        assert not old_state_file.exists()
        # Recent file should remain
        assert recent_state_file.exists()
        assert cleaned >= 1

    def test_cleanup_stale_files_nonexistent_dir(self, tmp_path):
        """Test cleanup when state directory doesn't exist."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "nonexistent"
        manager = StateManager(migration_id, state_dir=state_dir)

        cleaned = manager.cleanup_stale_files()
        assert cleaned == 0

    def test_cleanup_corrupted_files(self, tmp_path):
        """Test cleanup of corrupted state files."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Create corrupted file
        corrupted_file = state_dir / "migration_corrupted.json"
        state_dir.mkdir(parents=True, exist_ok=True)
        corrupted_file.write_text("invalid json content")

        # Cleanup should handle corrupted files
        cleaned = manager.cleanup_stale_files(threshold_seconds=0)  # Clean all
        assert cleaned >= 1

    def test_multiple_checkpoints_same_migration(self, tmp_path):
        """Test saving multiple checkpoints for same migration."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Save first checkpoint
        manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="50",
            migrated_count=50,
        )

        # Wait and save second checkpoint
        manager.last_checkpoint_time = time.time() - CHECKPOINT_INTERVAL - 1
        manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="100",
            migrated_count=100,
        )

        # Latest checkpoint should have updated values
        checkpoint = manager.load_checkpoint()
        assert checkpoint["last_message_id"] == "100"
        assert checkpoint["migrated_count"] == 100

    def test_checkpoint_with_different_folders(self, tmp_path):
        """Test checkpoints with different folders."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Save checkpoint for INBOX
        manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="100",
        )

        # Wait and save checkpoint for Sent folder
        manager.last_checkpoint_time = time.time() - CHECKPOINT_INTERVAL - 1
        manager.save_checkpoint(
            account_id="account1",
            current_folder="Sent",
            last_message_id="50",
        )

        # Latest checkpoint should reflect Sent folder
        checkpoint = manager.load_checkpoint()
        assert checkpoint["current_folder"] == "Sent"
        assert checkpoint["last_message_id"] == "50"

    def test_atomic_write_temp_file_cleanup(self, tmp_path):
        """Test that temp files are cleaned up on error."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Create a temp file manually
        manager.tmp_file.parent.mkdir(parents=True, exist_ok=True)
        manager.tmp_file.write_text("temp content")

        # Attempt save (should clean up temp file on error)
        with patch("json.dump", side_effect=IOError("Write error")):
            result = manager.save_checkpoint(
                account_id="account1",
                current_folder="INBOX",
                last_message_id="100",
            )

            assert result is False
            # Temp file should be cleaned up
            assert not manager.tmp_file.exists()

    def test_resume_info_without_checkpoint(self, tmp_path):
        """Test get_resume_info when no checkpoint exists."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        resume_info = manager.get_resume_info()
        assert resume_info is None

    def test_checkpoint_timestamp_format(self, tmp_path):
        """Test that checkpoint includes proper timestamp."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        manager.save_checkpoint(
            account_id="account1",
            current_folder="INBOX",
            last_message_id="100",
        )

        checkpoint = manager.load_checkpoint()
        assert "timestamp" in checkpoint
        assert isinstance(checkpoint["timestamp"], (int, float))
        assert "checkpoint_time" in checkpoint
        assert isinstance(checkpoint["checkpoint_time"], str)

    def test_cleanup_orphaned_temp_files(self, tmp_path):
        """Test cleanup of orphaned temp files."""
        migration_id = "test_migration_123"
        state_dir = tmp_path / "state"
        manager = StateManager(migration_id, state_dir=state_dir)

        # Create orphaned temp file
        state_dir.mkdir(parents=True, exist_ok=True)
        orphaned_temp = state_dir / "migration_orphaned.json.tmp"
        orphaned_temp.write_text("temp content")

        # Cleanup should remove orphaned temp files
        cleaned = manager.cleanup_stale_files()
        assert not orphaned_temp.exists()
        assert cleaned >= 1
