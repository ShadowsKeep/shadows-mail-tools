"""Tests for configuration loader."""
import tempfile
from pathlib import Path

import pytest
import yaml

from shadows_mail_tools.config_loader import (
    ConfigLoadError,
    ConfigLoader,
    ConfigValidationError,
)
from shadows_mail_tools.config_schema import Config


class TestConfigLoader:
    """Test cases for ConfigLoader."""

    def test_load_valid_config(self):
        """Test loading a valid configuration file."""
        config_data = {
            "settings": {"concurrency": 5, "checkpoint_interval": 200},
            "notifications": {"discord_webhook_url": "https://discord.com/webhook/123"},
            "retry": {"max_retries": 5, "retry_delay": 10, "backoff_multiplier": 2.5},
            "folder_mappings": {"INBOX": "Inbox", "Sent": "Sent Items"},
            "accounts": [
                {
                    "name": "test_account",
                    "source_host": "imap.source.com",
                    "source_port": 993,
                    "source_username": "user@source.com",
                    "source_password": "pass123",
                    "dest_host": "imap.dest.com",
                    "dest_port": 993,
                    "dest_username": "user@dest.com",
                    "dest_password": "pass456",
                }
            ],
            "domain_batching": {"batch_size": 20, "domains": ["example.com", "test.com"]},
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            config = loader.load()

            assert isinstance(config, Config)
            assert config.settings.concurrency == 5
            assert config.settings.checkpoint_interval == 200
            assert config.notifications.discord_webhook_url == "https://discord.com/webhook/123"
            assert config.retry.max_retries == 5
            assert config.retry.retry_delay == 10
            assert config.retry.backoff_multiplier == 2.5
            assert config.folder_mappings == {"INBOX": "Inbox", "Sent": "Sent Items"}
            assert len(config.accounts) == 1
            assert config.accounts[0].name == "test_account"
            assert config.accounts[0].source_host == "imap.source.com"
            assert config.domain_batching is not None
            assert config.domain_batching.batch_size == 20
            assert config.domain_batching.domains == ["example.com", "test.com"]
        finally:
            Path(temp_path).unlink()

    def test_load_config_with_defaults(self):
        """Test loading configuration with default values."""
        config_data = {
            "accounts": [
                {
                    "name": "test_account",
                    "source_host": "imap.source.com",
                    "source_username": "user@source.com",
                    "source_password": "pass123",
                    "dest_host": "imap.dest.com",
                    "dest_username": "user@dest.com",
                    "dest_password": "pass456",
                }
            ]
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            config = loader.load()

            assert config.settings.concurrency == 3  # default
            assert config.settings.checkpoint_interval == 100  # default
            assert config.notifications.discord_webhook_url is None  # default
            assert config.retry.max_retries == 3  # default
            assert config.retry.retry_delay == 5  # default
            assert config.retry.backoff_multiplier == 2.0  # default
            assert config.accounts[0].source_port == 993  # default
            assert config.accounts[0].dest_port == 993  # default
            assert config.accounts[0].source_use_ssl is True  # default
            assert config.accounts[0].dest_use_ssl is True  # default
        finally:
            Path(temp_path).unlink()

    def test_load_config_missing_required_account_fields(self):
        """Test loading configuration with missing required account fields."""
        config_data = {
            "accounts": [
                {
                    "name": "test_account",
                    "source_host": "imap.source.com",
                    # Missing required fields
                }
            ]
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            with pytest.raises(ConfigValidationError) as exc_info:
                loader.load()

            assert "missing required field" in str(exc_info.value).lower()
        finally:
            Path(temp_path).unlink()

    def test_load_config_no_accounts(self):
        """Test loading configuration with no accounts."""
        config_data = {"accounts": []}

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            with pytest.raises(ConfigValidationError) as exc_info:
                loader.load()

            assert "at least one account" in str(exc_info.value).lower()
        finally:
            Path(temp_path).unlink()

    def test_load_config_invalid_yaml(self):
        """Test loading invalid YAML file."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write("invalid: yaml: content: [")
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            with pytest.raises(ConfigLoadError) as exc_info:
                loader.load()

            assert "failed to parse" in str(exc_info.value).lower()
        finally:
            Path(temp_path).unlink()

    def test_load_config_file_not_found(self):
        """Test loading non-existent configuration file."""
        with pytest.raises(ConfigLoadError) as exc_info:
            ConfigLoader("nonexistent_config.yaml")

        assert "not found" in str(exc_info.value).lower()

    def test_load_config_with_cli_overrides(self):
        """Test loading configuration with command-line overrides."""
        config_data = {
            "settings": {"concurrency": 3, "checkpoint_interval": 100},
            "accounts": [
                {
                    "name": "test_account",
                    "source_host": "imap.source.com",
                    "source_username": "user@source.com",
                    "source_password": "pass123",
                    "dest_host": "imap.dest.com",
                    "dest_username": "user@dest.com",
                    "dest_password": "pass456",
                }
            ],
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            config = loader.load(concurrency=5, checkpoint_interval=200)

            # CLI overrides should take precedence
            assert config.settings.concurrency == 5
            assert config.settings.checkpoint_interval == 200
        finally:
            Path(temp_path).unlink()

    def test_load_config_relative_path(self):
        """Test loading configuration with relative path."""
        config_data = {
            "accounts": [
                {
                    "name": "test_account",
                    "source_host": "imap.source.com",
                    "source_username": "user@source.com",
                    "source_password": "pass123",
                    "dest_host": "imap.dest.com",
                    "dest_username": "user@dest.com",
                    "dest_password": "pass456",
                }
            ]
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.yaml"
            with open(config_path, "w") as f:
                yaml.dump(config_data, f)

            # Change to temp directory and use relative path
            original_cwd = Path.cwd()
            try:
                import os

                os.chdir(tmpdir)
                loader = ConfigLoader("config.yaml")
                config = loader.load()

                assert len(config.accounts) == 1
                assert config.accounts[0].name == "test_account"
            finally:
                os.chdir(original_cwd)

    def test_load_config_invalid_account_port(self):
        """Test loading configuration with invalid port numbers."""
        config_data = {
            "accounts": [
                {
                    "name": "test_account",
                    "source_host": "imap.source.com",
                    "source_port": 70000,  # Invalid port
                    "source_username": "user@source.com",
                    "source_password": "pass123",
                    "dest_host": "imap.dest.com",
                    "dest_port": 993,
                    "dest_username": "user@dest.com",
                    "dest_password": "pass456",
                }
            ]
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            with pytest.raises(ConfigValidationError) as exc_info:
                loader.load()

            assert "port" in str(exc_info.value).lower()
        finally:
            Path(temp_path).unlink()

    def test_load_config_invalid_settings(self):
        """Test loading configuration with invalid settings values."""
        config_data = {
            "settings": {"concurrency": 0, "checkpoint_interval": 100},  # Invalid concurrency
            "accounts": [
                {
                    "name": "test_account",
                    "source_host": "imap.source.com",
                    "source_username": "user@source.com",
                    "source_password": "pass123",
                    "dest_host": "imap.dest.com",
                    "dest_username": "user@dest.com",
                    "dest_password": "pass456",
                }
            ],
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            with pytest.raises(ConfigValidationError) as exc_info:
                loader.load()

            assert "concurrency" in str(exc_info.value).lower()
        finally:
            Path(temp_path).unlink()

    def test_load_config_multiple_accounts(self):
        """Test loading configuration with multiple accounts."""
        config_data = {
            "accounts": [
                {
                    "name": "account1",
                    "source_host": "imap.source1.com",
                    "source_username": "user1@source.com",
                    "source_password": "pass1",
                    "dest_host": "imap.dest1.com",
                    "dest_username": "user1@dest.com",
                    "dest_password": "pass1",
                },
                {
                    "name": "account2",
                    "source_host": "imap.source2.com",
                    "source_username": "user2@source.com",
                    "source_password": "pass2",
                    "dest_host": "imap.dest2.com",
                    "dest_username": "user2@dest.com",
                    "dest_password": "pass2",
                },
            ]
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            config = loader.load()

            assert len(config.accounts) == 2
            assert config.accounts[0].name == "account1"
            assert config.accounts[1].name == "account2"
        finally:
            Path(temp_path).unlink()

    def test_load_config_invalid_folder_mappings(self):
        """Test loading configuration with invalid folder_mappings type."""
        config_data = {
            "folder_mappings": "not_a_dict",  # Should be a dict
            "accounts": [
                {
                    "name": "test_account",
                    "source_host": "imap.source.com",
                    "source_username": "user@source.com",
                    "source_password": "pass123",
                    "dest_host": "imap.dest.com",
                    "dest_username": "user@dest.com",
                    "dest_password": "pass456",
                }
            ],
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            with pytest.raises(ConfigValidationError) as exc_info:
                loader.load()

            assert "folder_mappings" in str(exc_info.value).lower()
        finally:
            Path(temp_path).unlink()

    def test_validate_before_load(self):
        """Test that validate() raises error if config not loaded."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump({"accounts": []}, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            with pytest.raises(ConfigValidationError) as exc_info:
                loader.validate()

            assert "not loaded" in str(exc_info.value).lower()
        finally:
            Path(temp_path).unlink()

    def test_validate_after_load(self):
        """Test that validate() returns True after successful load."""
        config_data = {
            "accounts": [
                {
                    "name": "test_account",
                    "source_host": "imap.source.com",
                    "source_username": "user@source.com",
                    "source_password": "pass123",
                    "dest_host": "imap.dest.com",
                    "dest_username": "user@dest.com",
                    "dest_password": "pass456",
                }
            ]
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            loader.load()
            assert loader.validate() is True
        finally:
            Path(temp_path).unlink()

    def test_load_config_without_domain_batching(self):
        """Test loading configuration without domain_batching section."""
        config_data = {
            "accounts": [
                {
                    "name": "test_account",
                    "source_host": "imap.source.com",
                    "source_username": "user@source.com",
                    "source_password": "pass123",
                    "dest_host": "imap.dest.com",
                    "dest_username": "user@dest.com",
                    "dest_password": "pass456",
                }
            ]
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            config = loader.load()

            assert config.domain_batching is None
        finally:
            Path(temp_path).unlink()

    def test_load_config_invalid_account_type(self):
        """Test loading configuration with invalid account type."""
        config_data = {"accounts": ["not_a_dict"]}  # Should be list of dicts

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_data, f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            with pytest.raises(ConfigValidationError) as exc_info:
                loader.load()

            assert "must be a dictionary" in str(exc_info.value).lower()
        finally:
            Path(temp_path).unlink()

    def test_load_config_invalid_yaml_structure(self):
        """Test loading configuration that is not a dictionary."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(["not", "a", "dict"], f)
            temp_path = f.name

        try:
            loader = ConfigLoader(temp_path)
            with pytest.raises(ConfigValidationError) as exc_info:
                loader.load()

            assert "must contain a yaml dictionary" in str(exc_info.value).lower()
        finally:
            Path(temp_path).unlink()
