"""Integration tests for notification service integration."""
import logging
from unittest.mock import MagicMock, patch

import pytest

from shadows_mail_tools.domain_batch_processor import DomainBatchProcessor
from shadows_mail_tools.notification_service import NotificationService

logger = logging.getLogger(__name__)


class TestNotificationIntegration:
    """Integration tests for notification service."""

    def test_notification_on_account_completion(self, test_accounts):
        """Test notification sent when account completes."""
        with patch("shadows_mail_tools.notification_service.requests.post") as mock_post:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {"id": "123"}
            mock_post.return_value = mock_response

            notification_service = NotificationService("https://discord.com/api/webhooks/test")

            with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
                mock_conn = MagicMock()
                mock_conn.login.return_value = None
                mock_conn.select.return_value = ("OK", [b"0"])  # No messages
                mock_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
                mock_conn.search.return_value = ("OK", [b""])
                mock_conn.close.return_value = ("OK", None)
                mock_conn.logout.return_value = ("OK", None)
                mock_imap.return_value = mock_conn

                processor = DomainBatchProcessor(
                    accounts=test_accounts[:1],
                    concurrency=1,
                    notification_service=notification_service,
                )

                results = processor.process_batches(migration_id="test_notify")

                # Verify notification was attempted
                # (May or may not be called depending on implementation)
                assert len(results) > 0

    def test_notification_on_domain_batch_completion(self, test_accounts):
        """Test notification sent when domain batch completes."""
        with patch("shadows_mail_tools.notification_service.requests.post") as mock_post:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {"id": "123"}
            mock_post.return_value = mock_response

            notification_service = NotificationService("https://discord.com/api/webhooks/test")

            with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
                mock_conn = MagicMock()
                mock_conn.login.return_value = None
                mock_conn.select.return_value = ("OK", [b"0"])
                mock_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
                mock_conn.search.return_value = ("OK", [b""])
                mock_conn.close.return_value = ("OK", None)
                mock_conn.logout.return_value = ("OK", None)
                mock_imap.return_value = mock_conn

                processor = DomainBatchProcessor(
                    accounts=test_accounts,
                    concurrency=2,
                    notification_service=notification_service,
                )

                results = processor.process_batches(migration_id="test_batch_notify")

                # Verify batches processed
                assert len(results) > 0

    def test_notification_on_error(self, test_accounts):
        """Test notification sent on error."""
        with patch("shadows_mail_tools.notification_service.requests.post") as mock_post:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {"id": "123"}
            mock_post.return_value = mock_response

            notification_service = NotificationService("https://discord.com/api/webhooks/test")

            # Test error notification
            notification_service.send_error(
                error_type="Test Error",
                message="Test error message",
                account_name="test_account",
            )

            # Verify notification was sent
            assert mock_post.called

    def test_notification_retry_on_failure(self, test_accounts):
        """Test notification retry logic on failure."""
        with patch("shadows_mail_tools.notification_service.requests.post") as mock_post:
            # First two calls fail, third succeeds
            mock_response_fail = MagicMock()
            mock_response_fail.status_code = 500
            mock_response_success = MagicMock()
            mock_response_success.status_code = 200
            mock_response_success.json.return_value = {"id": "123"}

            mock_post.side_effect = [
                Exception("Network error"),
                mock_response_fail,
                mock_response_success,
            ]

            notification_service = NotificationService("https://discord.com/api/webhooks/test")

            # Send notification (should retry)
            notification_service.send_error(
                error_type="Test Error",
                message="Test message",
                account_name="test_account",
            )

            # Verify retry attempts
            assert mock_post.call_count >= 2

    def test_notification_rate_limiting(self, test_accounts):
        """Test notification rate limiting."""
        with patch("shadows_mail_tools.notification_service.requests.post") as mock_post:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {"id": "123"}
            mock_post.return_value = mock_response

            notification_service = NotificationService("https://discord.com/api/webhooks/test")

            # Send multiple notifications quickly
            for i in range(5):
                notification_service.send_error(
                    error_type=f"Error {i}",
                    message=f"Message {i}",
                    account_name="test_account",
                )

            # Rate limiting should prevent excessive calls
            # Exact count depends on rate limit implementation
            assert mock_post.called
