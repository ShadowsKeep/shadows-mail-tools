"""Configuration loader for YAML configuration files."""
import logging
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from shadows_mail_tools.config_schema import (
    AccountConfig,
    Config,
    DomainBatchConfig,
    NotificationConfig,
    RetryConfig,
    Settings,
)

logger = logging.getLogger(__name__)


class ConfigLoadError(Exception):
    """Raised when configuration loading fails."""

    pass


class ConfigValidationError(Exception):
    """Raised when configuration validation fails."""

    pass


class ConfigLoader:
    """Loads and validates YAML configuration files."""

    def __init__(self, config_path: str):
        """
        Initialize the configuration loader.

        Args:
            config_path: Path to the YAML configuration file (relative or absolute)

        Raises:
            ConfigLoadError: If the configuration file cannot be found or read
        """
        self.config_path = Path(config_path)
        if not self.config_path.is_absolute():
            # Resolve relative to current working directory
            self.config_path = Path.cwd() / self.config_path

        if not self.config_path.exists():
            raise ConfigLoadError(f"Configuration file not found: {self.config_path}")

        if not self.config_path.is_file():
            raise ConfigLoadError(f"Configuration path is not a file: {self.config_path}")

        self._config: Optional[Config] = None

    def load(
        self,
        concurrency: Optional[int] = None,
        checkpoint_interval: Optional[int] = None,
    ) -> Config:
        """
        Load and validate configuration from YAML file.

        Args:
            concurrency: Optional command-line override for concurrency setting
            checkpoint_interval: Optional command-line override for checkpoint_interval setting

        Returns:
            Validated Config object

        Raises:
            ConfigLoadError: If configuration file cannot be parsed
            ConfigValidationError: If configuration validation fails
        """
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                raw_config = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ConfigLoadError(f"Failed to parse YAML file: {e}") from e
        except IOError as e:
            raise ConfigLoadError(f"Failed to read configuration file: {e}") from e

        if not isinstance(raw_config, dict):
            raise ConfigValidationError("Configuration file must contain a YAML dictionary")

        # Apply command-line overrides
        if concurrency is not None:
            if "settings" not in raw_config:
                raw_config["settings"] = {}
            raw_config["settings"]["concurrency"] = concurrency

        if checkpoint_interval is not None:
            if "settings" not in raw_config:
                raw_config["settings"] = {}
            raw_config["settings"]["checkpoint_interval"] = checkpoint_interval

        try:
            config = self._build_config(raw_config)
            self._config = config
            return config
        except (ValueError, KeyError, TypeError) as e:
            raise ConfigValidationError(f"Configuration validation failed: {e}") from e

    def _build_config(self, raw_config: Dict[str, Any]) -> Config:
        """
        Build Config object from raw dictionary.

        Args:
            raw_config: Raw configuration dictionary from YAML

        Returns:
            Validated Config object

        Raises:
            ConfigValidationError: If configuration structure is invalid
        """
        # Build settings with defaults
        settings_data = raw_config.get("settings", {})
        settings = Settings(
            concurrency=settings_data.get("concurrency", 3),
            checkpoint_interval=settings_data.get("checkpoint_interval", 100),
        )

        # Build notifications with defaults
        notifications_data = raw_config.get("notifications", {})
        notifications = NotificationConfig(
            discord_webhook_url=notifications_data.get("discord_webhook_url"),
        )

        # Build retry config with defaults
        retry_data = raw_config.get("retry", {})
        retry = RetryConfig(
            max_retries=retry_data.get("max_retries", 3),
            retry_delay=retry_data.get("retry_delay", 5),
            backoff_multiplier=retry_data.get("backoff_multiplier", 2.0),
        )

        # Build folder mappings
        folder_mappings = raw_config.get("folder_mappings", {})
        if not isinstance(folder_mappings, dict):
            raise ConfigValidationError("folder_mappings must be a dictionary")

        # Build accounts - required
        accounts_data = raw_config.get("accounts", [])
        if not isinstance(accounts_data, list):
            raise ConfigValidationError("accounts must be a list")

        if not accounts_data:
            raise ConfigValidationError("at least one account must be defined")

        accounts = []
        for idx, account_data in enumerate(accounts_data):
            if not isinstance(account_data, dict):
                raise ConfigValidationError(f"account at index {idx} must be a dictionary")

            try:
                account = AccountConfig(
                    name=account_data["name"],
                    source_host=account_data["source_host"],
                    source_port=account_data.get("source_port", 993),
                    source_username=account_data["source_username"],
                    source_password=account_data["source_password"],
                    dest_host=account_data["dest_host"],
                    dest_port=account_data.get("dest_port", 993),
                    dest_username=account_data["dest_username"],
                    dest_password=account_data["dest_password"],
                    source_use_ssl=account_data.get("source_use_ssl", True),
                    dest_use_ssl=account_data.get("dest_use_ssl", True),
                    domain=account_data.get("domain"),
                )
                accounts.append(account)
            except KeyError as e:
                raise ConfigValidationError(
                    f"account at index {idx} missing required field: {e}"
                ) from e

        # Build domain batching (optional)
        domain_batching = None
        if "domain_batching" in raw_config:
            domain_batch_data = raw_config["domain_batching"]
            if not isinstance(domain_batch_data, dict):
                raise ConfigValidationError("domain_batching must be a dictionary")

            domain_batching = DomainBatchConfig(
                batch_size=domain_batch_data.get("batch_size", 10),
                domains=domain_batch_data.get("domains", []),
            )

        return Config(
            settings=settings,
            notifications=notifications,
            retry=retry,
            folder_mappings=folder_mappings,
            accounts=accounts,
            domain_batching=domain_batching,
        )

    def validate(self) -> bool:
        """
        Validate the loaded configuration.

        Returns:
            True if configuration is valid

        Raises:
            ConfigValidationError: If configuration is invalid
        """
        if self._config is None:
            raise ConfigValidationError("Configuration not loaded. Call load() first.")

        # Validation is done during load(), so if we get here, config is valid
        return True
