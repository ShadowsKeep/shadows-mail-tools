"""Tests for EmailClient retry logic and rate limit detection."""
import time
from unittest.mock import MagicMock, Mock, patch

import pytest

from shadows_mail_tools.email_client import ErrorType, EmailClient
from shadows_mail_tools.notification_service import NotificationService


class TestErrorClassification:
    """Test cases for error classification."""

    def test_classify_rate_limit_error(self):
        """Test classifying rate limit errors."""
        client = EmailClient("imap.example.com", 993)

        error = Exception("OVERQUOTA error occurred")
        error_type = client._classify_error(error)
        assert error_type == ErrorType.RATE_LIMIT

        error = Exception("THROTTLED by server")
        error_type = client._classify_error(error)
        assert error_type == ErrorType.RATE_LIMIT

    def test_classify_transient_error(self):
        """Test classifying transient errors."""
        client = EmailClient("imap.example.com", 993)

        error = Exception("TIMEOUT occurred")
        error_type = client._classify_error(error)
        assert error_type == ErrorType.TRANSIENT

        error = ConnectionError("Connection failed")
        error_type = client._classify_error(error)
        assert error_type == ErrorType.TRANSIENT

    def test_classify_permanent_error(self):
        """Test classifying permanent errors."""
        client = EmailClient("imap.example.com", 993)

        error = Exception("AUTHENTICATION failed")
        error_type = client._classify_error(error)
        assert error_type == ErrorType.PERMANENT

        error = Exception("INVALID folder name")
        error_type = client._classify_error(error)
        assert error_type == ErrorType.PERMANENT

    def test_classify_imap_error(self):
        """Test classifying IMAP errors."""
        import imaplib

        client = EmailClient("imap.example.com", 993)

        error = imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        error_type = client._classify_error(error)
        assert error_type == ErrorType.PERMANENT

        error = imaplib.IMAP4.error("Temporary failure")
        error_type = client._classify_error(error)
        assert error_type == ErrorType.TRANSIENT


class TestRetryLogic:
    """Test cases for retry logic."""

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_retry_with_exponential_backoff(self, mock_imap_ssl):
        """Test retry with exponential backoff timing."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.return_value = None

        # Mock list() to fail twice, then succeed
        call_count = 0

        def mock_list():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise ConnectionError("Temporary failure")
            return ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])

        mock_connection.list = mock_list

        client = EmailClient("imap.example.com", 993, max_retries=3, retry_delay=0.1)
        client.authenticated = True
        client.connection = mock_connection

        start_time = time.time()
        folders = client.list_folders()
        elapsed = time.time() - start_time

        assert len(folders) == 1
        assert call_count == 3
        # Should have waited for backoff (0.1s + 0.2s = 0.3s minimum)
        assert elapsed >= 0.2  # Allow some tolerance

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_permanent_error_no_retry(self, mock_imap_ssl):
        """Test that permanent errors don't retry."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.return_value = None

        call_count = 0

        def mock_list():
            nonlocal call_count
            call_count += 1
            raise Exception("AUTHENTICATION failed")

        mock_connection.list = mock_list

        client = EmailClient("imap.example.com", 993, max_retries=3)
        client.authenticated = True
        client.connection = mock_connection

        folders = client.list_folders()

        assert folders == []
        assert call_count == 1  # Should not retry

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_rate_limit_notification(self, mock_imap_ssl):
        """Test that rate limit errors trigger notification."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.return_value = None

        mock_notification = MagicMock(spec=NotificationService)

        def mock_list():
            raise Exception("OVERQUOTA error")

        mock_connection.list = mock_list

        client = EmailClient(
            "imap.example.com", 993, notification_service=mock_notification
        )
        client.authenticated = True
        client.connection = mock_connection

        folders = client.list_folders()

        assert folders == []
        assert client.is_rate_limited is True
        assert mock_notification.send_error.called

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_max_retries_exceeded(self, mock_imap_ssl):
        """Test behavior when max retries exceeded."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.return_value = None

        call_count = 0

        def mock_list():
            nonlocal call_count
            call_count += 1
            raise ConnectionError("Temporary failure")

        mock_connection.list = mock_list

        client = EmailClient("imap.example.com", 993, max_retries=2, retry_delay=0.1)
        client.authenticated = True
        client.connection = mock_connection

        folders = client.list_folders()

        assert folders == []
        assert call_count == 3  # Initial + 2 retries

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_retry_succeeds_on_second_attempt(self, mock_imap_ssl):
        """Test retry succeeds on second attempt."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.return_value = None

        call_count = 0

        def mock_fetch():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise TimeoutError("Connection timeout")
            return ("OK", [b"1 2 3"])

        mock_connection.search = mock_fetch
        mock_connection.select.return_value = ("OK", None)

        client = EmailClient("imap.example.com", 993, max_retries=3, retry_delay=0.1)
        client.authenticated = True
        client.connection = mock_connection

        # This will fail on fetch_messages due to search failure
        # Let's test with get_message_count instead
        mock_connection.select.side_effect = [
            TimeoutError("Timeout"),  # First attempt
            ("OK", [b"42"]),  # Second attempt succeeds
        ]

        count = client.get_message_count("INBOX")

        assert count == 42
        assert mock_connection.select.call_count == 2

    def test_clear_rate_limit(self):
        """Test clearing rate limit flag."""
        client = EmailClient("imap.example.com", 993)
        client._rate_limited = True

        assert client.is_rate_limited is True

        client.clear_rate_limit()

        assert client.is_rate_limited is False

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_upload_message_with_retry(self, mock_imap_ssl):
        """Test upload_message with retry logic."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.return_value = None

        call_count = 0

        def mock_append():
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise ConnectionError("Temporary failure")
            return None

        mock_connection.append = mock_append
        mock_connection.select.return_value = ("OK", None)

        client = EmailClient("imap.example.com", 993, max_retries=3, retry_delay=0.1)
        client.authenticated = True
        client.connection = mock_connection

        result = client.upload_message("INBOX", b"Test message")

        assert result is True
        assert call_count == 2

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_fetch_messages_with_retry(self, mock_imap_ssl):
        """Test fetch_messages with retry logic."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.return_value = None

        call_count = 0

        def mock_search():
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise TimeoutError("Timeout")
            return ("OK", [b"1"])

        mock_connection.search = mock_search
        mock_connection.select.return_value = ("OK", None)
        mock_connection.fetch.return_value = (
            "OK",
            [(None, b"From: test@example.com\r\n\r\nBody")],
        )

        client = EmailClient("imap.example.com", 993, max_retries=3, retry_delay=0.1)
        client.authenticated = True
        client.connection = mock_connection

        messages = client.fetch_messages("INBOX")

        assert len(messages) == 1
        assert call_count == 2
