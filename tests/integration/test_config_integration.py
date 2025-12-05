"""Integration tests for configuration loading."""
import logging
from pathlib import Path

import pytest

from shadows_mail_tools.config_loader import ConfigLoader, ConfigLoadError, ConfigValidationError
from shadows_mail_tools.config_schema import Config

logger = logging.getLogger(__name__)


class TestConfigIntegration:
    """Integration tests for configuration loading."""

    def test_load_config_from_file(self, temp_dir):
        """Test loading configuration from YAML file."""
        config_file = temp_dir / "config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 3
  checkpoint_interval: 30
notifications:
  discord_webhook_url: "https://discord.com/api/webhooks/test"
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

        loader = ConfigLoader(str(config_file))
        config = loader.load()

        assert config is not None
        assert config.settings.concurrency == 3
        assert len(config.accounts) == 1
        assert config.accounts[0].name == "test_account"

    def test_config_with_cli_overrides(self, temp_dir):
        """Test configuration with CLI overrides."""
        config_file = temp_dir / "config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 2
  checkpoint_interval: 60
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

        loader = ConfigLoader(str(config_file))
        config = loader.load()

        # Apply CLI override
        config.settings.concurrency = 5

        assert config.settings.concurrency == 5
        assert config.settings.checkpoint_interval == 60  # Unchanged

    def test_config_validation_errors(self, temp_dir):
        """Test configuration validation error handling."""
        config_file = temp_dir / "invalid_config.yaml"
        config_file.write_text(
            """
settings:
  concurrency: -1  # Invalid: negative
notifications: {}
retry: {}
accounts: []  # Invalid: empty accounts
"""
        )

        loader = ConfigLoader(str(config_file))

        with pytest.raises((ConfigValidationError, ValueError)):
            loader.load()

    def test_config_with_folder_mappings(self, temp_dir):
        """Test configuration with folder mappings."""
        config_file = temp_dir / "config_mappings.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 2
notifications: {}
retry: {}
folder_mappings:
  "INBOX.Sent": "Sent"
  "INBOX.Trash": "Trash"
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

        loader = ConfigLoader(str(config_file))
        config = loader.load()

        assert len(config.folder_mappings) == 2
        assert config.folder_mappings["INBOX.Sent"] == "Sent"
        assert config.folder_mappings["INBOX.Trash"] == "Trash"

    def test_config_with_domain_batching(self, temp_dir):
        """Test configuration with domain batching settings."""
        config_file = temp_dir / "config_batching.yaml"
        config_file.write_text(
            """
settings:
  concurrency: 3
notifications: {}
retry: {}
domain_batching:
  batch_size: 10
  domains:
    - example.com
    - test.com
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

        loader = ConfigLoader(str(config_file))
        config = loader.load()

        assert config.domain_batching is not None
        assert config.domain_batching.batch_size == 10
        assert len(config.domain_batching.domains) == 2
