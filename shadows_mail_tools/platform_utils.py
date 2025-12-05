"""Cross-platform utilities for Linux and Windows compatibility."""
import logging
import sys
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Platform detection
IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")


class PlatformUtils:
    """Cross-platform utility functions."""

    @staticmethod
    def is_windows() -> bool:
        """
        Check if running on Windows.

        Returns:
            True if Windows, False otherwise
        """
        return IS_WINDOWS

    @staticmethod
    def is_linux() -> bool:
        """
        Check if running on Linux.

        Returns:
            True if Linux, False otherwise
        """
        return IS_LINUX

    @staticmethod
    def get_terminal_encoding() -> str:
        """
        Get terminal encoding for the current platform.

        Returns:
            Encoding string (UTF-8 on Linux, CP1252 on Windows, or system default)
        """
        # Try to get encoding from stdout
        encoding = sys.stdout.encoding if sys.stdout else None

        if encoding:
            return encoding

        # Platform-specific defaults
        if IS_WINDOWS:
            # Windows default encoding (CP1252 for Western European)
            return "cp1252"
        else:
            # Linux/Unix default to UTF-8
            return "utf-8"

    @staticmethod
    def normalize_path(path: str) -> Path:
        """
        Normalize a path string to a Path object, handling platform differences.

        Args:
            path: Path string (may include drive letters on Windows)

        Returns:
            Path object
        """
        return Path(path).resolve()

    @staticmethod
    def get_home_dir() -> Path:
        """
        Get user home directory in a cross-platform way.

        Returns:
            Path to home directory
        """
        return Path.home()

    @staticmethod
    def ensure_dir(path: Path, mode: Optional[int] = None) -> None:
        """
        Ensure directory exists with optional permissions.

        Args:
            path: Directory path
            mode: Optional permissions mode (Unix only)
        """
        path.mkdir(parents=True, exist_ok=True)

        if mode and not IS_WINDOWS:
            # Set permissions on Unix systems
            import stat

            try:
                path.chmod(mode)
            except OSError as e:
                logger.warning(f"Could not set permissions on {path}: {e}")

    @staticmethod
    def get_file_lock_module():
        """
        Get the appropriate file locking module for the current platform.

        Returns:
            Locking module (fcntl on Unix, msvcrt on Windows) or None
        """
        if IS_WINDOWS:
            try:
                import msvcrt

                return msvcrt
            except ImportError:
                logger.warning("msvcrt not available for file locking")
                return None
        else:
            try:
                import fcntl

                return fcntl
            except ImportError:
                logger.warning("fcntl not available for file locking")
                return None

    @staticmethod
    def acquire_file_lock(file_handle, blocking: bool = False) -> bool:
        """
        Acquire a file lock in a cross-platform way.

        Args:
            file_handle: File handle to lock
            blocking: Whether to block waiting for lock (default: False)

        Returns:
            True if lock acquired, False otherwise
        """
        lock_module = PlatformUtils.get_file_lock_module()
        if not lock_module:
            return True  # Continue without locking if not available

        try:
            if IS_WINDOWS:
                # Windows: msvcrt.locking
                # LK_NBLCK = non-blocking, LK_LOCK = blocking
                lock_type = lock_module.LK_NBLCK if not blocking else lock_module.LK_LOCK
                lock_module.locking(file_handle.fileno(), lock_type, 1)
            else:
                # Unix: fcntl.flock
                lock_flags = lock_module.LOCK_EX
                if not blocking:
                    lock_flags |= lock_module.LOCK_NB
                lock_module.flock(file_handle.fileno(), lock_flags)
            return True
        except (IOError, OSError) as e:
            logger.warning(f"Failed to acquire file lock: {e}")
            return False

    @staticmethod
    def release_file_lock(file_handle) -> None:
        """
        Release a file lock in a cross-platform way.

        Args:
            file_handle: File handle to unlock
        """
        lock_module = PlatformUtils.get_file_lock_module()
        if not lock_module:
            return

        try:
            if IS_WINDOWS:
                # Windows: unlock
                lock_module.locking(file_handle.fileno(), lock_module.LK_UNLCK, 1)
            else:
                # Unix: unlock
                lock_module.flock(file_handle.fileno(), lock_module.LOCK_UN)
        except (IOError, OSError) as e:
            logger.warning(f"Failed to release file lock: {e}")

    @staticmethod
    def get_line_ending() -> str:
        """
        Get platform-appropriate line ending.

        Returns:
            Line ending string (\r\n on Windows, \n on Unix)
        """
        return "\r\n" if IS_WINDOWS else "\n"
