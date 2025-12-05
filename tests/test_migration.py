"""Tests for EmailMigration."""
from unittest.mock import MagicMock

from shadows_mail_tools.email_client import EmailClient
from shadows_mail_tools.migration import EmailMigration


class TestEmailMigration:
    """Test cases for EmailMigration."""

    def test_init(self):
        """Test EmailMigration initialization."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)

        migration = EmailMigration(source_client, dest_client)

        assert migration.source_client == source_client
        assert migration.dest_client == dest_client
        assert migration.progress_callback is None
        assert migration.migrated_count == 0
        assert migration.failed_count == 0
        assert migration.errors == []

    def test_init_with_callback(self):
        """Test EmailMigration initialization with progress callback."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        callback = MagicMock()

        migration = EmailMigration(source_client, dest_client, progress_callback=callback)

        assert migration.progress_callback == callback

    def test_migrate_folder_no_messages(self):
        """Test migration when no messages are found."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.get_message_count.return_value = 0
        source_client.fetch_messages.return_value = []

        migration = EmailMigration(source_client, dest_client)
        result = migration.migrate_folder("INBOX", "INBOX")

        assert result["total"] == 0
        assert result["migrated"] == 0
        assert result["failed"] == 0
        assert result["errors"] == []

    def test_migrate_folder_success(self):
        """Test successful folder migration."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.get_message_count.return_value = 2
        source_client.fetch_messages.return_value = [
            (b"1", b"Message 1 data"),
            (b"2", b"Message 2 data"),
        ]
        dest_client.upload_message.return_value = True

        migration = EmailMigration(source_client, dest_client)
        result = migration.migrate_folder("INBOX", "INBOX")

        assert result["total"] == 2
        assert result["migrated"] == 2
        assert result["failed"] == 0
        assert dest_client.upload_message.call_count == 2

    def test_migrate_folder_with_failures(self):
        """Test migration with some failures."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.get_message_count.return_value = 2
        source_client.fetch_messages.return_value = [
            (b"1", b"Message 1 data"),
            (b"2", b"Message 2 data"),
        ]
        dest_client.upload_message.side_effect = [True, False]

        migration = EmailMigration(source_client, dest_client)
        result = migration.migrate_folder("INBOX", "INBOX")

        assert result["total"] == 2
        assert result["migrated"] == 1
        assert result["failed"] == 1
        assert len(result["errors"]) == 1

    def test_migrate_folder_with_limit(self):
        """Test migration with message limit."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.get_message_count.return_value = 10
        source_client.fetch_messages.return_value = [
            (b"1", b"Message 1 data"),
            (b"2", b"Message 2 data"),
        ]
        dest_client.upload_message.return_value = True

        migration = EmailMigration(source_client, dest_client)
        result = migration.migrate_folder("INBOX", "INBOX", limit=2)

        assert result["total"] == 2
        assert result["migrated"] == 2
        source_client.fetch_messages.assert_called_once_with("INBOX", limit=2)

    def test_migrate_folder_with_progress_callback(self):
        """Test migration with progress callback."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.get_message_count.return_value = 2
        source_client.fetch_messages.return_value = [
            (b"1", b"Message 1 data"),
            (b"2", b"Message 2 data"),
        ]
        dest_client.upload_message.return_value = True

        callback = MagicMock()

        migration = EmailMigration(source_client, dest_client, progress_callback=callback)
        result = migration.migrate_folder("INBOX", "INBOX")

        assert callback.called
        assert result["migrated"] == 2

    def test_migrate_all_folders(self):
        """Test migrating all folders."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.list_folders.return_value = ["INBOX", "Sent"]
        source_client.get_message_count.side_effect = [5, 3]
        source_client.fetch_messages.side_effect = [
            [(b"1", b"Message 1"), (b"2", b"Message 2")],
            [(b"3", b"Message 3")],
        ]
        dest_client.upload_message.return_value = True

        migration = EmailMigration(source_client, dest_client)
        result = migration.migrate_all_folders()

        assert result["folders"] == 2
        assert result["migrated"] == 3
        assert result["failed"] == 0

    def test_migrate_all_folders_with_mapping(self):
        """Test migrating all folders with folder mapping."""
        source_client = MagicMock(spec=EmailClient)
        dest_client = MagicMock(spec=EmailClient)
        source_client.list_folders.return_value = ["INBOX", "Sent"]
        source_client.get_message_count.side_effect = [2, 1]
        source_client.fetch_messages.side_effect = [
            [(b"1", b"Message 1")],
            [(b"2", b"Message 2")],
        ]
        dest_client.upload_message.return_value = True

        folder_mapping = {"INBOX": "INBOX", "Sent": "Sent Items"}

        migration = EmailMigration(source_client, dest_client)
        result = migration.migrate_all_folders(folder_mapping=folder_mapping)

        assert result["folders"] == 2
        # Verify folder mapping was used
        dest_client.upload_message.assert_any_call("INBOX", b"Message 1")
        dest_client.upload_message.assert_any_call("Sent Items", b"Message 2")
