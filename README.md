# Shadows Mail Tools

A comprehensive Python terminal dashboard for email migration, backup, restore, and synchronization with a modern, interactive interface built with Textual.

## Features

### Core Functionality

- **Interactive Terminal Dashboard** - Real-time migration monitoring with Textual framework
- **Email Migration** - Migrate emails between IMAP servers with folder structure preservation
- **Domain Batch Processing** - Process multiple accounts grouped by domain in parallel
- **Backup & Restore** - Export to Maildir++ format and restore with full metadata preservation
- **Synchronization** - One-way and incremental sync strategies between accounts
- **Checkpoint & Resume** - Automatic state persistence with resume capability after interruptions

### Security & Credentials

- **Multi-Source Credential Provider** - Load credentials from environment variables, encrypted files, or interactive prompts
- **AES-256 Encryption** - Secure credential storage using Fernet encryption
- **Windows Credential Manager** - Integration with Windows Credential Manager via keyring
- **OAuth2 Authentication** - Support for Gmail, Outlook, and Yahoo OAuth2 authentication

### Reliability & Monitoring

- **Discord Notifications** - Webhook notifications for account completion, batch completion, and errors
- **Rate Limit Detection** - Automatic detection and handling of IMAP rate limits
- **Retry Logic** - Configurable exponential backoff retry for transient errors
- **Error Classification** - Intelligent error classification (transient, permanent, rate_limit)

### Configuration & Customization

- **YAML Configuration** - Comprehensive YAML-based configuration with validation
- **Folder Mapping Presets** - Built-in presets for Gmail, Outlook, and Yahoo folder mappings
- **Command-Line Overrides** - Override configuration settings via CLI arguments
- **Cross-Platform Support** - Full Windows and Linux compatibility

## Installation

### Prerequisites

- Python 3.9 or higher
- pip

### Install Dependencies

```bash
pip install -r requirements.txt
```

### Install Package (Development)

```bash
pip install -e .
```

## Configuration

Create a configuration file at `~/.shadows-mail-tools/config.yaml` or specify a custom path with `--config`.

See `example_config.yaml` for a complete example. Key sections:

### Settings

```yaml
settings:
  concurrency: 3              # Number of domain batches to process in parallel
  checkpoint_interval: 30      # Checkpoint save interval in seconds
```

### Accounts

```yaml
accounts:
  - name: "account1"
    source_host: "imap.source.com"
    source_port: 993
    source_username: "user@source.com"
    source_password: "password"  # Or use credential references
    source_use_ssl: true
    dest_host: "imap.dest.com"
    dest_port: 993
    dest_username: "user@dest.com"
    dest_password: "password"
    dest_use_ssl: true
```

### Notifications

```yaml
notifications:
  discord_webhook_url: "https://discord.com/api/webhooks/your-webhook-url"
```

### Folder Mappings

```yaml
folder_mappings:
  "INBOX.Sent": "Sent"
  "INBOX.Trash": "Trash"
```

Or use presets for Gmail, Outlook, or Yahoo.

## Usage

### Interactive Dashboard

Launch the interactive terminal dashboard:

```bash
python -m shadows_mail_tools.cli dashboard
```

Or with a configuration file:

```bash
python -m shadows_mail_tools.cli dashboard --config /path/to/config.yaml
```

**Dashboard Controls:**
- `p` - Pause/Resume migration
- `s` - Stop migration gracefully
- `r` - Retry failed accounts
- `d` - Toggle between domain batch view and account view
- `q` - Quit application

### Migration Command

Migrate emails between accounts:

```bash
python -m shadows_mail_tools.cli migrate --config config.yaml
```

**Options:**
- `--config, -c` - Path to configuration file
- `--concurrency` - Override concurrency setting
- `--checkpoint-interval` - Override checkpoint interval
- `--resume` - Resume from last checkpoint
- `--migration-id` - Migration ID for checkpoint resume

**Example:**
```bash
python -m shadows_mail_tools.cli migrate \
  --config config.yaml \
  --concurrency 5 \
  --checkpoint-interval 60
```

### Backup Command

Backup emails to Maildir++ format:

```bash
python -m shadows_mail_tools.cli backup \
  --config config.yaml \
  --output-dir /path/to/backup \
  --account account1  # Optional: backup specific account
```

### Restore Command

Restore emails from Maildir++ format:

```bash
python -m shadows_mail_tools.cli restore \
  --config config.yaml \
  --input-dir /path/to/backup \
  --account account1  # Optional: restore specific account
```

### Sync Command

Synchronize emails between accounts:

```bash
python -m shadows_mail_tools.cli sync \
  --config config.yaml \
  --strategy incremental  # or "one-way" \
  --account account1  # Optional: sync specific account
```

## Credential Management

### Environment Variables

Set credentials using environment variables:

```bash
export SHADOWS_CRED_account1_USER="user@example.com"
export SHADOWS_CRED_account1_PASS="password"
```

### Encrypted Credential File

Store credentials in an encrypted file at `~/.shadows-mail-tools/credentials.enc`:

```bash
# Credentials are encrypted with AES-256 using a master password
# The master password is prompted once per session
```

### Windows Credential Manager

On Windows, credentials can be stored in Windows Credential Manager automatically.

### Credential References in Config

Use credential references in your config:

