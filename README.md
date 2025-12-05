# Shadows Mail Tools

A Python terminal dashboard for email migration with a modern, interactive interface.

## Features

- Interactive terminal dashboard using Textual
- Email migration between IMAP servers
- Real-time progress tracking
- Email validation and error handling
- Comprehensive logging

## Installation

```bash
pip install -r requirements.txt
```

## Usage

```bash
shadows-mail
```

Or:

```bash
python -m shadows_mail_tools.cli
```

## Development

### Running Tests

```bash
pytest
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

## License

MIT

