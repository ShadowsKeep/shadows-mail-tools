"""Tests for sync operations."""
from unittest.mock import MagicMock, Mock, patch

import pytest

from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.state_manager import StateManager
from shadows_mail_tools.sync_operations import (
    SyncOperation,
    SyncStrategy,
    _extract_message_id,
    _fetch_message_by_uid,
    _fetch_uids,
)


class TestSyncHelpers:
    """Test cases for sync helper functions."""

    def test_extract_message_id(self):
        """Test extracting Message-ID from message."""
        message_data = b"From: test@example.com\r\nMessage-ID: <test123@example.com>\r\n\r\nBody"
        message_id = _extract_message_id(message_data)
        assert message_id == "<test123@example.com>"

    def test_extract_message_id_missing(self):
        """Test extracting Message-ID when missing."""
        message_data = b"From: test@example.com\r\n\r\nBody"
        message_id = _extract_message_id(message_data)
        assert message_id is None

    def test_fetch_uids(self):
        """Test fetching UIDs from IMAP."""
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()

        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.uid.return_value = ("OK", [b"1 2 3 4 5"])

        uids = _fetch_uids(mock_client, "INBOX")
        assert len(uids) == 5
        assert "1" in uids
        assert "5" in uids

    def test_fetch_message_by_uid(self):
        """Test fetching message by UID."""
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()

        message_data = b"From: test@example.com\r\n\r\nTest message"
        mock_client.connection.uid.return_value = ("OK", [(None, message_data)])

        result = _fetch_message_by_uid(mock_client, "INBOX", "123")
        assert result == message_data

    def test_fetch_message_by_uid_not_found(self):
        """Test fetching message by UID when not found."""
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()

        mock_client.connection.uid.return_value = ("NO", None)

        result = _fetch_message_by_uid(mock_client, "INBOX", "123")
        assert result is None