```yaml
accounts:
  - name: "account1"
    source_password: "${account1}"  # References credential provider
    dest_password: "${account1_dest}"
```

## Features in Detail

### Domain Batch Processing

Accounts are automatically grouped by source domain and processed in parallel batches. This helps:
- Respect rate limits per domain
- Process related accounts together
- Track progress per domain

### Checkpoint & Resume

Migration state is automatically saved every 30 seconds (configurable). If migration is interrupted:
- Resume from last checkpoint
- No duplicate messages
- Continue from exact point of interruption

### Folder Mapping

Built-in presets for common email providers:
- **Gmail**: Maps `[Gmail]/Sent Mail` → `Sent`
- **Outlook**: Maps `Sent Items` → `Sent`
- **Yahoo**: Maps provider-specific folders to standard names

Custom folder mappings can be defined per account or globally.

### OAuth2 Authentication

Support for OAuth2 authentication:
- Gmail (Google OAuth2)
- Outlook (Microsoft OAuth2)
- Yahoo (Yahoo OAuth2)

OAuth2 tokens are securely stored and automatically refreshed.

### Rate Limit Handling

Automatic detection and handling of IMAP rate limits:
- Detects rate limit errors
- Pauses affected domain batches
- Sends Discord notifications
- Resumes after cooldown period

### Notification Service

Discord webhook notifications for:
- Account completion
- Domain batch completion
- Critical errors
- Rate limit events

Notifications include retry logic with exponential backoff.

## Development

### Project Structure

```
shadows-mail-tools/
├── shadows_mail_tools/
│   ├── cli.py                    # Command-line interface
│   ├── dashboard.py              # Interactive terminal dashboard
│   ├── config_loader.py          # YAML configuration loader
│   ├── config_schema.py          # Configuration data models
│   ├── credential_provider.py   # Multi-source credential provider
│   ├── crypto_utils.py           # Encryption utilities
│   ├── domain_batch_processor.py # Domain batch processing
│   ├── email_client.py           # IMAP email client
│   ├── folder_mapping.py         # Folder mapping presets
│   ├── maildir_operations.py    # Maildir backup/restore
│   ├── migration.py              # Email migration logic
│   ├── notification_service.py  # Discord notifications
│   ├── oauth2_handler.py        # OAuth2 authentication
│   ├── platform_utils.py        # Cross-platform utilities
│   ├── state_manager.py         # Checkpoint state management
│   └── sync_operations.py       # Sync operations
├── tests/
│   ├── integration/             # Integration tests
│   └── fixtures/                # Test fixtures
└── requirements.txt
```

### Running Tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=shadows_mail_tools --cov-report=html

# Run integration tests
pytest tests/integration/

# Run specific test file
pytest tests/test_migration.py
```

### Code Quality

```bash
# Format code
black .

# Sort imports
isort .

# Lint
flake8 .
pylint shadows_mail_tools

# Type checking
mypy shadows_mail_tools
```

### Running Locally

```bash
# Activate virtual environment
source .venv/bin/activate  # Linux/Mac
.venv\Scripts\activate      # Windows

# Run CLI
python -m shadows_mail_tools.cli --help

# Run dashboard
python -m shadows_mail_tools.cli dashboard
```

## Testing

The project includes comprehensive test coverage:

- **Unit Tests** - Individual component testing
- **Integration Tests** - End-to-end workflow testing
- **Mock-based Testing** - No external dependencies required

Test coverage includes:
- Configuration loading and validation
- Credential provider (all sources)
- Email client operations
- Domain batch processing
- Backup and restore workflows
- Sync operations
- Checkpoint and resume
- Notification service
- OAuth2 authentication
- Cross-platform compatibility

## Architecture

### Components

1. **CLI** (`cli.py`) - Command-line interface using Click
2. **Dashboard** (`dashboard.py`) - Interactive Textual-based UI
3. **Email Client** (`email_client.py`) - IMAP operations with retry logic
4. **Migration** (`migration.py`) - Core migration logic
5. **Domain Batch Processor** (`domain_batch_processor.py`) - Parallel batch processing
6. **State Manager** (`state_manager.py`) - Checkpoint persistence
7. **Credential Provider** (`credential_provider.py`) - Multi-source credential loading
8. **Notification Service** (`notification_service.py`) - Discord webhooks
9. **Config Loader** (`config_loader.py`) - YAML configuration management

### Data Flow

1. **Configuration** → Loaded from YAML with validation
2. **Credentials** → Loaded from multiple sources (env, encrypted file, interactive)
3. **Domain Batching** → Accounts grouped by domain
4. **Migration** → Parallel processing with progress tracking
5. **State Persistence** → Checkpoints saved periodically
6. **Notifications** → Discord webhooks for events
7. **Dashboard** → Real-time UI updates

## Requirements

See `requirements.txt` for complete list. Key dependencies:

- `rich>=13.7.0` - Terminal formatting
- `textual>=0.45.0` - Terminal UI framework
- `click>=8.1.7` - CLI framework
- `pyyaml>=6.0.1` - YAML configuration
- `cryptography>=41.0.0` - Encryption
- `keyring>=24.3.0` - Windows Credential Manager
- `requests>=2.31.0` - HTTP requests
- `pytest>=7.4.3` - Testing framework

## License

MIT

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Run code quality checks
6. Submit a pull request

## Support

For issues, questions, or contributions, please open an issue on the repository.
