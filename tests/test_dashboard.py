"""Tests for MigrationDashboard."""
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from shadows_mail_tools.dashboard import MigrationDashboard
from shadows_mail_tools.domain_batch_processor import (
    AccountConfig,
    BatchStatus,
    DomainBatch,
    DomainBatchProcessor,
)


class TestMigrationDashboard:
    """Test cases for MigrationDashboard."""

    def test_init(self):
        """Test dashboard initialization."""
        dashboard = MigrationDashboard()
        assert dashboard.batch_processor is None
        assert dashboard.is_migrating is False
        assert dashboard.is_paused is False
        assert dashboard.view_mode == "domain"
        assert len(dashboard.batches) == 0

    def test_init_with_processor(self):
        """Test dashboard initialization with batch processor."""
        mock_processor = MagicMock(spec=DomainBatchProcessor)
        dashboard = MigrationDashboard(batch_processor=mock_processor)
        assert dashboard.batch_processor == mock_processor

    def test_get_status_icon(self):
        """Test status icon retrieval."""
        dashboard = MigrationDashboard()
        assert dashboard._get_status_icon(BatchStatus.PENDING) == "⏳"
        assert dashboard._get_status_icon(BatchStatus.IN_PROGRESS) == "🔄"
        assert dashboard._get_status_icon(BatchStatus.COMPLETED) == "✅"
        assert dashboard._get_status_icon(BatchStatus.FAILED) == "❌"

    def test_get_account_status_icon(self):
        """Test account status icon retrieval."""
        dashboard = MigrationDashboard()
        assert dashboard._get_account_status_icon("pending") == "⏳"
        assert dashboard._get_account_status_icon("in_progress") == "🔄"
        assert dashboard._get_account_status_icon("completed") == "✅"
        assert dashboard._get_account_status_icon("failed") == "❌"

    def test_calculate_batch_progress(self):
        """Test batch progress calculation."""
        dashboard = MigrationDashboard()

        # Empty batch
        batch = DomainBatch(domain="test.com", accounts=[])
        assert dashboard._calculate_batch_progress(batch) == 0.0

        # Batch with accounts
        account1 = MagicMock(spec=AccountConfig)
        account1.name = "account1"
        account2 = MagicMock(spec=AccountConfig)
        account2.name = "account2"

        batch = DomainBatch(domain="test.com", accounts=[account1, account2])
        batch.accounts_completed = 1
        assert dashboard._calculate_batch_progress(batch) == 50.0

        batch.accounts_completed = 2
        assert dashboard._calculate_batch_progress(batch) == 100.0

    def test_pause_resume(self):
        """Test pause/resume functionality."""
        dashboard = MigrationDashboard()
        dashboard.is_migrating = True

        # Pause
        dashboard.action_pause_resume()
        assert dashboard.is_paused is True

        # Resume
        dashboard.action_pause_resume()
        assert dashboard.is_paused is False

    def test_pause_resume_not_migrating(self):
        """Test pause/resume when not migrating."""
        dashboard = MigrationDashboard()
        dashboard.is_migrating = False

        # Should not change state
        dashboard.action_pause_resume()
        assert dashboard.is_paused is False

    def test_stop(self):
        """Test stop functionality."""
        dashboard = MigrationDashboard()
        dashboard.is_migrating = True
        dashboard.migration_worker = MagicMock()

        dashboard.action_stop()

        assert dashboard.should_stop is True
        assert dashboard.is_migrating is False
        assert dashboard.migration_worker.cancel.called

    def test_stop_not_migrating(self):
        """Test stop when not migrating."""
        dashboard = MigrationDashboard()
        dashboard.is_migrating = False

        dashboard.action_stop()
        # Should not raise error

    def test_retry_failed_no_failed_accounts(self):
        """Test retry when no failed accounts."""
        dashboard = MigrationDashboard()
        dashboard.account_results = {}

        # Should not raise error
        dashboard.action_retry_failed()

    def test_retry_failed_during_migration(self):
        """Test retry during active migration."""
        dashboard = MigrationDashboard()
        dashboard.is_migrating = True

        # Should not retry during migration
        dashboard.action_retry_failed()

    def test_toggle_view(self):
        """Test view toggle functionality."""
        dashboard = MigrationDashboard()
        dashboard.view_mode = "domain"
        dashboard.batches = {
            "test.com": DomainBatch(domain="test.com", accounts=[]),
        }

        # Mock widgets
        with patch.object(dashboard, "query_one") as mock_query:
            mock_table = MagicMock()
            mock_list = MagicMock()
            mock_label = MagicMock()

            def query_side_effect(selector, widget_type):
                if selector == "#domain_table":
                    return mock_table
                elif selector == "#account_list":
                    return mock_list
                elif selector == "#view_label":
                    return mock_label
                return MagicMock()

            mock_query.side_effect = query_side_effect

            # Toggle to account view
            dashboard.action_toggle_view()
            assert dashboard.view_mode == "account"
            mock_table.add_class.assert_called_with("hidden")
            mock_list.remove_class.assert_called_with("hidden")
            mock_label.update.assert_called_with("Account View")

            # Toggle back to domain view
            dashboard.action_toggle_view()
            assert dashboard.view_mode == "domain"
            mock_table.remove_class.assert_called_with("hidden")
            mock_list.add_class.assert_called_with("hidden")
            mock_label.update.assert_called_with("Domain Batch View")

    def test_quit_during_migration(self):
        """Test quit during migration."""
        dashboard = MigrationDashboard()
        dashboard.is_migrating = True

        # Should not quit during migration
        with patch.object(dashboard, "exit") as mock_exit:
            dashboard.action_quit()
            mock_exit.assert_not_called()

    def test_quit_not_migrating(self):
        """Test quit when not migrating."""
        dashboard = MigrationDashboard()
        dashboard.is_migrating = False

        with patch.object(dashboard, "exit") as mock_exit:
            dashboard.action_quit()
            mock_exit.assert_called()

    @pytest.mark.asyncio
    async def test_start_migration_already_migrating(self):
        """Test starting migration when already in progress."""
        dashboard = MigrationDashboard()
        dashboard.is_migrating = True

        await dashboard.start_migration()
        # Should not start new migration

    @pytest.mark.asyncio
    async def test_start_migration_no_processor(self):
        """Test starting migration without processor."""
        dashboard = MigrationDashboard()
        dashboard.batch_processor = None

        await dashboard.start_migration()
        assert dashboard.is_migrating is False

    @pytest.mark.asyncio
    async def test_start_migration_with_processor(self):
        """Test starting migration with processor."""
        mock_processor = MagicMock(spec=DomainBatchProcessor)
        mock_processor.domain_batches = {
            "test.com": DomainBatch(domain="test.com", accounts=[]),
        }
        mock_processor.progress_callback = None

        dashboard = MigrationDashboard(batch_processor=mock_processor)

        with patch.object(dashboard, "run_worker") as mock_worker:
            await dashboard.start_migration()

            assert dashboard.is_migrating is True
            assert dashboard.start_time is not None
            assert len(dashboard.batches) == 1
            mock_worker.assert_called_once()

    def test_update_statistics(self):
        """Test statistics update."""
        dashboard = MigrationDashboard()
        dashboard.total_messages = 100
        dashboard.completed_messages = 50
        dashboard.failed_messages = 10
        dashboard.start_time = datetime.now()

        with patch.object(dashboard, "query_one") as mock_query:
            mock_static = MagicMock()
            mock_query.return_value = mock_static

            dashboard._update_statistics()

            # Should update all stat widgets
            assert mock_query.call_count >= 5

    def test_update_domain_table(self):
        """Test domain table update."""
        dashboard = MigrationDashboard()
        dashboard.batches = {
            "test.com": DomainBatch(domain="test.com", accounts=[]),
        }

        with patch.object(dashboard, "query_one") as mock_query:
            mock_table = MagicMock()
            mock_query.return_value = mock_table

            dashboard._update_domain_table()

            mock_table.clear.assert_called_once()
            mock_table.add_row.assert_called()

    def test_update_account_list(self):
        """Test account list update."""
        account1 = MagicMock(spec=AccountConfig)
        account1.name = "account1"
        account2 = MagicMock(spec=AccountConfig)
        account2.name = "account2"

        dashboard = MigrationDashboard()
        dashboard.batches = {
            "test.com": DomainBatch(domain="test.com", accounts=[account1, account2]),
        }

        with patch.object(dashboard, "query_one") as mock_query:
            mock_list = MagicMock()
            mock_query.return_value = mock_list

            dashboard._update_account_list()

            mock_list.clear.assert_called_once()
            mock_list.append.assert_called()
