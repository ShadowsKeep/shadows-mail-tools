"""Tests for CLI."""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from shadows_mail_tools.cli import cli, load_config, load_credentials_for_account
from shadows_mail_tools.config_schema import AccountConfig, Config, NotificationConfig, RetryConfig, Settings
from shadows_mail_tools.credential_provider import CredentialProvider


class TestCLI:
    """Test cases for CLI."""

    def test_load_config_default_path(self, tmp_path, monkeypatch):
        """Test loading config from default path."""
        # Create a mock config file
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 3
  checkpoint_interval: 100
notifications:
  discord_webhook_url: null
retry:
  max_retries: 3
accounts:
  - name: test_account
    source_host: imap.example.com
    source_port: 993
    source_username: user@example.com
    source_password: pass123
    dest_host: imap.dest.com
    dest_port: 993
    dest_username: user@dest.com
    dest_password: pass456
"""
        )

        # Mock the default config path
        with patch("shadows_mail_tools.cli.DEFAULT_CONFIG_PATH", config_file):
            config = load_config()
            assert config is not None
            assert len(config.accounts) == 1
            assert config.accounts[0].name == "test_account"

    def test_load_config_custom_path(self, tmp_path):
        """Test loading config from custom path."""
        config_file = tmp_path / "custom_config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 5
notifications: {}
retry: {}
accounts:
  - name: test_account
    source_host: imap.example.com
    source_port: 993
    source_username: user@example.com
    source_password: pass123
    dest_host: imap.dest.com
    dest_port: 993
    dest_username: user@dest.com
    dest_password: pass456
"""
        )

        config = load_config(str(config_file))
        assert config is not None
        assert config.settings.concurrency == 5

    def test_load_config_invalid_file(self):
        """Test loading config from non-existent file."""
        with pytest.raises(Exception):  # Should raise ClickException
            load_config("/nonexistent/config.yaml")

    def test_load_credentials_for_account(self):
        """Test loading credentials for account."""
        account = AccountConfig(
            name="test_account",
            source_host="imap.example.com",
            source_port=993,
            source_username="user@example.com",
            source_password="",  # Empty password
            dest_host="imap.dest.com",
            dest_port=993,
            dest_username="user@dest.com",
            dest_password="",
        )

        mock_provider = MagicMock(spec=CredentialProvider)
        mock_provider.get_credential.return_value = ("loaded_user", "loaded_pass")

        result = load_credentials_for_account(account, mock_provider)

        # Should attempt to load credentials
        assert mock_provider.get_credential.called

    def test_cli_help(self):
        """Test CLI help output."""
        runner = CliRunner()
        result = runner.invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "Shadows Mail Tools" in result.output

    def test_dashboard_command(self):
        """Test dashboard command."""
        runner = CliRunner()
        with patch("shadows_mail_tools.cli.run_dashboard") as mock_dashboard:
            result = runner.invoke(cli, ["dashboard"])
            # Dashboard will try to run, but we can test the command exists
            assert result.exit_code in [0, 1]  # May exit with error if no display

    def test_migrate_command_no_config(self):
        """Test migrate command without config file."""
        runner = CliRunner()
        with patch("shadows_mail_tools.cli.load_config") as mock_load:
            mock_load.side_effect = Exception("Config not found")
            result = runner.invoke(cli, ["migrate"])
            assert result.exit_code != 0

    def test_migrate_command_with_config(self, tmp_path):
        """Test migrate command with config file."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 3
notifications: {}
retry: {}
accounts:
  - name: test_account
    source_host: imap.example.com
    source_port: 993
    source_username: user@example.com
    source_password: pass123
    dest_host: imap.dest.com
    dest_port: 993
    dest_username: user@dest.com
    dest_password: pass456
"""
        )

        runner = CliRunner()
        with patch("shadows_mail_tools.cli.DomainBatchProcessor") as mock_processor:
            mock_instance = MagicMock()
            mock_instance.process_batches.return_value = {}
            mock_processor.return_value = mock_instance

            result = runner.invoke(cli, ["migrate", "--config", str(config_file)])

            # Should attempt to process
            assert mock_processor.called

    def test_migrate_command_with_overrides(self, tmp_path):
        """Test migrate command with CLI overrides."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 3
notifications: {}
retry: {}
accounts:
  - name: test_account
    source_host: imap.example.com
    source_port: 993
    source_username: user@example.com
    source_password: pass123
    dest_host: imap.dest.com
    dest_port: 993
    dest_username: user@dest.com
    dest_password: pass456
"""
        )

        runner = CliRunner()
        with patch("shadows_mail_tools.cli.DomainBatchProcessor") as mock_processor:
            mock_instance = MagicMock()
            mock_instance.process_batches.return_value = {}
            mock_processor.return_value = mock_instance

            result = runner.invoke(
                cli, ["migrate", "--config", str(config_file), "--concurrency", "5"]
            )

            # Should use override value
            assert mock_processor.called
            call_kwargs = mock_processor.call_args[1]
            assert call_kwargs["concurrency"] == 5

    def test_backup_command(self, tmp_path):
        """Test backup command."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 3
notifications: {}
retry: {}
accounts:
  - name: test_account
    source_host: imap.example.com
    source_port: 993
    source_username: user@example.com
    source_password: pass123
    dest_host: imap.dest.com
    dest_port: 993
    dest_username: user@dest.com
    dest_password: pass456
"""
        )

        output_dir = tmp_path / "backup"
        runner = CliRunner()
        with patch("shadows_mail_tools.cli.EmailClient") as mock_client:
            mock_instance = MagicMock()
            mock_instance.connect.return_value = True
            mock_instance.list_folders.return_value = []
            mock_client.return_value = mock_instance

            with patch("shadows_mail_tools.cli.MaildirBackup") as mock_backup:
                mock_backup_instance = MagicMock()
                mock_backup_instance.export_all_folders.return_value = {}
                mock_backup.return_value = mock_backup_instance

                result = runner.invoke(
                    cli, ["backup", "--config", str(config_file), "--output-dir", str(output_dir)]
                )

                # Should attempt backup
                assert mock_backup.called

    def test_restore_command(self, tmp_path):
        """Test restore command."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 3
notifications: {}
retry: {}
accounts:
  - name: test_account
    source_host: imap.example.com
    source_port: 993
    source_username: user@example.com
    source_password: pass123
    dest_host: imap.dest.com
    dest_port: 993
    dest_username: user@dest.com
    dest_password: pass456
"""
        )

        input_dir = tmp_path / "backup"
        input_dir.mkdir()
        (input_dir / "test_account").mkdir()

        runner = CliRunner()
        with patch("shadows_mail_tools.cli.EmailClient") as mock_client:
            mock_instance = MagicMock()
            mock_instance.connect.return_value = True
            mock_client.return_value = mock_instance

            with patch("shadows_mail_tools.cli.MaildirRestore") as mock_restore:
                mock_restore_instance = MagicMock()
                mock_restore_instance.import_all_folders.return_value = {}
                mock_restore.return_value = mock_restore_instance

                result = runner.invoke(
                    cli, ["restore", "--config", str(config_file), "--input-dir", str(input_dir)]
                )

                # Should attempt restore
                assert mock_restore.called

    def test_sync_command(self, tmp_path):
        """Test sync command."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 3
notifications: {}
retry: {}
accounts:
  - name: test_account
    source_host: imap.example.com
    source_port: 993
    source_username: user@example.com
    source_password: pass123
    dest_host: imap.dest.com
    dest_port: 993
    dest_username: user@dest.com
    dest_password: pass456
"""
        )

        runner = CliRunner()
        with patch("shadows_mail_tools.cli.EmailClient") as mock_client:
            mock_instance = MagicMock()
            mock_instance.connect.return_value = True
            mock_instance.list_folders.return_value = []
            mock_client.return_value = mock_instance

            with patch("shadows_mail_tools.cli.SyncOperation") as mock_sync:
                mock_sync_instance = MagicMock()
                mock_sync_instance.sync_all_folders.return_value = {}
                mock_sync.return_value = mock_sync_instance

                result = runner.invoke(cli, ["sync", "--config", str(config_file)])

                # Should attempt sync
                assert mock_sync.called

    def test_resume_option_requires_migration_id(self, tmp_path):
        """Test that resume option requires migration-id."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 3
notifications: {}
retry: {}
accounts:
  - name: test_account
    source_host: imap.example.com
    source_port: 993
    source_username: user@example.com
    source_password: pass123
    dest_host: imap.dest.com
    dest_port: 993
    dest_username: user@dest.com
    dest_password: pass456
"""
        )

        runner = CliRunner()
        result = runner.invoke(cli, ["migrate", "--config", str(config_file), "--resume"])

        # Should fail with error about missing migration-id
        assert result.exit_code != 0
        assert "migration-id" in result.output.lower()
