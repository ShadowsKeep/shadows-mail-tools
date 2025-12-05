"""Configuration schema definitions for email migration tool."""
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class Settings:
    """Application settings configuration."""

    concurrency: int = 3
    checkpoint_interval: int = 100

    def __post_init__(self):
        """Validate settings values."""
        if self.concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        if self.checkpoint_interval < 1:
            raise ValueError("checkpoint_interval must be at least 1")


@dataclass
class NotificationConfig:
    """Notification configuration (Discord webhooks)."""

    discord_webhook_url: Optional[str] = None

    def __post_init__(self):
        """Validate notification configuration."""
        if self.discord_webhook_url and not isinstance(self.discord_webhook_url, str):
            raise ValueError("discord_webhook_url must be a string")


@dataclass
class RetryConfig:
    """Retry policy configuration."""

    max_retries: int = 3
    retry_delay: int = 5
    backoff_multiplier: float = 2.0

    def __post_init__(self):
        """Validate retry configuration."""
        if self.max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        if self.retry_delay < 0:
            raise ValueError("retry_delay must be non-negative")
        if self.backoff_multiplier < 1.0:
            raise ValueError("backoff_multiplier must be at least 1.0")


@dataclass
class AccountConfig:
    """Account configuration for email migration."""

    name: str
    source_host: str
    source_port: int
    source_username: str
    source_password: str
    dest_host: str
    dest_port: int
    dest_username: str
    dest_password: str
    source_use_ssl: bool = True
    dest_use_ssl: bool = True
    domain: Optional[str] = None

    def __post_init__(self):
        """Validate account configuration."""
        if not self.name:
            raise ValueError("account name is required")
        if not self.source_host:
            raise ValueError("source_host is required")
        if not self.dest_host:
            raise ValueError("dest_host is required")
        if not self.source_username:
            raise ValueError("source_username is required")
        if not self.dest_username:
            raise ValueError("dest_username is required")
        if not self.source_password:
            raise ValueError("source_password is required")
        if not self.dest_password:
            raise ValueError("dest_password is required")
        if self.source_port < 1 or self.source_port > 65535:
            raise ValueError("source_port must be between 1 and 65535")
        if self.dest_port < 1 or self.dest_port > 65535:
            raise ValueError("dest_port must be between 1 and 65535")


@dataclass
class DomainBatchConfig:
    """Domain batching configuration."""

    batch_size: int = 10
    domains: List[str] = field(default_factory=list)

    def __post_init__(self):
        """Validate domain batch configuration."""
        if self.batch_size < 1:
            raise ValueError("batch_size must be at least 1")


@dataclass
class Config:
    """Main configuration object."""

    settings: Settings
    notifications: NotificationConfig
    retry: RetryConfig
    folder_mappings: Dict[str, str] = field(default_factory=dict)
    accounts: List[AccountConfig] = field(default_factory=list)
    domain_batching: Optional[DomainBatchConfig] = None

    def __post_init__(self):
        """Validate main configuration."""
        if not self.accounts:
            raise ValueError("at least one account must be defined")
