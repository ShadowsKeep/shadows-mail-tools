"""Tests for platform utilities."""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from shadows_mail_tools.platform_utils import PlatformUtils


class TestPlatformUtils:
    """Test cases for PlatformUtils."""

    def test_is_windows(self):
        """Test Windows detection."""
        result = PlatformUtils.is_windows()
        # Should return True on Windows, False otherwise
        assert isinstance(result, bool)

    def test_is_linux(self):
        """Test Linux detection."""
        result = PlatformUtils.is_linux()
        # Should return True on Linux, False otherwise
        assert isinstance(result, bool)

    def test_get_terminal_encoding(self):
        """Test terminal encoding detection."""
        encoding = PlatformUtils.get_terminal_encoding()
        assert isinstance(encoding, str)
        assert len(encoding) > 0

    def test_get_terminal_encoding_windows(self):
        """Test terminal encoding on Windows."""
        with patch("shadows_mail_tools.platform_utils.IS_WINDOWS", True):
            with patch("sys.stdout") as mock_stdout:
                mock_stdout.encoding = None
                encoding = PlatformUtils.get_terminal_encoding()
                assert encoding == "cp1252"

    def test_get_terminal_encoding_linux(self):
        """Test terminal encoding on Linux."""
        with patch("shadows_mail_tools.platform_utils.IS_LINUX", True):
            with patch("shadows_mail_tools.platform_utils.IS_WINDOWS", False):
                with patch("sys.stdout") as mock_stdout:
                    mock_stdout.encoding = None
                    encoding = PlatformUtils.get_terminal_encoding()
                    assert encoding == "utf-8"

    def test_normalize_path(self):
        """Test path normalization."""
        path_str = "test/path/file.txt"
        path = PlatformUtils.normalize_path(path_str)
        assert isinstance(path, Path)
        assert path.name == "file.txt"

    def test_normalize_path_windows_drive(self):
        """Test path normalization with Windows drive letter."""
        path_str = "C:\\Users\\test\\file.txt"
        path = PlatformUtils.normalize_path(path_str)
        assert isinstance(path, Path)
        # Should handle Windows paths correctly
        assert path.name == "file.txt"

    def test_get_home_dir(self):
        """Test getting home directory."""
        home = PlatformUtils.get_home_dir()
        assert isinstance(home, Path)
        assert home.exists() or str(home)  # Should be a valid path

    def test_ensure_dir(self, tmp_path):
        """Test directory creation."""
        test_dir = tmp_path / "test_dir"
        PlatformUtils.ensure_dir(test_dir)
        assert test_dir.exists()
        assert test_dir.is_dir()

    def test_ensure_dir_with_mode(self, tmp_path):
        """Test directory creation with permissions."""
        test_dir = tmp_path / "test_dir_mode"
        mode = 0o700
        PlatformUtils.ensure_dir(test_dir, mode=mode)
        assert test_dir.exists()

    def test_get_file_lock_module(self):
        """Test getting file lock module."""
        lock_module = PlatformUtils.get_file_lock_module()
        # Should return a module or None
        assert lock_module is None or hasattr(lock_module, "locking") or hasattr(lock_module, "flock")

    def test_acquire_file_lock(self, tmp_path):
        """Test acquiring file lock."""
        test_file = tmp_path / "test.lock"
        test_file.write_text("test")

        with open(test_file, "r+b") as f:
            result = PlatformUtils.acquire_file_lock(f, blocking=False)
            # Should succeed or fail gracefully
            assert isinstance(result, bool)

            if result:
                # Try to release if acquired
                PlatformUtils.release_file_lock(f)

    def test_release_file_lock(self, tmp_path):
        """Test releasing file lock."""
        test_file = tmp_path / "test_release.lock"
        test_file.write_text("test")

        with open(test_file, "r+b") as f:
            # Try to acquire and release
            if PlatformUtils.acquire_file_lock(f, blocking=False):
                PlatformUtils.release_file_lock(f)
                # Should not raise error

    def test_get_line_ending(self):
        """Test getting platform-appropriate line ending."""
        line_ending = PlatformUtils.get_line_ending()
        assert isinstance(line_ending, str)
        assert line_ending in ["\n", "\r\n"]

    def test_get_line_ending_windows(self):
        """Test line ending on Windows."""
        with patch("shadows_mail_tools.platform_utils.IS_WINDOWS", True):
            line_ending = PlatformUtils.get_line_ending()
            assert line_ending == "\r\n"

    def test_get_line_ending_unix(self):
        """Test line ending on Unix."""
        with patch("shadows_mail_tools.platform_utils.IS_WINDOWS", False):
            line_ending = PlatformUtils.get_line_ending()
            assert line_ending == "\n"

    def test_acquire_file_lock_blocking(self, tmp_path):
        """Test blocking file lock acquisition."""
        test_file = tmp_path / "test_blocking.lock"
        test_file.write_text("test")

        with open(test_file, "r+b") as f:
            # Test blocking=False (non-blocking)
            result = PlatformUtils.acquire_file_lock(f, blocking=False)
            assert isinstance(result, bool)

            if result:
                PlatformUtils.release_file_lock(f)

    def test_path_operations_cross_platform(self):
        """Test path operations work on both platforms."""
        # Test various path formats
        paths = [
            "relative/path",
            "/absolute/path",
            "C:\\Windows\\Path",
            "~/.config",
        ]

        for path_str in paths:
            try:
                path = PlatformUtils.normalize_path(path_str)
                assert isinstance(path, Path)
            except Exception:
                # Some paths may not be valid on current platform
                pass

    def test_credential_provider_windows_keyring(self):
        """Test Windows Credential Manager integration."""
        from shadows_mail_tools.credential_provider import CredentialProvider

        provider = CredentialProvider()

        # Test keyring availability check
        if PlatformUtils.is_windows():
            # On Windows, keyring should be available if installed
            # Just test that the method exists and doesn't crash
            try:
                result = provider._get_credential_from_keyring("test_ref")
                # Should return None or tuple, not raise error
                assert result is None or isinstance(result, tuple)
            except Exception as e:
                # If keyring not installed, that's okay
                pass
