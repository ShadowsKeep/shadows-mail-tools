"""Logging configuration for shadows-mail-tools."""
import logging
import logging.handlers
from pathlib import Path
from typing import Optional

from shadows_mail_tools.platform_utils import PlatformUtils


def setup_logging(
    log_level: int = logging.INFO,
    log_file: Optional[Path] = None,
    log_dir: Optional[Path] = None,
    max_bytes: int = 10 * 1024 * 1024,  # 10 MB
    backup_count: int = 5,
) -> None:
    """
    Configure logging to both console and file.

    Args:
        log_level: Logging level (default: INFO)
        log_file: Optional path to log file (default: ~/.shadows-mail-tools/logs/shadows-mail-tools.log)
        log_dir: Optional directory for log files (default: ~/.shadows-mail-tools/logs)
        max_bytes: Maximum size of log file before rotation (default: 10 MB)
        backup_count: Number of backup log files to keep (default: 5)
    """
    # Default log directory
    if log_dir is None:
        log_dir = Path.home() / ".shadows-mail-tools" / "logs"
    
    # Ensure log directory exists
    PlatformUtils.ensure_dir(log_dir)
    
    # Default log file path
    if log_file is None:
        log_file = log_dir / "shadows-mail-tools.log"
    
    # Create formatters
    detailed_formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    console_formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    
    # Get root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    
    # Remove existing handlers to avoid duplicates
    root_logger.handlers.clear()
    
    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_handler.setFormatter(console_formatter)
    root_logger.addHandler(console_handler)
    
    # File handler with rotation
    try:
        file_handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding='utf-8'
        )
        file_handler.setLevel(log_level)
        file_handler.setFormatter(detailed_formatter)
        root_logger.addHandler(file_handler)
        
        logger = logging.getLogger(__name__)
        logger.info(f"Logging to file: {log_file}")
    except Exception as e:
        # If file logging fails, log to console only
        logger = logging.getLogger(__name__)
        logger.warning(f"Failed to setup file logging: {e}. Logging to console only.")


def get_log_file_path(log_dir: Optional[Path] = None) -> Path:
    """
    Get the path to the current log file.

    Args:
        log_dir: Optional log directory (default: ~/.shadows-mail-tools/logs)

    Returns:
        Path to the log file
    """
    if log_dir is None:
        log_dir = Path.home() / ".shadows-mail-tools" / "logs"
    
    return log_dir / "shadows-mail-tools.log"
