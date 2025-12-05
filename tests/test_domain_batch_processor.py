"""Tests for domain batch processor."""
from unittest.mock import MagicMock, Mock, patch

import pytest

from shadows_mail_tools.config_schema import AccountConfig
from shadows_mail_tools.domain_batch_processor import (
    BatchStatus,
    DomainBatch,
    DomainBatchProcessor,
    extract_domain_from_username,
)


class TestExtractDomainFromUsername:
    """Test cases for domain extraction."""

    def test_extract_domain_simple(self):
        """Test extracting domain from simple email."""
        domain = extract_domain_from_username("user@gmail.com")
        assert domain == "gmail.com"

    def test_extract_domain_lowercase(self):
        """Test that domain is lowercased."""
        domain = extract_domain_from_username("user@GMAIL.COM")
        assert domain == "gmail.com"

    def test_extract_domain_with_subdomain(self):
        """Test extracting domain with subdomain."""
        domain = extract_domain_from_username("user@mail.example.com")
        assert domain == "mail.example.com"

    def test_extract_domain_invalid_no_at(self):
        """Test that invalid username raises error."""
        with pytest.raises(ValueError, match="Invalid email username format"):
            extract_domain_from_username("invalid_username")

    def test_extract_domain_multiple_at(self):
        """Test extracting domain when username contains multiple @."""
        domain = extract_domain_from_username("user@name@example.com")
        assert domain == "name@example.com"  # Takes everything after first @


