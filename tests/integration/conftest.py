"""Pytest fixtures for integration tests."""
import json
import logging
import tempfile
from pathlib import Path
from typing import Dict, List
from unittest.mock import MagicMock, Mock, patch

import pytest

from shadows_mail_tools.config_schema import AccountConfig, Config, NotificationConfig, RetryConfig, Settings
from shadows_mail_tools.domain_batch_processor import DomainBatchProcessor
from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.notification_service import NotificationService
from shadows_mail_tools.state_manager import StateManager

logger = logging.getLogger(__name__)


@pytest.fixture
def temp_dir():
    """Create a temporary directory for test files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def mock_imap_connection():
    """Create a mock IMAP connection."""
    mock_conn = MagicMock()
    mock_conn.login.return_value = None
    mock_conn.select.return_value = ("OK", [b"10"])  # 10 messages
    mock_conn.list.return_value = (
        "OK",
        [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren) "/" "Sent"',
            b'(\\HasNoChildren) "/" "Trash"',
        ],
    )
    mock_conn.search.return_value = ("OK", [b"1 2 3 4 5 6 7 8 9 10"])
    mock_conn.fetch.return_value = (
        "OK",
        [
            (
                b"1 (RFC822 {100}",
                b"From: test@example.com\r\nTo: user@example.com\r\n\r\nTest message",
            )
        ],
    )
    mock_conn.append.return_value = ("OK", None)
    mock_conn.create.return_value = ("OK", None)
    mock_conn.close.return_value = ("OK", None)
    mock_conn.logout.return_value = ("OK", None)
    return mock_conn


@pytest.fixture
def mock_email_client(mock_imap_connection):
    """Create a mock EmailClient."""
    with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
        mock_imap.return_value = mock_imap_connection
        client = EmailClient("localhost", 9930, use_ssl=False)
        client.connection = mock_imap_connection
        client.authenticated = True
        yield client


@pytest.fixture
def test_accounts():
    """Create test account configurations."""
    return [
        AccountConfig(
            name="account1",
            source_host="localhost",
            source_port=9930,
            source_username="user1@example.com",
            source_password="pass1",
            dest_host="localhost",
            dest_port=9931,
            dest_username="user1@dest.com",
            dest_password="pass1",
            source_use_ssl=False,
            dest_use_ssl=False,
        ),
        AccountConfig(
            name="account2",
            source_host="localhost",
            source_port=9930,
            source_username="user2@example.com",
            source_password="pass2",
            dest_host="localhost",
            dest_port=9931,
            dest_username="user2@dest.com",
            dest_password="pass2",
            source_use_ssl=False,
            dest_use_ssl=False,
        ),
        AccountConfig(
            name="account3",
            source_host="localhost",
            source_port=9930,
            source_username="user3@test.com",
            source_password="pass3",
            dest_host="localhost",
            dest_port=9931,
            dest_username="user3@dest.com",
            dest_password="pass3",
            source_use_ssl=False,
            dest_use_ssl=False,
        ),
    ]


@pytest.fixture
def test_config(test_accounts):
    """Create test configuration."""
    return Config(
        settings=Settings(concurrency=2, checkpoint_interval=30),
        notifications=NotificationConfig(discord_webhook_url="https://discord.com/api/webhooks/test"),
        retry=RetryConfig(max_retries=3, retry_delay=5, backoff_multiplier=2.0),
        folder_mappings={"INBOX.Sent": "Sent", "INBOX.Trash": "Trash"},
        accounts=test_accounts,
    )


@pytest.fixture
def mock_notification_service():
    """Create a mock notification service."""
    with patch("shadows_mail_tools.notification_service.requests.post") as mock_post:
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {"id": "123"}
        service = NotificationService("https://discord.com/api/webhooks/test")
        yield service


@pytest.fixture
def mock_state_manager(temp_dir):
    """Create a mock state manager."""
    state_dir = temp_dir / "state"
    state_dir.mkdir()
    return StateManager(migration_id="test_migration", state_dir=state_dir, checkpoint_interval=1)


@pytest.fixture
def sample_messages():
    """Create sample email messages for testing."""
    return [
        (
            b"1",
            b"From: sender1@example.com\r\nTo: user@example.com\r\nSubject: Test 1\r\n\r\nBody 1",
        ),
        (
            b"2",
            b"From: sender2@example.com\r\nTo: user@example.com\r\nSubject: Test 2\r\n\r\nBody 2",
        ),
        (
            b"3",
            b"From: sender3@example.com\r\nTo: user@example.com\r\nSubject: Test 3\r\n\r\nBody 3",
        ),
    ]