class TestSyncOperation:
    """Test cases for SyncOperation."""

    def test_one_way_sync(self):
        """Test one-way sync strategy."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        # Mock UID fetch
        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.side_effect = [
            ("OK", [b"1 2 3 4 5"]),  # UID search
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg1>\r\n\r\nBody")]),  # Fetch
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg2>\r\n\r\nBody")]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg3>\r\n\r\nBody")]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg4>\r\n\r\nBody")]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg5>\r\n\r\nBody")]),
        ]

        dest_client.upload_message.return_value = True
        dest_client.connection.select.return_value = ("OK", None)

        sync_op = SyncOperation(
            source_client, dest_client, strategy=SyncStrategy.ONE_WAY
        )

        result = sync_op.sync_folder("INBOX")

        assert result["synced"] == 5
        assert result["failed"] == 0
        assert dest_client.upload_message.call_count == 5

    def test_incremental_sync(self):
        """Test incremental sync strategy."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        # Mock state manager with previous sync state
        state_manager = MagicMock(spec=StateManager)
        state_manager.load_checkpoint.return_value = {
            "current_folder": "INBOX",
            "timestamp": 1000,
            "last_message_id": "3",  # Last synced UID was 3
        }

        # Mock UID fetch - source has UIDs 1-5, but only 4-5 are new
        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.side_effect = [
            ("OK", [b"1 2 3 4 5"]),  # UID search
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg4>\r\n\r\nBody")]),  # Fetch 4
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg5>\r\n\r\nBody")]),  # Fetch 5
        ]

        dest_client.upload_message.return_value = True
        dest_client.connection.select.return_value = ("OK", None)

        sync_op = SyncOperation(
            source_client,
            dest_client,
            strategy=SyncStrategy.INCREMENTAL,
            state_manager=state_manager,
        )

        result = sync_op.sync_folder("INBOX")

        # Should only sync UIDs 4 and 5 (new messages)
        assert result["synced"] == 2
        assert dest_client.upload_message.call_count == 2

    def test_duplicate_prevention(self):
        """Test that duplicate messages are not synced."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        # Same message ID in both syncs
        message_data = b"From: test@example.com\r\nMessage-ID: <msg1>\r\n\r\nBody"

        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.side_effect = [
            ("OK", [b"1"]),  # First sync
            ("OK", [(None, message_data)]),
            ("OK", [b"1"]),  # Second sync (same UID)
            ("OK", [(None, message_data)]),
        ]

        dest_client.upload_message.return_value = True
        dest_client.connection.select.return_value = ("OK", None)

        sync_op = SyncOperation(
            source_client, dest_client, strategy=SyncStrategy.ONE_WAY
        )

        # First sync
        result1 = sync_op.sync_folder("INBOX")
        assert result1["synced"] == 1

        # Second sync (should skip duplicate)
        result2 = sync_op.sync_folder("INBOX")
        assert result2["synced"] == 0
        assert result2["skipped"] == 1

        # Upload should only be called once
        assert dest_client.upload_message.call_count == 1

    def test_sync_state_persistence(self):
        """Test that sync state is persisted."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        state_manager = MagicMock(spec=StateManager)
        state_manager.load_checkpoint.return_value = None

        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.side_effect = [
            ("OK", [b"1"]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg1>\r\n\r\nBody")]),
        ]

        dest_client.upload_message.return_value = True
        dest_client.connection.select.return_value = ("OK", None)

        sync_op = SyncOperation(
            source_client, dest_client, state_manager=state_manager
        )

        sync_op.sync_folder("INBOX")

        # Verify state was saved
        assert state_manager.save_checkpoint.called

    def test_sync_all_folders(self):
        """Test syncing all folders."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        source_client.list_folders.return_value = ["INBOX", "Sent"]

        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.side_effect = [
            ("OK", [b"1"]),  # INBOX
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg1>\r\n\r\nBody")]),
            ("OK", [b"1"]),  # Sent
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg2>\r\n\r\nBody")]),
        ]

        dest_client.upload_message.return_value = True
        dest_client.connection.select.return_value = ("OK", None)

        sync_op = SyncOperation(source_client, dest_client)

        results = sync_op.sync_all_folders()

        assert "INBOX" in results
        assert "Sent" in results
        assert results["INBOX"]["synced"] == 1
        assert results["Sent"]["synced"] == 1

    def test_sync_with_folder_mapping(self):
        """Test sync with folder mapping."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.side_effect = [
            ("OK", [b"1"]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg1>\r\n\r\nBody")]),
        ]

        dest_client.upload_message.return_value = True
        dest_client.connection.select.return_value = ("OK", None)

        sync_op = SyncOperation(source_client, dest_client)

        folder_mapping = {"INBOX": "Inbox"}
        results = sync_op.sync_all_folders(folder_mapping=folder_mapping)

        # Verify upload was called with mapped folder name
        dest_client.upload_message.assert_called_with("Inbox", b"From: test@example.com\r\nMessage-ID: <msg1>\r\n\r\nBody")

    def test_sync_no_new_messages(self):
        """Test sync when no new messages."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        # Mock state with all messages already synced
        state_manager = MagicMock(spec=StateManager)
        state_manager.load_checkpoint.return_value = {
            "current_folder": "INBOX",
            "timestamp": 1000,
            "last_message_id": "5",
        }

        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.return_value = ("OK", [b"1 2 3 4 5"])

        sync_op = SyncOperation(
            source_client,
            dest_client,
            strategy=SyncStrategy.INCREMENTAL,
            state_manager=state_manager,
        )

        result = sync_op.sync_folder("INBOX")

        assert result["synced"] == 0
        assert result["skipped"] == 5
        assert not dest_client.upload_message.called

    def test_sync_handles_fetch_failure(self):
        """Test sync handles message fetch failures."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.side_effect = [
            ("OK", [b"1 2"]),  # UID search
            ("NO", None),  # Fetch fails for UID 1
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg2>\r\n\r\nBody")]),  # UID 2 succeeds
        ]

        dest_client.upload_message.return_value = True
        dest_client.connection.select.return_value = ("OK", None)

        sync_op = SyncOperation(source_client, dest_client)

        result = sync_op.sync_folder("INBOX")

        assert result["synced"] == 1
        assert result["failed"] == 1

    def test_sync_handles_upload_failure(self):
        """Test sync handles message upload failures."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.side_effect = [
            ("OK", [b"1"]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg1>\r\n\r\nBody")]),
        ]

        dest_client.upload_message.return_value = False  # Upload fails
        dest_client.connection.select.return_value = ("OK", None)

        sync_op = SyncOperation(source_client, dest_client)

        result = sync_op.sync_folder("INBOX")

        assert result["synced"] == 0
        assert result["failed"] == 1

    def test_sync_empty_folder(self):
        """Test sync with empty folder."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.return_value = ("OK", [b""])  # No UIDs

        sync_op = SyncOperation(source_client, dest_client)

        result = sync_op.sync_folder("INBOX")

        assert result["synced"] == 0
        assert result["skipped"] == 0
        assert result["failed"] == 0

    def test_sync_incremental_with_numeric_uids(self):
        """Test incremental sync with numeric UIDs."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        state_manager = MagicMock(spec=StateManager)
        state_manager.load_checkpoint.return_value = {
            "current_folder": "INBOX",
            "timestamp": 1000,
            "last_message_id": "10",  # Last synced was 10
        }

        # Source has UIDs 1-15, but only 11-15 are new
        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.side_effect = [
            ("OK", [b"1 2 3 4 5 6 7 8 9 10 11 12 13 14 15"]),  # UID search
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg11>\r\n\r\nBody")]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg12>\r\n\r\nBody")]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg13>\r\n\r\nBody")]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg14>\r\n\r\nBody")]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg15>\r\n\r\nBody")]),
        ]

        dest_client.upload_message.return_value = True
        dest_client.connection.select.return_value = ("OK", None)

        sync_op = SyncOperation(
            source_client,
            dest_client,
            strategy=SyncStrategy.INCREMENTAL,
            state_manager=state_manager,
        )

        result = sync_op.sync_folder("INBOX")

        # Should only sync UIDs 11-15
        assert result["synced"] == 5
        assert dest_client.upload_message.call_count == 5

    def test_sync_progress_callback(self):
        """Test that progress callback is invoked."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = True
        dest_client.authenticated = True

        source_client.connection = MagicMock()
        dest_client.connection = MagicMock()

        mock_callback = MagicMock()

        source_client.connection.select.return_value = ("OK", None)
        source_client.connection.uid.side_effect = [
            ("OK", [b"1 2"]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg1>\r\n\r\nBody")]),
            ("OK", [(None, b"From: test@example.com\r\nMessage-ID: <msg2>\r\n\r\nBody")]),
        ]

        dest_client.upload_message.return_value = True
        dest_client.connection.select.return_value = ("OK", None)

        sync_op = SyncOperation(
            source_client, dest_client, progress_callback=mock_callback
        )

        sync_op.sync_folder("INBOX")

        # Verify callback was called
        assert mock_callback.called

    def test_sync_not_authenticated(self):
        """Test sync when clients not authenticated."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.authenticated = False
        dest_client.authenticated = True

        sync_op = SyncOperation(source_client, dest_client)

        result = sync_op.sync_folder("INBOX")

        assert result["synced"] == 0
        assert result["failed"] == 0
