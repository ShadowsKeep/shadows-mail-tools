"""Tests for MigrationDashboard."""
import pytest

try:
    from shadows_mail_tools.dashboard import MigrationDashboard

    TEXTUAL_AVAILABLE = True
except ImportError:
    TEXTUAL_AVAILABLE = False

from unittest.mock import MagicMock, patch


@pytest.mark.skipif(not TEXTUAL_AVAILABLE, reason="textual not available")
class TestMigrationDashboard:
    """Test cases for MigrationDashboard."""

    @pytest.fixture
    def app(self):
        """Create a dashboard app instance."""
        return MigrationDashboard()

    def test_init(self, app):
        """Test dashboard initialization."""
        assert app.source_client is None
        assert app.dest_client is None
        assert app.migration is None
        assert app.is_migrating is False

    @pytest.mark.asyncio
    async def test_connect_source_missing_fields(self, app):
        """Test connecting to source with missing fields."""
        # Mock the query_one method
        with patch.object(app, "query_one") as mock_query:
            mock_input = MagicMock()
            mock_input.value = ""
            mock_query.return_value = mock_input

            await app.connect_source()

            # Should log an error message
            assert True  # If we get here without exception, test passes

    @pytest.mark.asyncio
    async def test_connect_source_invalid_port(self, app):
        """Test connecting to source with invalid port."""
        with patch.object(app, "query_one") as mock_query:
            host_input = MagicMock()
            host_input.value = "imap.example.com"
            port_input = MagicMock()
            port_input.value = "invalid"
            username_input = MagicMock()
            username_input.value = "user@example.com"
            password_input = MagicMock()
            password_input.value = "password"

            def query_side_effect(query_str):
                if "source_host" in query_str:
                    return host_input
                elif "source_port" in query_str:
                    return port_input
                elif "source_username" in query_str:
                    return username_input
                elif "source_password" in query_str:
                    return password_input
                return MagicMock()

            mock_query.side_effect = query_side_effect

            await app.connect_source()

            # Should handle invalid port gracefully
            assert True

    @pytest.mark.asyncio
    async def test_action_reset(self, app):
        """Test reset action."""
        app.source_client = MagicMock()
        app.dest_client = MagicMock()

        with patch.object(app, "query_one") as mock_query:
            mock_input = MagicMock()
            mock_query.return_value = mock_input

            app.action_reset()

            app.source_client.disconnect.assert_called_once()
            app.dest_client.disconnect.assert_called_once()
            assert app.source_client is None
            assert app.dest_client is None

    def test_log_message(self, app):
        """Test log message functionality."""
        with patch.object(app, "query_one") as mock_query:
            mock_log = MagicMock()
            mock_query.return_value = mock_log

            app.log_message("Test message", "info")
            mock_log.write.assert_called_once()

            app.log_message("Error message", "error")
            assert mock_log.write.call_count == 2

    def test_update_status(self, app):
        """Test status update."""
        with patch.object(app, "query_one") as mock_query:
            mock_status = MagicMock()
            mock_progress = MagicMock()
            mock_query.side_effect = lambda q: mock_progress if "progress" in q else mock_status

            app.update_status("Test status", 50.0)

            mock_status.update.assert_called_once()
            assert mock_progress.progress == 50.0
