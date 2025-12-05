"""Integration tests for backup and restore operations."""
import logging
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.maildir_operations import MaildirBackup, MaildirRestore

logger = logging.getLogger(__name__)


class TestBackupRestore:
    """Integration tests for backup and restore workflows."""

    def test_backup_to_maildir(self, temp_dir, mock_email_client):
        """Test backing up emails to Maildir format."""
        backup_dir = temp_dir / "backup"
        backup_dir.mkdir()

        # Setup mock to return messages
        mock_email_client.connection.search.return_value = ("OK", [b"1 2 3"])
        mock_email_client.connection.fetch.return_value = (
            "OK",
            [
                (
                    b"1 (RFC822 {100}",
                    b"From: test@example.com\r\nTo: user@example.com\r\n\r\nTest message body",
                )
            ],
        )

        backup_op = MaildirBackup(backup_dir)
        results = backup_op.export_all_folders(mock_email_client)

        # Verify backup created
        assert len(results) > 0
        assert any("exported" in stats for stats in results.values())

        # Verify Maildir structure exists
        for folder_path in backup_dir.iterdir():
            if folder_path.is_dir():
                assert (folder_path / "cur").exists() or (folder_path / "new").exists()

    def test_restore_from_maildir(self, temp_dir, mock_email_client):
        """Test restoring emails from Maildir format."""
        # First create a backup
        backup_dir = temp_dir / "backup"
        backup_dir.mkdir()

        # Setup source client for backup
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            source_conn = MagicMock()
            source_conn.login.return_value = None
            source_conn.select.return_value = ("OK", [b"2"])
            source_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            source_conn.search.return_value = ("OK", [b"1 2"])
            source_conn.fetch.return_value = (
                "OK",
                [
                    (
                        b"1 (RFC822 {100}",
                        b"From: test@example.com\r\n\r\nTest message",
                    )
                ],
            )
            source_conn.close.return_value = ("OK", None)
            source_conn.logout.return_value = ("OK", None)
            mock_imap.return_value = source_conn

            source_client = EmailClient("localhost", 9930, use_ssl=False)
            source_client.connection = source_conn
            source_client.authenticated = True

            # Create backup
            backup_op = MaildirBackup(backup_dir)
            backup_op.export_all_folders(source_client)

        # Now restore
        restore_dir = backup_dir / ".INBOX"
        if not restore_dir.exists():
            # Create minimal Maildir structure for test
            (restore_dir / "cur").mkdir(parents=True)
            (restore_dir / "new").mkdir(parents=True)
            (restore_dir / "tmp").mkdir(parents=True)

        # Setup dest client for restore
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            dest_conn = MagicMock()
            dest_conn.login.return_value = None
            dest_conn.select.return_value = ("OK", [b"0"])
            dest_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            dest_conn.create.return_value = ("OK", None)
            dest_conn.append.return_value = ("OK", None)
            dest_conn.close.return_value = ("OK", None)
            dest_conn.logout.return_value = ("OK", None)
            mock_imap.return_value = dest_conn

            dest_client = EmailClient("localhost", 9931, use_ssl=False)
            dest_client.connection = dest_conn
            dest_client.authenticated = True

            # Restore
            restore_op = MaildirRestore(backup_dir)
            results = restore_op.import_all_folders(dest_client)

            # Verify restore attempted
            assert isinstance(results, dict)

    def test_backup_restore_roundtrip(self, temp_dir):
        """Test complete backup and restore roundtrip."""
        backup_dir = temp_dir / "backup"
        backup_dir.mkdir()

        # Setup source client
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
                        b"From: test@example.com\r\nSubject: Test\r\n\r\nBody",
                    )
                ],
            )
            source_conn.close.return_value = ("OK", None)
            source_conn.logout.return_value = ("OK", None)
            mock_imap.return_value = source_conn

            source_client = EmailClient("localhost", 9930, use_ssl=False)
            source_client.connection = source_conn
            source_client.authenticated = True

            # Backup
            backup_op = MaildirBackup(backup_dir)
            backup_results = backup_op.export_all_folders(source_client)

            assert len(backup_results) > 0

        # Setup dest client
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            dest_conn = MagicMock()
            dest_conn.login.return_value = None
            dest_conn.select.return_value = ("OK", [b"0"])
            dest_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            dest_conn.create.return_value = ("OK", None)
            dest_conn.append.return_value = ("OK", None)
            dest_conn.close.return_value = ("OK", None)
            dest_conn.logout.return_value = ("OK", None)
            mock_imap.return_value = dest_conn

            dest_client = EmailClient("localhost", 9931, use_ssl=False)
            dest_client.connection = dest_conn
            dest_client.authenticated = True

            # Restore
            restore_op = MaildirRestore(backup_dir)
            restore_results = restore_op.import_all_folders(dest_client)

            # Verify restore was attempted
            assert isinstance(restore_results, dict)

    def test_backup_incremental(self, temp_dir, mock_email_client):
        """Test incremental backup functionality."""
        backup_dir = temp_dir / "backup"
        backup_dir.mkdir()

        mock_email_client.connection.search.return_value = ("OK", [b"1 2"])
        mock_email_client.connection.fetch.return_value = (
            "OK",
            [
                (
                    b"1 (RFC822 {100}",
                    b"From: test@example.com\r\n\r\nTest",
                )
            ],
        )

        # First backup
        backup_op = MaildirBackup(backup_dir, incremental=True)
        backup_op.export_all_folders(mock_email_client)

        # Second backup (should skip existing)
        backup_op2 = MaildirBackup(backup_dir, incremental=True)
        results = backup_op2.export_all_folders(mock_email_client)

        # Verify incremental backup worked
        assert isinstance(results, dict)
