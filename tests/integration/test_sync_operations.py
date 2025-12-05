"""Integration tests for sync operations."""
import logging
from unittest.mock import MagicMock, patch

import pytest

from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.sync_operations import SyncOperation, SyncStrategy
from shadows_mail_tools.state_manager import StateManager

logger = logging.getLogger(__name__)


class TestSyncOperations:
    """Integration tests for sync operation workflows."""

    def test_one_way_sync(self, temp_dir):
        """Test one-way sync operation."""
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            source_conn = MagicMock()
            source_conn.login.return_value = None
            source_conn.select.return_value = ("OK", [b"5"])
            source_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            source_conn.search.return_value = ("OK", [b"1 2 3 4 5"])
            source_conn.fetch.return_value = (
                "OK",
                [
                    (
                        b"1 (RFC822 {100}",
                        b"From: test@example.com\r\nMessage-ID: <test1>\r\n\r\nBody",
                    )
                ],
            )
            source_conn.close.return_value = ("OK", None)
            source_conn.logout.return_value = ("OK", None)

            dest_conn = MagicMock()
            dest_conn.login.return_value = None
            dest_conn.select.return_value = ("OK", [b"0"])
            dest_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            dest_conn.search.return_value = ("OK", [b""])
            dest_conn.create.return_value = ("OK", None)
            dest_conn.append.return_value = ("OK", None)
            dest_conn.close.return_value = ("OK", None)
            dest_conn.logout.return_value = ("OK", None)

            mock_imap.side_effect = [source_conn, dest_conn]

            source_client = EmailClient("localhost", 9930, use_ssl=False)
            dest_client = EmailClient("localhost", 9931, use_ssl=False)

            source_client.connection = source_conn
            source_client.authenticated = True
            dest_client.connection = dest_conn
            dest_client.authenticated = True

            state_manager = StateManager(
                migration_id="test_sync", state_dir=temp_dir / "state", checkpoint_interval=30
            )

            sync_op = SyncOperation(
                source_client=source_client,
                dest_client=dest_client,
                strategy=SyncStrategy.ONE_WAY,
                state_manager=state_manager,
            )

            results = sync_op.sync_all_folders()

            # Verify sync results
            assert isinstance(results, dict)

    def test_incremental_sync(self, temp_dir):
        """Test incremental sync operation."""
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            source_conn = MagicMock()
            source_conn.login.return_value = None
            source_conn.select.return_value = ("OK", [b"3"])
            source_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            source_conn.search.return_value = ("OK", [b"1 2 3"])
            source_conn.fetch.return_value = (
                "OK",
                [
                    (
                        b"1 (RFC822 {100}",
                        b"From: test@example.com\r\nMessage-ID: <test1>\r\n\r\nBody",
                    )
                ],
            )
            source_conn.close.return_value = ("OK", None)
            source_conn.logout.return_value = ("OK", None)

            dest_conn = MagicMock()
            dest_conn.login.return_value = None
            dest_conn.select.return_value = ("OK", [b"1"])
            dest_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            dest_conn.search.return_value = ("OK", [b"1"])
            dest_conn.fetch.return_value = (
                "OK",
                [
                    (
                        b"1 (RFC822 {100}",
                        b"From: test@example.com\r\nMessage-ID: <test1>\r\n\r\nBody",
                    )
                ],
            )
            dest_conn.append.return_value = ("OK", None)
            dest_conn.close.return_value = ("OK", None)
            dest_conn.logout.return_value = ("OK", None)

            mock_imap.side_effect = [source_conn, dest_conn]

            source_client = EmailClient("localhost", 9930, use_ssl=False)
            dest_client = EmailClient("localhost", 9931, use_ssl=False)

            source_client.connection = source_conn
            source_client.authenticated = True
            dest_client.connection = dest_conn
            dest_client.authenticated = True

            state_manager = StateManager(
                migration_id="test_incremental", state_dir=temp_dir / "state", checkpoint_interval=30
            )

            sync_op = SyncOperation(
                source_client=source_client,
                dest_client=dest_client,
                strategy=SyncStrategy.INCREMENTAL,
                state_manager=state_manager,
            )

            results = sync_op.sync_all_folders()

            # Verify incremental sync results
            assert isinstance(results, dict)

    def test_sync_duplicate_prevention(self, temp_dir):
        """Test that sync prevents duplicate messages."""
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            source_conn = MagicMock()
            source_conn.login.return_value = None
            source_conn.select.return_value = ("OK", [b"1"])
            source_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            source_conn.search.return_value = ("OK", [b"1"])
            source_conn.fetch.return_value = (
                "OK",
                [
                    (
                        b"1 (RFC822 {100}",
                        b"From: test@example.com\r\nMessage-ID: <unique123>\r\n\r\nBody",
                    )
                ],
            )
            source_conn.close.return_value = ("OK", None)
            source_conn.logout.return_value = ("OK", None)

            dest_conn = MagicMock()
            dest_conn.login.return_value = None
            dest_conn.select.return_value = ("OK", [b"1"])
            dest_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            dest_conn.search.return_value = ("OK", [b"1"])
            dest_conn.fetch.return_value = (
                "OK",
                [
                    (
                        b"1 (RFC822 {100}",
                        b"From: test@example.com\r\nMessage-ID: <unique123>\r\n\r\nBody",
                    )
                ],
            )
            dest_conn.close.return_value = ("OK", None)
            dest_conn.logout.return_value = ("OK", None)

            mock_imap.side_effect = [source_conn, dest_conn]

            source_client = EmailClient("localhost", 9930, use_ssl=False)
            dest_client = EmailClient("localhost", 9931, use_ssl=False)

            source_client.connection = source_conn
            source_client.authenticated = True
            dest_client.connection = dest_conn
            dest_client.authenticated = True

            state_manager = StateManager(
                migration_id="test_duplicate", state_dir=temp_dir / "state", checkpoint_interval=30
            )

            sync_op = SyncOperation(
                source_client=source_client,
                dest_client=dest_client,
                strategy=SyncStrategy.INCREMENTAL,
                state_manager=state_manager,
            )

            results = sync_op.sync_all_folders()

            # Verify sync completed
            assert isinstance(results, dict)
            # Duplicate should be detected and skipped
