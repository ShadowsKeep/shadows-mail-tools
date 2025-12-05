"""Tests for folder mapping."""
import pytest

from shadows_mail_tools.folder_mapping import (
    FOLDER_MAPPING_PRESETS,
    FolderMapping,
)


class TestFolderMappingPresets:
    """Test cases for folder mapping presets."""

    def test_gmail_preset_exists(self):
        """Test that Gmail preset exists."""
        assert "gmail" in FOLDER_MAPPING_PRESETS
        assert "[Gmail]/Sent Mail" in FOLDER_MAPPING_PRESETS["gmail"]
        assert FOLDER_MAPPING_PRESETS["gmail"]["[Gmail]/Sent Mail"] == "Sent"

    def test_outlook_preset_exists(self):
        """Test that Outlook preset exists."""
        assert "outlook" in FOLDER_MAPPING_PRESETS
        assert "Sent Items" in FOLDER_MAPPING_PRESETS["outlook"]
        assert FOLDER_MAPPING_PRESETS["outlook"]["Sent Items"] == "Sent"

    def test_yahoo_preset_exists(self):
        """Test that Yahoo preset exists."""
        assert "yahoo" in FOLDER_MAPPING_PRESETS
        assert "Bulk Mail" in FOLDER_MAPPING_PRESETS["yahoo"]
        assert FOLDER_MAPPING_PRESETS["yahoo"]["Bulk Mail"] == "Spam"


