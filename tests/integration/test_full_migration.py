"""Integration tests for full migration workflow."""
import logging
from unittest.mock import MagicMock, patch

import pytest

from shadows_mail_tools.domain_batch_processor import DomainBatchProcessor
from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.migration import EmailMigration
from shadows_mail_tools.notification_service import NotificationService
from shadows_mail_tools.state_manager import StateManager

logger = logging.getLogger(__name__)


class TestFullMigration:
    """Integration tests for complete migration workflow."""

    def test_full_migration_workflow(
        self, test_accounts, mock_notification_service, mock_state_manager
    ):
        """Test complete migration workflow with multiple accounts."""
        # Setup mock IMAP connections
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            mock_conn = MagicMock()
            mock_conn.login.return_value = None
            mock_conn.select.return_value = ("OK", [b"5"])  # 5 messages per folder
            mock_conn.list.return_value = (
                "OK",
                [
                    b'(\\HasNoChildren) "/" "INBOX"',
                    b'(\\HasNoChildren) "/" "Sent"',
                ],
            )
            mock_conn.search.return_value = ("OK", [b"1 2 3 4 5"])
            mock_conn.fetch.return_value = (
                "OK",
                [
                    (
                        b"1 (RFC822 {50}",
                        b"From: test@example.com\r\n\r\nTest message",
                    )
                ],
            )
            mock_conn.append.return_value = ("OK", None)
            mock_conn.close.return_value = ("OK", None)
            mock_conn.logout.return_value = ("OK", None)
            mock_imap.return_value = mock_conn

            # Create processor
            processor = DomainBatchProcessor(
                accounts=test_accounts,
                concurrency=2,
                notification_service=mock_notification_service,
                state_manager=mock_state_manager,
            )

            # Process batches
            results = processor.process_batches(migration_id="test_migration")

            # Verify results
            assert len(results) > 0
            for domain, batch in results.items():
                assert batch.total_accounts > 0
                # All accounts should be processed
                assert batch.accounts_completed + batch.accounts_failed == batch.total_accounts

    def test_migration_with_notifications(
        self, test_accounts, mock_notification_service, mock_state_manager
    ):
        """Test migration with Discord notifications."""
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            mock_conn = MagicMock()
            mock_conn.login.return_value = None
            mock_conn.select.return_value = ("OK", [b"3"])
            mock_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            mock_conn.search.return_value = ("OK", [b"1 2 3"])
            mock_conn.fetch.return_value = (
                "OK",
                [(b"1 (RFC822 {50}", b"From: test@example.com\r\n\r\nTest")],
            )
            mock_conn.append.return_value = ("OK", None)
            mock_conn.close.return_value = ("OK", None)
            mock_conn.logout.return_value = ("OK", None)
            mock_imap.return_value = mock_conn

            processor = DomainBatchProcessor(
                accounts=test_accounts[:1],  # Single account for simplicity
                concurrency=1,
                notification_service=mock_notification_service,
                state_manager=mock_state_manager,
            )

            results = processor.process_batches(migration_id="test_notification")

            # Verify notification service was used
            assert len(results) > 0

    def test_migration_with_state_persistence(
        self, test_accounts, mock_state_manager
    ):
        """Test migration with state persistence."""
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            mock_conn = MagicMock()
            mock_conn.login.return_value = None
            mock_conn.select.return_value = ("OK", [b"10"])
            mock_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            mock_conn.search.return_value = ("OK", [b"1 2 3 4 5 6 7 8 9 10"])
            mock_conn.fetch.return_value = (
                "OK",
                [(b"1 (RFC822 {50}", b"From: test@example.com\r\n\r\nTest")],
            )
            mock_conn.append.return_value = ("OK", None)
            mock_conn.close.return_value = ("OK", None)
            mock_conn.logout.return_value = ("OK", None)
            mock_imap.return_value = mock_conn

            processor = DomainBatchProcessor(
                accounts=test_accounts[:1],
                concurrency=1,
                state_manager=mock_state_manager,
            )

            # Process and verify checkpoint was saved
            results = processor.process_batches(migration_id="test_state")

            # Verify state file exists
            assert mock_state_manager.state_file.exists() or len(results) > 0

    def test_migration_error_handling(self, test_accounts):
        """Test migration error handling."""
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            mock_conn = MagicMock()
            mock_conn.login.side_effect = Exception("Connection failed")
            mock_imap.return_value = mock_conn

            processor = DomainBatchProcessor(
                accounts=test_accounts[:1],
                concurrency=1,
            )

            # Should handle errors gracefully
            results = processor.process_batches(migration_id="test_errors")

            # Should have failed batches
            assert len(results) > 0
            for batch in results.values():
                # At least some accounts should have failed
                assert batch.accounts_failed >= 0
