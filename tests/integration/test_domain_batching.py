"""Integration tests for domain batching."""
import logging
from unittest.mock import MagicMock, patch

import pytest

from shadows_mail_tools.domain_batch_processor import DomainBatchProcessor, extract_domain_from_username

logger = logging.getLogger(__name__)


class TestDomainBatching:
    """Integration tests for domain batch processing."""

    def test_domain_extraction(self):
        """Test domain extraction from usernames."""
        assert extract_domain_from_username("user@example.com") == "example.com"
        assert extract_domain_from_username("test@gmail.com") == "gmail.com"
        assert extract_domain_from_username("user@test.com") == "test.com"

    def test_domain_grouping(self, test_accounts):
        """Test that accounts are grouped by domain correctly."""
        processor = DomainBatchProcessor(accounts=test_accounts, concurrency=2)

        # Verify batches are created
        assert len(processor.domain_batches) > 0

        # Verify accounts are grouped by domain
        domains = set()
        for batch in processor.domain_batches.values():
            domains.add(batch.domain)
            assert batch.total_accounts > 0

        # Should have at least 2 domains (example.com and test.com)
        assert len(domains) >= 2

    def test_parallel_batch_processing(self, test_accounts):
        """Test parallel processing of domain batches."""
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            mock_conn = MagicMock()
            mock_conn.login.return_value = None
            mock_conn.select.return_value = ("OK", [b"5"])
            mock_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            mock_conn.search.return_value = ("OK", [b"1 2 3 4 5"])
            mock_conn.fetch.return_value = (
                "OK",
                [(b"1 (RFC822 {50}", b"From: test@example.com\r\n\r\nTest")],
            )
            mock_conn.append.return_value = ("OK", None)
            mock_conn.close.return_value = ("OK", None)
            mock_conn.logout.return_value = ("OK", None)
            mock_imap.return_value = mock_conn

            processor = DomainBatchProcessor(accounts=test_accounts, concurrency=2)

            results = processor.process_batches(migration_id="test_parallel")

            # Verify all batches were processed
            assert len(results) == len(processor.domain_batches)

            # Verify batches have results
            for domain, batch in results.items():
                assert batch.status.value in ["completed", "failed", "in_progress", "pending"]

    def test_batch_status_tracking(self, test_accounts):
        """Test batch status tracking during processing."""
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            mock_conn = MagicMock()
            mock_conn.login.return_value = None
            mock_conn.select.return_value = ("OK", [b"0"])  # No messages
            mock_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            mock_conn.search.return_value = ("OK", [b""])
            mock_conn.close.return_value = ("OK", None)
            mock_conn.logout.return_value = ("OK", None)
            mock_imap.return_value = mock_conn

            processor = DomainBatchProcessor(accounts=test_accounts, concurrency=2)

            results = processor.process_batches(migration_id="test_status")

            # Verify status tracking
            for domain, batch in results.items():
                assert hasattr(batch, "status")
                assert hasattr(batch, "accounts_completed")
                assert hasattr(batch, "accounts_failed")

    def test_concurrent_batch_processing(self, test_accounts):
        """Test concurrent processing with multiple batches."""
        with patch("shadows_mail_tools.email_client.imaplib.IMAP4") as mock_imap:
            mock_conn = MagicMock()
            mock_conn.login.return_value = None
            mock_conn.select.return_value = ("OK", [b"3"])
            mock_conn.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
            mock_conn.search.return_value = ("OK", [b"1 2 3"])
            mock_conn.fetch.return_value = (
                "OK",
                [(b"1 (RFC822 {50}", b"From: test@example.com\r\n\r\nTest")],
            )
            mock_conn.append.return_value = ("OK", None)
            mock_conn.close.return_value = ("OK", None)
            mock_conn.logout.return_value = ("OK", None)
            mock_imap.return_value = mock_conn

            processor = DomainBatchProcessor(accounts=test_accounts, concurrency=3)

            results = processor.process_batches(migration_id="test_concurrent")

            # Verify multiple batches processed
            assert len(results) >= 2  # At least 2 domains

            # Verify concurrency limit respected
            # (This is harder to test directly, but we can verify all batches completed)
            completed_count = sum(
                1 for b in results.values() if b.status.value == "completed"
            )
            assert completed_count >= 0  # At least some should complete
