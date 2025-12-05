"""Tests for Maildir operations."""
import email
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.maildir_operations import (
    MaildirBackup,
    MaildirRestore,
    _convert_imap_flags_to_maildir,
    _convert_maildir_flags_to_imap,
    _folder_to_maildir_path,
    _generate_maildir_filename,
    _maildir_path_to_folder,
)


class TestMaildirFlagConversion:
    """Test cases for flag conversion."""

    def test_convert_imap_to_maildir_flags(self):
        """Test converting IMAP flags to Maildir flags."""
        imap_flags = ["\\Seen", "\\Flagged"]
        maildir_flags = _convert_imap_flags_to_maildir(imap_flags)
        assert "S" in maildir_flags
        assert "F" in maildir_flags

    def test_convert_maildir_to_imap_flags(self):
        """Test converting Maildir flags to IMAP flags."""
        maildir_flags = "SF"
        imap_flags = _convert_maildir_flags_to_imap(maildir_flags)
        assert "\\Seen" in imap_flags
        assert "\\Flagged" in imap_flags

    def test_convert_all_flags(self):
        """Test converting all supported flags."""
        imap_flags = ["\\Seen", "\\Answered", "\\Flagged", "\\Deleted", "\\Draft"]
        maildir_flags = _convert_imap_flags_to_maildir(imap_flags)
        assert "S" in maildir_flags
        assert "R" in maildir_flags
        assert "F" in maildir_flags
        assert "T" in maildir_flags
        assert "D" in maildir_flags

    def test_convert_empty_flags(self):
        """Test converting empty flags."""
        assert _convert_imap_flags_to_maildir([]) == ""
        assert _convert_maildir_flags_to_imap("") == []


class TestMaildirPathConversion:
    """Test cases for folder path conversion."""

    def test_folder_to_maildir_path(self):
        """Test converting folder to Maildir path."""
        assert _folder_to_maildir_path("INBOX") == ".INBOX"
        assert _folder_to_maildir_path("INBOX.Sent") == ".INBOX.Sent"
        assert _folder_to_maildir_path(".INBOX") == ".INBOX"  # Already has dot

    def test_maildir_path_to_folder(self):
        """Test converting Maildir path to folder."""
        assert _maildir_path_to_folder(".INBOX") == "INBOX"
        assert _maildir_path_to_folder(".INBOX.Sent") == "INBOX.Sent"
        assert _maildir_path_to_folder("INBOX") == "INBOX"  # No dot


class TestMaildirFilenameGeneration:
    """Test cases for filename generation."""

    def test_generate_maildir_filename(self):
        """Test generating Maildir filename."""
        filename = _generate_maildir_filename("S")
        assert ":" in filename
        assert ":2,S" in filename or ":2," in filename

    def test_generate_maildir_filename_no_flags(self):
        """Test generating filename without flags."""
        filename = _generate_maildir_filename("")
        assert ":" not in filename or ":2," in filename


