"""Tests for CLI."""
import pytest

try:
    from shadows_mail_tools.cli import cli, dashboard

    CLI_AVAILABLE = True
except ImportError:
    CLI_AVAILABLE = False

from unittest.mock import patch


@pytest.mark.skipif(not CLI_AVAILABLE, reason="CLI dependencies not available")
class TestCLI:
    """Test cases for CLI."""

    def test_cli_group(self):
        """Test CLI group creation."""
        assert cli is not None

    @patch("shadows_mail_tools.cli.run_dashboard")
    def test_dashboard_command(self, mock_run_dashboard):
        """Test dashboard command."""
        dashboard()
        mock_run_dashboard.assert_called_once()

    @patch("shadows_mail_tools.cli.run_dashboard")
    def test_dashboard_command_keyboard_interrupt(self, mock_run_dashboard):
        """Test dashboard command with keyboard interrupt."""
        import sys
        from io import StringIO

        mock_run_dashboard.side_effect = KeyboardInterrupt()

        # Capture stdout
        old_stdout = sys.stdout
        sys.stdout = StringIO()

        try:
            dashboard()
            output = sys.stdout.getvalue()
            assert "Dashboard closed" in output or "closed" in output.lower()
        finally:
            sys.stdout = old_stdout