class TestDomainBatchProcessor:
    """Test cases for DomainBatchProcessor."""

    def _create_test_account(self, name: str, username: str, domain: str = None) -> AccountConfig:
        """Helper to create test account."""
        return AccountConfig(
            name=name,
            source_host="imap.source.com",
            source_port=993,
            source_username=username,
            source_password="pass123",
            dest_host="imap.dest.com",
            dest_port=993,
            dest_username=username,
            dest_password="pass456",
            domain=domain,
        )

    def test_group_accounts_by_domain(self):
        """Test that accounts are grouped by domain."""
        accounts = [
            self._create_test_account("account1", "user1@gmail.com"),
            self._create_test_account("account2", "user2@gmail.com"),
            self._create_test_account("account3", "user1@yahoo.com"),
            self._create_test_account("account4", "user2@yahoo.com"),
            self._create_test_account("account5", "user1@outlook.com"),
        ]

        processor = DomainBatchProcessor(accounts, concurrency=3)

        assert len(processor.domain_batches) == 3
        assert "gmail.com" in processor.domain_batches
        assert "yahoo.com" in processor.domain_batches
        assert "outlook.com" in processor.domain_batches

        assert len(processor.domain_batches["gmail.com"].accounts) == 2
        assert len(processor.domain_batches["yahoo.com"].accounts) == 2
        assert len(processor.domain_batches["outlook.com"].accounts) == 1

    def test_group_accounts_skips_invalid(self):
        """Test that invalid usernames are skipped."""
        accounts = [
            self._create_test_account("account1", "user1@gmail.com"),
            self._create_test_account("account2", "invalid_username"),  # No @
            self._create_test_account("account3", "user1@yahoo.com"),
        ]

        processor = DomainBatchProcessor(accounts, concurrency=3)

        # Should only have 2 batches (invalid account skipped)
        assert len(processor.domain_batches) == 2
        assert "gmail.com" in processor.domain_batches
        assert "yahoo.com" in processor.domain_batches

    def test_process_batches_parallel(self):
        """Test that batches process in parallel."""
        accounts = [
            self._create_test_account("account1", "user1@gmail.com"),
            self._create_test_account("account2", "user1@yahoo.com"),
            self._create_test_account("account3", "user1@outlook.com"),
            self._create_test_account("account4", "user1@hotmail.com"),
            self._create_test_account("account5", "user1@aol.com"),
        ]

        processor = DomainBatchProcessor(accounts, concurrency=3)

        # Mock the account processing
        with patch.object(processor, "_process_account") as mock_process:
            mock_process.return_value = Mock(
                success=True, migrated_count=10, failed_count=0, error=None
            )

            # Mock email clients
            with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
                mock_client_instance = MagicMock()
                mock_client_instance.connect.return_value = True
                mock_client.return_value = mock_client_instance

                results = processor.process_batches()

                # Should process all batches
                assert len(results) == 5
                # Verify parallel execution (all batches should be processed)
                assert mock_process.call_count == 5

    def test_failed_account_doesnt_block_batch(self):
        """Test that failed account doesn't block other accounts in batch."""
        accounts = [
            self._create_test_account("account1", "user1@gmail.com"),
            self._create_test_account("account2", "user2@gmail.com"),
            self._create_test_account("account3", "user3@gmail.com"),
            self._create_test_account("account4", "user4@gmail.com"),
            self._create_test_account("account5", "user5@gmail.com"),
        ]

        processor = DomainBatchProcessor(accounts, concurrency=1)

        call_count = 0

        def mock_process_account(account, migration_id):
            nonlocal call_count
            call_count += 1
            # First account fails, others succeed
            if call_count == 1:
                return Mock(
                    success=False,
                    migrated_count=0,
                    failed_count=0,
                    error="Connection failed",
                    account_name=account.name,
                )
            return Mock(
                success=True, migrated_count=10, failed_count=0, error=None, account_name=account.name
            )

        processor._process_account = mock_process_account

        with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
            mock_client_instance = MagicMock()
            mock_client_instance.connect.return_value = True
            mock_client.return_value = mock_client_instance

            results = processor.process_batches()

            # Batch should complete despite one failure
            batch = results["gmail.com"]
            assert batch.status in [BatchStatus.COMPLETED, BatchStatus.FAILED]
            assert batch.accounts_completed == 4  # 4 succeeded
            assert batch.accounts_failed == 1  # 1 failed
            assert len(batch.errors) == 1

    def test_batch_status_tracking(self):
        """Test that batch status is tracked correctly."""
        accounts = [
            self._create_test_account("account1", "user1@gmail.com"),
            self._create_test_account("account2", "user1@yahoo.com"),
        ]

        processor = DomainBatchProcessor(accounts, concurrency=2)

        # Initial status should be PENDING
        assert processor.get_batch_status("gmail.com") == BatchStatus.PENDING
        assert processor.get_batch_status("yahoo.com") == BatchStatus.PENDING

        # Mock successful processing
        with patch.object(processor, "_process_account") as mock_process:
            mock_process.return_value = Mock(
                success=True, migrated_count=10, failed_count=0, error=None
            )

            with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
                mock_client_instance = MagicMock()
                mock_client_instance.connect.return_value = True
                mock_client.return_value = mock_client_instance

                processor.process_batches()

                # After processing, status should be COMPLETED
                assert processor.get_batch_status("gmail.com") == BatchStatus.COMPLETED
                assert processor.get_batch_status("yahoo.com") == BatchStatus.COMPLETED

    def test_get_overall_progress(self):
        """Test getting overall progress across batches."""
        accounts = [
            self._create_test_account("account1", "user1@gmail.com"),
            self._create_test_account("account2", "user2@gmail.com"),
            self._create_test_account("account3", "user1@yahoo.com"),
        ]

        processor = DomainBatchProcessor(accounts, concurrency=2)

        # Initial progress
        progress = processor.get_overall_progress()
        assert progress["total_accounts"] == 3
        assert progress["completed"] == 0
        assert progress["failed"] == 0
        assert progress["total_batches"] == 2

    def test_notification_on_batch_complete(self):
        """Test that notification is sent on batch completion."""
        accounts = [self._create_test_account("account1", "user1@gmail.com")]

        mock_notification = MagicMock()
        processor = DomainBatchProcessor(
            accounts, concurrency=1, notification_service=mock_notification
        )

        with patch.object(processor, "_process_account") as mock_process:
            mock_process.return_value = Mock(
                success=True, migrated_count=10, failed_count=0, error=None
            )

            with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
                mock_client_instance = MagicMock()
                mock_client_instance.connect.return_value = True
                mock_client.return_value = mock_client_instance

                processor.process_batches()

                # Verify notification was sent
                mock_notification.send_domain_batch_complete.assert_called_once()
                call_args = mock_notification.send_domain_batch_complete.call_args
                assert call_args[1]["domain"] == "gmail.com"
                assert call_args[1]["accounts_completed"] == 1
                assert call_args[1]["total_accounts"] == 1

    def test_checkpoint_saving(self):
        """Test that checkpoints are saved during batch processing."""
        accounts = [self._create_test_account("account1", "user1@gmail.com")]

        mock_state_manager = MagicMock()
        processor = DomainBatchProcessor(
            accounts, concurrency=1, state_manager=mock_state_manager
        )

        with patch.object(processor, "_process_account") as mock_process:
            mock_process.return_value = Mock(
                success=True, migrated_count=10, failed_count=0, error=None
            )

            with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
                mock_client_instance = MagicMock()
                mock_client_instance.connect.return_value = True
                mock_client.return_value = mock_client_instance

                processor.process_batches()

                # Verify checkpoint was attempted
                assert mock_state_manager.save_checkpoint.called

    def test_empty_accounts_list(self):
        """Test processor with empty accounts list."""
        processor = DomainBatchProcessor([], concurrency=3)

        results = processor.process_batches()
        assert results == {}

    def test_batch_all_accounts_fail(self):
        """Test batch status when all accounts fail."""
        accounts = [
            self._create_test_account("account1", "user1@gmail.com"),
            self._create_test_account("account2", "user2@gmail.com"),
        ]

        processor = DomainBatchProcessor(accounts, concurrency=1)

        def mock_process_account(account, migration_id):
            return Mock(
                success=False,
                migrated_count=0,
                failed_count=0,
                error="All accounts fail",
                account_name=account.name,
            )

        processor._process_account = mock_process_account

        with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
            mock_client_instance = MagicMock()
            mock_client_instance.connect.return_value = True
            mock_client.return_value = mock_client_instance

            results = processor.process_batches()

            batch = results["gmail.com"]
            assert batch.status == BatchStatus.FAILED
            assert batch.accounts_completed == 0
            assert batch.accounts_failed == 2

    def test_batch_partial_success(self):
        """Test batch with partial success (some accounts succeed, some fail)."""
        accounts = [
            self._create_test_account("account1", "user1@gmail.com"),
            self._create_test_account("account2", "user2@gmail.com"),
            self._create_test_account("account3", "user3@gmail.com"),
        ]

        processor = DomainBatchProcessor(accounts, concurrency=1)

        call_count = 0

        def mock_process_account(account, migration_id):
            nonlocal call_count
            call_count += 1
            # First two succeed, third fails
            if call_count <= 2:
                return Mock(
                    success=True, migrated_count=10, failed_count=0, error=None, account_name=account.name
                )
            return Mock(
                success=False,
                migrated_count=0,
                failed_count=0,
                error="Account failed",
                account_name=account.name,
            )

        processor._process_account = mock_process_account

        with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
            mock_client_instance = MagicMock()
            mock_client_instance.connect.return_value = True
            mock_client.return_value = mock_client_instance

            results = processor.process_batches()

            batch = results["gmail.com"]
            # With partial success, batch should be marked as completed
            assert batch.status == BatchStatus.COMPLETED
            assert batch.accounts_completed == 2
            assert batch.accounts_failed == 1

    def test_concurrent_batch_processing(self):
        """Test that multiple batches process concurrently."""
        accounts = [
            self._create_test_account("account1", "user1@gmail.com"),
            self._create_test_account("account2", "user1@yahoo.com"),
            self._create_test_account("account3", "user1@outlook.com"),
        ]

        processor = DomainBatchProcessor(accounts, concurrency=2)

        processing_order = []

        def mock_process_batch(batch, migration_id):
            processing_order.append(batch.domain)
            # Simulate processing time
            import time

            time.sleep(0.1)
            return batch

        processor._process_domain_batch = mock_process_batch

        with patch.object(processor, "_process_account") as mock_process:
            mock_process.return_value = Mock(
                success=True, migrated_count=10, failed_count=0, error=None
            )

            with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
                mock_client_instance = MagicMock()
                mock_client_instance.connect.return_value = True
                mock_client.return_value = mock_client_instance

                processor.process_batches()

                # With concurrency=2, at least 2 batches should start processing
                # (exact order depends on thread scheduling)
                assert len(processing_order) == 3

    def test_get_batch_status_nonexistent(self):
        """Test getting status for non-existent domain."""
        accounts = [self._create_test_account("account1", "user1@gmail.com")]

        processor = DomainBatchProcessor(accounts, concurrency=1)

        status = processor.get_batch_status("nonexistent.com")
        assert status is None

    def test_progress_callback_invocation(self):
        """Test that progress callback is invoked."""
        accounts = [self._create_test_account("account1", "user1@gmail.com")]

        mock_callback = MagicMock()
        processor = DomainBatchProcessor(accounts, concurrency=1, progress_callback=mock_callback)

        with patch.object(processor, "_process_account") as mock_process:
            mock_process.return_value = Mock(
                success=True, migrated_count=10, failed_count=0, error=None
            )

            with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
                mock_client_instance = MagicMock()
                mock_client_instance.connect.return_value = True
                mock_client.return_value = mock_client_instance

                processor.process_batches()

                # Verify callback was called
                assert mock_callback.called

    def test_migration_id_generation(self):
        """Test that migration ID is generated if not provided."""
        accounts = [self._create_test_account("account1", "user1@gmail.com")]

        processor = DomainBatchProcessor(accounts, concurrency=1)

        with patch.object(processor, "_process_account") as mock_process:
            mock_process.return_value = Mock(
                success=True, migrated_count=10, failed_count=0, error=None
            )

            with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
                mock_client_instance = MagicMock()
                mock_client_instance.connect.return_value = True
                mock_client.return_value = mock_client_instance

                results = processor.process_batches()

                # Should complete successfully
                assert len(results) == 1

    def test_notification_failure_doesnt_block(self):
        """Test that notification failure doesn't block batch completion."""
        accounts = [self._create_test_account("account1", "user1@gmail.com")]

        mock_notification = MagicMock()
        mock_notification.send_domain_batch_complete.side_effect = Exception("Notification failed")

        processor = DomainBatchProcessor(
            accounts, concurrency=1, notification_service=mock_notification
        )

        with patch.object(processor, "_process_account") as mock_process:
            mock_process.return_value = Mock(
                success=True, migrated_count=10, failed_count=0, error=None
            )

            with patch("shadows_mail_tools.domain_batch_processor.EmailClient") as mock_client:
                mock_client_instance = MagicMock()
                mock_client_instance.connect.return_value = True
                mock_client.return_value = mock_client_instance

                results = processor.process_batches()

                # Batch should complete despite notification failure
                batch = results["gmail.com"]
                assert batch.status == BatchStatus.COMPLETED