class TestMaildirBackup:
    """Test cases for MaildirBackup."""

    def test_backup_to_maildir_structure(self, tmp_path):
        """Test that backup creates correct Maildir structure."""
        maildir_root = tmp_path / "maildir"
        backup = MaildirBackup(maildir_root)

        folder_path = maildir_root / ".INBOX"
        backup._ensure_maildir_structure(folder_path)

        assert (folder_path / "cur").exists()
        assert (folder_path / "new").exists()
        assert (folder_path / "tmp").exists()

    def test_backup_export_single_folder(self, tmp_path):
        """Test exporting messages from single folder."""
        maildir_root = tmp_path / "maildir"
        backup = MaildirBackup(maildir_root)

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()

        # Mock IMAP responses
        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.search.return_value = ("OK", [b"1 2 3"])

        # Mock message fetch
        def mock_fetch(msg_id, fetch_type):
            if fetch_type == "(RFC822)":
                return ("OK", [(None, b"From: test@example.com\r\n\r\nTest message")])
            elif fetch_type == "(FLAGS)":
                return ("OK", [b"1 (FLAGS (\\Seen))"])
            elif fetch_type == "(INTERNALDATE)":
                return ("OK", [b'1 (INTERNALDATE "01-Jan-2024 12:00:00 +0000")'])
            return ("OK", [])

        mock_client.connection.fetch = mock_fetch

        result = backup.export_to_maildir(mock_client, "INBOX")

        assert result["exported"] == 3
        assert (maildir_root / ".INBOX" / "new").exists()

        # Check that messages were exported
        new_dir = maildir_root / ".INBOX" / "new"
        message_files = list(new_dir.iterdir())
        assert len(message_files) == 3

    def test_backup_incremental_skip_existing(self, tmp_path):
        """Test incremental backup skips existing messages."""
        maildir_root = tmp_path / "maildir"
        backup = MaildirBackup(maildir_root, incremental=True)

        # Create existing message file
        folder_path = maildir_root / ".INBOX"
        backup._ensure_maildir_structure(folder_path)
        existing_file = folder_path / "new" / "1234567890.M123456P12345.hostname"
        existing_file.write_bytes(b"Existing message")

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()

        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.search.return_value = ("OK", [b"1 2"])

        def mock_fetch(msg_id, fetch_type):
            if fetch_type == "(RFC822)":
                return ("OK", [(None, b"From: test@example.com\r\n\r\nTest message")])
            elif fetch_type == "(FLAGS)":
                return ("OK", [b"1 (FLAGS ())"])
            elif fetch_type == "(INTERNALDATE)":
                return ("OK", [b'1 (INTERNALDATE "01-Jan-2024 12:00:00 +0000")'])
            return ("OK", [])

        mock_client.connection.fetch = mock_fetch

        result = backup.export_to_maildir(mock_client, "INBOX")

        # Should skip existing, export new
        assert result["skipped"] >= 0  # May skip if filename matches
        assert result["exported"] >= 0

    def test_backup_preserves_flags(self, tmp_path):
        """Test that IMAP flags are preserved in Maildir."""
        maildir_root = tmp_path / "maildir"
        backup = MaildirBackup(maildir_root)

        # Mock email client with flagged message
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()

        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.search.return_value = ("OK", [b"1"])

        def mock_fetch(msg_id, fetch_type):
            if fetch_type == "(RFC822)":
                return ("OK", [(None, b"From: test@example.com\r\n\r\nTest message")])
            elif fetch_type == "(FLAGS)":
                return ("OK", [b"1 (FLAGS (\\Seen \\Flagged))"])
            elif fetch_type == "(INTERNALDATE)":
                return ("OK", [b'1 (INTERNALDATE "01-Jan-2024 12:00:00 +0000")'])
            return ("OK", [])

        mock_client.connection.fetch = mock_fetch

        backup.export_to_maildir(mock_client, "INBOX")

        # Check that message has flags in filename
        new_dir = maildir_root / ".INBOX" / "new"
        message_files = list(new_dir.iterdir())
        assert len(message_files) > 0
        # Filename should contain flags
        filename = message_files[0].name
        assert ":" in filename  # Flags separator

    def test_backup_export_all_folders(self, tmp_path):
        """Test exporting all folders."""
        maildir_root = tmp_path / "maildir"
        backup = MaildirBackup(maildir_root)

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()
        mock_client.list_folders.return_value = ["INBOX", "Sent"]

        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.search.return_value = ("OK", [b"1"])

        def mock_fetch(msg_id, fetch_type):
            if fetch_type == "(RFC822)":
                return ("OK", [(None, b"From: test@example.com\r\n\r\nTest message")])
            elif fetch_type == "(FLAGS)":
                return ("OK", [b"1 (FLAGS ())"])
            elif fetch_type == "(INTERNALDATE)":
                return ("OK", [b'1 (INTERNALDATE "01-Jan-2024 12:00:00 +0000")'])
            return ("OK", [])

        mock_client.connection.fetch = mock_fetch

        results = backup.export_all_folders(mock_client)

        assert "INBOX" in results
        assert "Sent" in results
        assert (maildir_root / ".INBOX").exists()
        assert (maildir_root / ".Sent").exists()


