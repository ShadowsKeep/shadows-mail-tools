"""Tests for EmailClient."""
from unittest.mock import MagicMock, patch

import pytest

from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.oauth2_handler import OAuth2Handler


class TestEmailClient:
    """Test cases for EmailClient."""

    def test_init(self):
        """Test EmailClient initialization."""
        client = EmailClient("imap.example.com", 993, use_ssl=True)
        assert client.host == "imap.example.com"
        assert client.port == 993
        assert client.use_ssl is True
        assert client.connection is None
        assert client.authenticated is False

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_connect_success(self, mock_imap_ssl):
        """Test successful connection."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.return_value = None

        client = EmailClient("imap.example.com", 993, use_ssl=True)
        result = client.connect("user@example.com", "password")

        assert result is True
        assert client.authenticated is True
        mock_connection.login.assert_called_once_with("user@example.com", "password")

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_connect_failure(self, mock_imap_ssl):
        """Test connection failure."""
        import imaplib

        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.side_effect = imaplib.IMAP4.error("Authentication failed")

        client = EmailClient("imap.example.com", 993, use_ssl=True)
        result = client.connect("user@example.com", "wrong_password")

        assert result is False
        assert client.authenticated is False

    def test_list_folders_not_authenticated(self):
        """Test list_folders when not authenticated."""
        client = EmailClient("imap.example.com", 993, use_ssl=True)
        folders = client.list_folders()
        assert folders == []

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_list_folders_success(self, mock_imap_ssl):
        """Test successful folder listing."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.return_value = None
        mock_connection.list.return_value = (
            "OK",
            [
                b'(\\HasNoChildren) "/" "INBOX"',
                b'(\\HasNoChildren) "/" "Sent"',
                b'(\\HasNoChildren) "/" "Trash"',
            ],
        )

        client = EmailClient("imap.example.com", 993, use_ssl=True)
        client.connect("user@example.com", "password")
        folders = client.list_folders()

        assert "INBOX" in folders
        assert "Sent" in folders
        assert "Trash" in folders

    def test_get_message_count_not_authenticated(self):
        """Test get_message_count when not authenticated."""
        client = EmailClient("imap.example.com", 993, use_ssl=True)
        count = client.get_message_count("INBOX")
        assert count == 0

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_get_message_count_success(self, mock_imap_ssl):
        """Test successful message count retrieval."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection.login.return_value = None
        mock_connection.select.return_value = ("OK", [b"42"])

        client = EmailClient("imap.example.com", 993, use_ssl=True)
        client.connect("user@example.com", "password")
        count = client.get_message_count("INBOX")

        assert count == 42
        mock_connection.select.assert_called_once_with("INBOX", readonly=True)

    def test_disconnect(self):
        """Test disconnection."""
        mock_connection = MagicMock()
        client = EmailClient("imap.example.com", 993, use_ssl=True)
        client.connection = mock_connection
        client.authenticated = True

        client.disconnect()

        mock_connection.close.assert_called_once()
        mock_connection.logout.assert_called_once()
        assert client.connection is None
        assert client.authenticated is False

    def test_context_manager(self):
        """Test context manager usage."""
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL") as mock_imap_ssl:
            mock_connection = MagicMock()
            mock_imap_ssl.return_value = mock_connection
            mock_connection.login.return_value = None

            with EmailClient("imap.example.com", 993, use_ssl=True) as client:
                client.connect("user@example.com", "password")
                assert client.authenticated is True

            mock_connection.close.assert_called_once()
            mock_connection.logout.assert_called_once()

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_connect_oauth2_success(self, mock_imap_ssl):
        """Test successful OAuth2 connection."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection
        mock_connection._new_tag.return_value = "A001"
        mock_connection.readline.side_effect = [
            b"+ \r\n",  # Server ready for auth string
            b"A001 OK authenticated\r\n",  # Success response
        ]

        mock_oauth2_handler = MagicMock(spec=OAuth2Handler)
        mock_oauth2_handler.get_access_token.return_value = ("access_token_123", "refresh_token_456")

        client = EmailClient("imap.gmail.com", 993, use_ssl=True)
        result = client.connect(
            "user@gmail.com", auth_method="oauth2", oauth2_handler=mock_oauth2_handler
        )

        assert result is True
        assert client.authenticated is True
        mock_oauth2_handler.get_access_token.assert_called_once_with("user@gmail.com")

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_connect_oauth2_no_handler(self, mock_imap_ssl):
        """Test OAuth2 connection without handler."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection

        client = EmailClient("imap.gmail.com", 993, use_ssl=True)
        result = client.connect("user@gmail.com", auth_method="oauth2")

        assert result is False
        assert client.authenticated is False

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_connect_oauth2_token_failure(self, mock_imap_ssl):
        """Test OAuth2 connection when token acquisition fails."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection

        mock_oauth2_handler = MagicMock(spec=OAuth2Handler)
        mock_oauth2_handler.get_access_token.side_effect = ValueError("Token acquisition failed")

        client = EmailClient("imap.gmail.com", 993, use_ssl=True)
        result = client.connect(
            "user@gmail.com", auth_method="oauth2", oauth2_handler=mock_oauth2_handler
        )

        assert result is False
        assert client.authenticated is False

    @patch("shadows_mail_tools.email_client.imaplib.IMAP4_SSL")
    def test_connect_basic_auth_no_password(self, mock_imap_ssl):
        """Test basic auth connection without password."""
        mock_connection = MagicMock()
        mock_imap_ssl.return_value = mock_connection

        client = EmailClient("imap.example.com", 993, use_ssl=True)
        result = client.connect("user@example.com", password=None, auth_method="basic")

        assert result is False
        assert client.authenticated is False