class TestFolderMapping:
    """Test cases for FolderMapping class."""

    def test_init_no_preset(self):
        """Test initialization without preset."""
        mapping = FolderMapping()
        assert mapping.preset is None
        assert len(mapping.get_all_mappings()) == 0

    def test_init_with_gmail_preset(self):
        """Test initialization with Gmail preset."""
        mapping = FolderMapping(preset="gmail")
        assert mapping.preset == "gmail"
        assert len(mapping.get_all_mappings()) > 0

    def test_map_folder_gmail_sent(self):
        """Test mapping Gmail Sent Mail folder."""
        mapping = FolderMapping(preset="gmail")
        result = mapping.map_folder("[Gmail]/Sent Mail")
        assert result == "Sent"

    def test_map_folder_gmail_all_mail(self):
        """Test mapping Gmail All Mail folder."""
        mapping = FolderMapping(preset="gmail")
        result = mapping.map_folder("[Gmail]/All Mail")
        assert result == "Archive"

    def test_map_folder_outlook_sent_items(self):
        """Test mapping Outlook Sent Items folder."""
        mapping = FolderMapping(preset="outlook")
        result = mapping.map_folder("Sent Items")
        assert result == "Sent"

    def test_map_folder_outlook_deleted_items(self):
        """Test mapping Outlook Deleted Items folder."""
        mapping = FolderMapping(preset="outlook")
        result = mapping.map_folder("Deleted Items")
        assert result == "Trash"

    def test_map_folder_yahoo_bulk_mail(self):
        """Test mapping Yahoo Bulk Mail folder."""
        mapping = FolderMapping(preset="yahoo")
        result = mapping.map_folder("Bulk Mail")
        assert result == "Spam"

    def test_map_folder_case_insensitive(self):
        """Test case-insensitive folder matching."""
        mapping = FolderMapping(preset="gmail")
        # Test various case combinations
        assert mapping.map_folder("[Gmail]/Sent Mail") == "Sent"
        assert mapping.map_folder("[gmail]/sent mail") == "Sent"
        assert mapping.map_folder("[GMAIL]/SENT MAIL") == "Sent"
        assert mapping.map_folder("[Gmail]/SENT Mail") == "Sent"

    def test_map_folder_unmapped(self):
        """Test mapping unmapped folder returns original name."""
        mapping = FolderMapping(preset="gmail")
        result = mapping.map_folder("Custom Folder")
        assert result == "Custom Folder"

    def test_custom_mapping_override_preset(self):
        """Test that custom mappings override preset."""
        mapping = FolderMapping(
            preset="gmail", custom_mappings={"[Gmail]/Sent Mail": "Sent Items"}
        )
        result = mapping.map_folder("[Gmail]/Sent Mail")
        assert result == "Sent Items"  # Custom override, not preset "Sent"

    def test_custom_mapping_only(self):
        """Test mapping with only custom mappings, no preset."""
        custom = {"Custom Folder": "Mapped Folder"}
        mapping = FolderMapping(custom_mappings=custom)
        assert mapping.map_folder("Custom Folder") == "Mapped Folder"
        assert mapping.map_folder("Other Folder") == "Other Folder"

    def test_add_custom_mapping(self):
        """Test adding custom mapping dynamically."""
        mapping = FolderMapping(preset="gmail")
        mapping.add_custom_mapping("Test Folder", "Mapped Test")
        assert mapping.map_folder("Test Folder") == "Mapped Test"

    def test_clear_custom_mappings(self):
        """Test clearing custom mappings."""
        mapping = FolderMapping(
            preset="gmail", custom_mappings={"Test Folder": "Mapped Test"}
        )
        assert mapping.map_folder("Test Folder") == "Mapped Test"

        mapping.clear_custom_mappings()
        # Custom mapping should be gone
        assert mapping.map_folder("Test Folder") == "Test Folder"
        # Preset mappings should still work
        assert mapping.map_folder("[Gmail]/Sent Mail") == "Sent"

    def test_get_all_mappings(self):
        """Test getting all mappings."""
        mapping = FolderMapping(preset="gmail")
        all_mappings = mapping.get_all_mappings()
        assert isinstance(all_mappings, dict)
        assert len(all_mappings) > 0
        # Keys should be normalized (lowercase)
        assert "[gmail]/sent mail" in all_mappings

    def test_unknown_preset(self):
        """Test handling of unknown preset."""
        mapping = FolderMapping(preset="unknown_provider")
        # Should not raise error, just log warning
        assert mapping.preset == "unknown_provider"
        assert len(mapping.get_all_mappings()) == 0

    def test_from_config(self):
        """Test creating FolderMapping from config."""
        mapping = FolderMapping.from_config(
            preset="gmail", custom_mappings={"Custom": "Mapped"}
        )
        assert mapping.preset == "gmail"
        assert mapping.map_folder("[Gmail]/Sent Mail") == "Sent"
        assert mapping.map_folder("Custom") == "Mapped"

    def test_get_available_presets(self):
        """Test getting list of available presets."""
        presets = FolderMapping.get_available_presets()
        assert isinstance(presets, list)
        assert "gmail" in presets
        assert "outlook" in presets
        assert "yahoo" in presets

    def test_empty_folder_name(self):
        """Test handling of empty folder name."""
        mapping = FolderMapping(preset="gmail")
        result = mapping.map_folder("")
        assert result == ""

    def test_none_folder_name(self):
        """Test handling of None folder name."""
        mapping = FolderMapping(preset="gmail")
        result = mapping.map_folder(None)
        assert result is None

    def test_custom_mapping_case_insensitive(self):
        """Test that custom mappings are also case-insensitive."""
        mapping = FolderMapping(custom_mappings={"Test Folder": "Mapped"})
        assert mapping.map_folder("Test Folder") == "Mapped"
        assert mapping.map_folder("test folder") == "Mapped"
        assert mapping.map_folder("TEST FOLDER") == "Mapped"

    def test_multiple_custom_mappings(self):
        """Test multiple custom mappings."""
        custom = {
            "Folder1": "Mapped1",
            "Folder2": "Mapped2",
            "Folder3": "Mapped3",
        }
        mapping = FolderMapping(custom_mappings=custom)
        assert mapping.map_folder("Folder1") == "Mapped1"
        assert mapping.map_folder("Folder2") == "Mapped2"
        assert mapping.map_folder("Folder3") == "Mapped3"

    def test_preset_with_custom_overrides(self):
        """Test preset with multiple custom overrides."""
        mapping = FolderMapping(
            preset="gmail",
            custom_mappings={
                "[Gmail]/Sent Mail": "Sent Items",  # Override preset
                "Custom Folder": "Mapped Custom",  # New mapping
            },
        )
        # Override should work
        assert mapping.map_folder("[Gmail]/Sent Mail") == "Sent Items"
        # New custom mapping should work
        assert mapping.map_folder("Custom Folder") == "Mapped Custom"
        # Other preset mappings should still work
        assert mapping.map_folder("[Gmail]/All Mail") == "Archive"


class TestFolderMappingIntegration:
    """Integration tests for folder mapping with migration."""

    def test_migration_with_folder_mapping(self):
        """Test that EmailMigration can use FolderMapping."""
        from shadows_mail_tools.migration import EmailMigration

        # Create mock clients
        from unittest.mock import MagicMock

        source_client = MagicMock()
        dest_client = MagicMock()

        migration = EmailMigration(source_client, dest_client)

        # Create folder mapping
        folder_mapping = FolderMapping(preset="gmail")

        # migrate_all_folders should accept FolderMapping
        source_client.list_folders.return_value = []
        result = migration.migrate_all_folders(folder_mapping=folder_mapping)
        assert result["folders"] == 0

    def test_migration_with_folder_mapping_dict(self):
        """Test that EmailMigration still works with dict mapping."""
        from shadows_mail_tools.migration import EmailMigration

        # Create mock clients
        from unittest.mock import MagicMock

        source_client = MagicMock()
        dest_client = MagicMock()

        migration = EmailMigration(source_client, dest_client)

        # migrate_all_folders should accept dict
        folder_mapping = {"Source": "Dest"}
        source_client.list_folders.return_value = []
        result = migration.migrate_all_folders(folder_mapping=folder_mapping)
        assert result["folders"] == 0