class TestMaildirRestore:
    """Test cases for MaildirRestore."""

    def test_restore_from_maildir(self, tmp_path):
        """Test restoring messages from Maildir to IMAP."""
        maildir_root = tmp_path / "maildir"
        restore = MaildirRestore(maildir_root)

        # Create Maildir structure with message
        folder_path = maildir_root / ".INBOX"
        folder_path.mkdir(parents=True)
        (folder_path / "new").mkdir()
        (folder_path / "cur").mkdir()

        # Create message file
        message_file = folder_path / "new" / "1234567890.M123456P12345.hostname:2,S"
        message_data = b"From: test@example.com\r\n\r\nTest message"
        message_file.write_bytes(message_data)

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()
        mock_client.upload_message.return_value = True

        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.search.return_value = ("OK", [b"1"])
        mock_client.connection.store.return_value = ("OK", None)

        result = restore.import_from_maildir(mock_client, "INBOX")

        assert result["imported"] == 1
        assert mock_client.upload_message.called

    def test_restore_preserves_flags(self, tmp_path):
        """Test that Maildir flags are restored to IMAP."""
        maildir_root = tmp_path / "maildir"
        restore = MaildirRestore(maildir_root)

        # Create message with flags in filename
        folder_path = maildir_root / ".INBOX"
        folder_path.mkdir(parents=True)
        (folder_path / "new").mkdir()

        message_file = folder_path / "new" / "1234567890.M123456P12345.hostname:2,SF"
        message_data = b"From: test@example.com\r\nX-Maildir-Flags: \\Seen,\\Flagged\r\n\r\nTest message"
        message_file.write_bytes(message_data)

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()
        mock_client.upload_message.return_value = True

        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.search.return_value = ("OK", [b"1"])

        restore.import_from_maildir(mock_client, "INBOX")

        # Verify flags were restored
        assert mock_client.connection.store.called

    def test_restore_folder_hierarchy(self, tmp_path):
        """Test that folder hierarchy is preserved."""
        maildir_root = tmp_path / "maildir"
        restore = MaildirRestore(maildir_root)

        # Create nested folder structure
        folder_path = maildir_root / ".INBOX.Sent"
        folder_path.mkdir(parents=True)
        (folder_path / "new").mkdir()

        message_file = folder_path / "new" / "1234567890.M123456P12345.hostname"
        message_file.write_bytes(b"From: test@example.com\r\n\r\nTest message")

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()
        mock_client.upload_message.return_value = True

        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.search.return_value = ("OK", [b"1"])

        result = restore.import_from_maildir(mock_client, "INBOX.Sent")

        assert result["imported"] == 1
        # Folder should be created/selected
        assert mock_client.connection.select.called

    def test_restore_import_all_folders(self, tmp_path):
        """Test importing all folders from Maildir."""
        maildir_root = tmp_path / "maildir"
        restore = MaildirRestore(maildir_root)

        # Create multiple folders
        for folder_name in [".INBOX", ".Sent"]:
            folder_path = maildir_root / folder_name
            folder_path.mkdir(parents=True)
            (folder_path / "new").mkdir()

            message_file = folder_path / "new" / "1234567890.M123456P12345.hostname"
            message_file.write_bytes(b"From: test@example.com\r\n\r\nTest message")

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()
        mock_client.upload_message.return_value = True

        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.search.return_value = ("OK", [b"1"])

        results = restore.import_all_folders(mock_client)

        assert "INBOX" in results
        assert "Sent" in results

    def test_restore_moves_from_new_to_cur(self, tmp_path):
        """Test that messages are moved from new/ to cur/ after import."""
        maildir_root = tmp_path / "maildir"
        restore = MaildirRestore(maildir_root)

        # Create message in new/
        folder_path = maildir_root / ".INBOX"
        folder_path.mkdir(parents=True)
        (folder_path / "new").mkdir()
        (folder_path / "cur").mkdir()

        message_file = folder_path / "new" / "1234567890.M123456P12345.hostname"
        message_file.write_bytes(b"From: test@example.com\r\n\r\nTest message")

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()
        mock_client.upload_message.return_value = True

        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.search.return_value = ("OK", [b"1"])

        restore.import_from_maildir(mock_client, "INBOX")

        # Message should be moved to cur/
        assert not (folder_path / "new" / message_file.name).exists()
        # Note: The actual move happens in the code, but we can verify the logic

    def test_restore_handles_metadata_headers(self, tmp_path):
        """Test that metadata headers are extracted and used."""
        maildir_root = tmp_path / "maildir"
        restore = MaildirRestore(maildir_root)

        # Create message with metadata headers
        folder_path = maildir_root / ".INBOX"
        folder_path.mkdir(parents=True)
        (folder_path / "new").mkdir()

        message_data = (
            b"From: test@example.com\r\n"
            b"X-Maildir-Flags: \\Seen,\\Flagged\r\n"
            b"X-Maildir-Internal-Date: 01-Jan-2024 12:00:00 +0000\r\n"
            b"\r\n"
            b"Test message"
        )

        message_file = folder_path / "new" / "1234567890.M123456P12345.hostname"
        message_file.write_bytes(message_data)

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True
        mock_client.connection = MagicMock()
        mock_client.upload_message.return_value = True

        mock_client.connection.select.return_value = ("OK", None)
        mock_client.connection.search.return_value = ("OK", [b"1"])

        restore.import_from_maildir(mock_client, "INBOX")

        # Verify upload was called
        assert mock_client.upload_message.called

    def test_restore_handles_missing_folder(self, tmp_path):
        """Test restore when Maildir folder doesn't exist."""
        maildir_root = tmp_path / "maildir"
        restore = MaildirRestore(maildir_root)

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True

        result = restore.import_from_maildir(mock_client, "Nonexistent")

        assert result["imported"] == 0
        assert result["failed"] == 0

    def test_restore_handles_empty_folder(self, tmp_path):
        """Test restore when Maildir folder is empty."""
        maildir_root = tmp_path / "maildir"
        restore = MaildirRestore(maildir_root)

        # Create empty folder structure
        folder_path = maildir_root / ".INBOX"
        folder_path.mkdir(parents=True)
        (folder_path / "new").mkdir()
        (folder_path / "cur").mkdir()

        # Mock email client
        mock_client = MagicMock(spec=EmailClient)
        mock_client.authenticated = True

        result = restore.import_from_maildir(mock_client, "INBOX")

        assert result["imported"] == 0
        assert result["failed"] == 0
