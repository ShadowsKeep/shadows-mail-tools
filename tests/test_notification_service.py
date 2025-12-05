"""Tests for notification service."""
import time
from unittest.mock import MagicMock, Mock, patch

import pytest
import requests

from shadows_mail_tools.notification_service import (
    NotificationService,
    sanitize_webhook_url,
    COLOR_ERROR,
    COLOR_SUCCESS,
    COLOR_WARNING,
    MAX_RETRIES,
    RETRY_DELAYS,
    RATE_LIMIT_REQUESTS,
    REQUEST_TIMEOUT,
)


@pytest.fixture
def mock_requests_post():
    """Fixture to mock requests.post."""
    with patch("shadows_mail_tools.notification_service.requests.post") as mock_post:
        yield mock_post


class TestNotificationService:
    """Test cases for NotificationService."""

    def test_send_account_complete_success(self, mock_requests_post):
        """Test successful account completion notification."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"
        mock_response = Mock()
        mock_response.status_code = 204
        mock_requests_post.return_value = mock_response

        service = NotificationService(webhook_url=webhook_url)
        result = service.send_account_complete("test_account", 100, 5, 105)

        assert result is True
        assert mock_requests_post.call_count == 1

        # Verify request payload
        call_args = mock_requests_post.call_args
        assert call_args[0][0] == webhook_url
        assert call_args[1]["json"]["embeds"][0]["title"] == "✅ Account Migration Complete: test_account"
        assert call_args[1]["json"]["embeds"][0]["color"] == COLOR_SUCCESS
        assert "Total Messages" in [f["name"] for f in call_args[1]["json"]["embeds"][0]["fields"]]

    def test_send_domain_batch_complete_success(self, mock_requests_post):
        """Test successful domain batch completion notification."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"
        mock_response = Mock()
        mock_response.status_code = 204
        mock_requests_post.return_value = mock_response

        service = NotificationService(webhook_url=webhook_url)
        result = service.send_domain_batch_complete("example.com", 5, 5)

        assert result is True
        assert mock_requests_post.call_count == 1

        call_args = mock_requests_post.call_args
        embed = call_args[1]["json"]["embeds"][0]
        assert "Domain Batch Complete: example.com" in embed["title"]
        assert embed["color"] == COLOR_SUCCESS

    def test_send_error_success(self, mock_requests_post):
        """Test successful error notification."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"
        mock_response = Mock()
        mock_response.status_code = 204
        mock_requests_post.return_value = mock_response

        service = NotificationService(webhook_url=webhook_url)
        result = service.send_error("Connection Error", "Failed to connect", "test_account")

        assert result is True
        assert mock_requests_post.call_count == 1

        call_args = mock_requests_post.call_args
        embed = call_args[1]["json"]["embeds"][0]
        assert "Error: Connection Error" in embed["title"]
        assert embed["color"] == COLOR_ERROR
        assert "test_account" in [f["value"] for f in embed["fields"] if f["name"] == "Account"]

    def test_send_notification_no_webhook_url(self):
        """Test notification when no webhook URL is configured."""
        service = NotificationService(webhook_url=None)
        result = service.send_account_complete("test_account", 100, 0, 100)

        assert result is False

    def test_retry_logic_on_failure(self, mock_requests_post):
        """Test retry logic when webhook fails then succeeds."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"

        # Fail twice, then succeed
        mock_responses = [
            Mock(status_code=500),
            Mock(status_code=500),
            Mock(status_code=204),
        ]
        mock_requests_post.side_effect = mock_responses

        service = NotificationService(webhook_url=webhook_url)

        with patch("time.sleep") as mock_sleep:
            result = service.send_account_complete("test_account", 100, 0, 100)

            assert result is True
            assert mock_requests_post.call_count == 3
            # Verify exponential backoff delays were used
            assert mock_sleep.call_count == 2
            mock_sleep.assert_any_call(RETRY_DELAYS[0])
            mock_sleep.assert_any_call(RETRY_DELAYS[1])

    def test_retry_logic_permanent_failure(self, mock_requests_post):
        """Test that permanent failure is handled gracefully."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"

        # Always fail
        mock_response = Mock()
        mock_response.status_code = 500
        mock_requests_post.return_value = mock_response

        service = NotificationService(webhook_url=webhook_url)

        with patch("time.sleep") as mock_sleep:
            result = service.send_account_complete("test_account", 100, 0, 100)

            assert result is False
            assert mock_requests_post.call_count == MAX_RETRIES
            # Verify all retry delays were used
            assert mock_sleep.call_count == MAX_RETRIES - 1
            for i, delay in enumerate(RETRY_DELAYS[: MAX_RETRIES - 1]):
                mock_sleep.assert_any_call(delay)

    def test_timeout_handling(self, mock_requests_post):
        """Test handling of request timeouts."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"

        # Simulate timeout
        mock_requests_post.side_effect = requests.exceptions.Timeout()

        service = NotificationService(webhook_url=webhook_url)

        with patch("time.sleep") as mock_sleep:
            result = service.send_account_complete("test_account", 100, 0, 100)

            assert result is False
            assert mock_requests_post.call_count == MAX_RETRIES
            assert mock_sleep.call_count == MAX_RETRIES - 1

    def test_rate_limit_429_response(self, mock_requests_post):
        """Test handling of Discord rate limit (429) response."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"

        # Return 429 with Retry-After header, then succeed
        mock_response_429 = Mock()
        mock_response_429.status_code = 429
        mock_response_429.headers = {"Retry-After": "2"}
        mock_response_204 = Mock()
        mock_response_204.status_code = 204
        mock_requests_post.side_effect = [mock_response_429, mock_response_204]

        service = NotificationService(webhook_url=webhook_url)

        with patch("time.sleep") as mock_sleep:
            result = service.send_account_complete("test_account", 100, 0, 100)

            assert result is True
            # Should have waited for retry-after
            mock_sleep.assert_any_call(2)

    def test_rate_limit_tracking(self):
        """Test that rate limit tracking prevents exceeding limits."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"

        service = NotificationService(webhook_url=webhook_url)

        # Fill up the rate limit
        current_time = time.time()
        for i in range(RATE_LIMIT_REQUESTS):
            service._request_times.append(current_time - i)

        # Check rate limit
        with patch("time.sleep") as mock_sleep:
            service._check_rate_limit()
            # Should have waited
            assert mock_sleep.called

    def test_webhook_url_sanitization(self):
        """Test that webhook URLs are sanitized in logs."""
        webhook_url = "https://discord.com/api/webhooks/123456789012345678/abcdefghijklmnopqrstuvwxyz"

        sanitized = sanitize_webhook_url(webhook_url)

        assert "123456789012345678" not in sanitized
        assert "abcdefghijklmnopqrstuvwxyz" not in sanitized
        assert "12345678..." in sanitized
        assert "abcdefgh..." in sanitized

    def test_webhook_url_sanitization_invalid_url(self):
        """Test sanitization of invalid URLs."""
        invalid_url = "not-a-valid-url"

        sanitized = sanitize_webhook_url(invalid_url)

        # Should return a generic masked URL
        assert "..." in sanitized or "webhooks" in sanitized.lower()

    def test_send_notification_generic(self, mock_requests_post):
        """Test generic send_notification method."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"
        mock_response = Mock()
        mock_response.status_code = 204
        mock_requests_post.return_value = mock_response

        service = NotificationService(webhook_url=webhook_url)
        fields = {"Field1": "Value1", "Field2": "Value2"}
        result = service.send_notification("custom_type", "Title", "Description", fields)

        assert result is True
        call_args = mock_requests_post.call_args
        embed = call_args[1]["json"]["embeds"][0]
        assert embed["title"] == "Title"
        assert embed["description"] == "Description"
        assert len(embed["fields"]) == 2

    def test_embed_color_mapping(self, mock_requests_post):
        """Test that embed colors are correctly mapped."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"
        mock_response = Mock()
        mock_response.status_code = 204
        mock_requests_post.return_value = mock_response

        service = NotificationService(webhook_url=webhook_url)

        # Test account_complete (should be green)
        service.send_account_complete("test", 10, 0, 10)
        call_args = mock_requests_post.call_args
        assert call_args[1]["json"]["embeds"][0]["color"] == COLOR_SUCCESS

        # Test error (should be red)
        mock_requests_post.reset_mock()
        service.send_error("Test Error", "Error message")
        call_args = mock_requests_post.call_args
        assert call_args[1]["json"]["embeds"][0]["color"] == COLOR_ERROR

    def test_exception_handling_does_not_raise(self, mock_requests_post):
        """Test that exceptions in notification don't raise."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"

        # Simulate an exception
        mock_requests_post.side_effect = Exception("Unexpected error")

        service = NotificationService(webhook_url=webhook_url)

        # Should not raise, should return False
        result = service.send_account_complete("test_account", 100, 0, 100)
        assert result is False

    def test_account_complete_fields(self, mock_requests_post):
        """Test that account completion notification has correct fields."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"
        mock_response = Mock()
        mock_response.status_code = 204
        mock_requests_post.return_value = mock_response

        service = NotificationService(webhook_url=webhook_url)
        service.send_account_complete("test_account", 95, 5, 100)

        call_args = mock_requests_post.call_args
        embed = call_args[1]["json"]["embeds"][0]
        field_names = [f["name"] for f in embed["fields"]]
        field_values = {f["name"]: f["value"] for f in embed["fields"]}

        assert "Total Messages" in field_names
        assert "Migrated" in field_names
        assert "Failed" in field_names
        assert "Success Rate" in field_names
        assert field_values["Total Messages"] == "100"
        assert field_values["Migrated"] == "95"
        assert field_values["Failed"] == "5"
        assert "95.0%" in field_values["Success Rate"]

    def test_domain_batch_complete_fields(self, mock_requests_post):
        """Test that domain batch completion notification has correct fields."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"
        mock_response = Mock()
        mock_response.status_code = 204
        mock_requests_post.return_value = mock_response

        service = NotificationService(webhook_url=webhook_url)
        service.send_domain_batch_complete("example.com", 8, 10)

        call_args = mock_requests_post.call_args
        embed = call_args[1]["json"]["embeds"][0]
        field_values = {f["name"]: f["value"] for f in embed["fields"]}

        assert field_values["Domain"] == "example.com"
        assert field_values["Accounts Completed"] == "8/10"
        assert "80.0%" in field_values["Completion Rate"]

    def test_error_notification_without_account(self, mock_requests_post):
        """Test error notification without account name."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"
        mock_response = Mock()
        mock_response.status_code = 204
        mock_requests_post.return_value = mock_response

        service = NotificationService(webhook_url=webhook_url)
        service.send_error("Test Error", "Error message", account_name=None)

        call_args = mock_requests_post.call_args
        embed = call_args[1]["json"]["embeds"][0]
        field_names = [f["name"] for f in embed["fields"]]

        assert "Account" not in field_names

    def test_rate_limit_cleanup_old_requests(self):
        """Test that old requests are cleaned up from rate limit tracking."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"

        service = NotificationService(webhook_url=webhook_url)

        # Add old requests (outside rate limit window)
        old_time = time.time() - 120  # 2 minutes ago
        service._request_times.append(old_time)

        # Add recent request
        recent_time = time.time() - 10  # 10 seconds ago
        service._request_times.append(recent_time)

        # Check rate limit (should clean up old request)
        service._check_rate_limit()

        # Old request should be removed
        assert old_time not in service._request_times
        assert recent_time in service._request_times

    def test_request_timeout_configuration(self, mock_requests_post):
        """Test that request timeout is configured correctly."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"
        mock_response = Mock()
        mock_response.status_code = 204
        mock_requests_post.return_value = mock_response

        service = NotificationService(webhook_url=webhook_url)
        service.send_account_complete("test", 10, 0, 10)

        # Verify timeout was passed
        call_kwargs = mock_requests_post.call_args[1]
        assert call_kwargs["timeout"] == REQUEST_TIMEOUT

    def test_connection_error_handling(self, mock_requests_post):
        """Test handling of connection errors."""
        webhook_url = "https://discord.com/api/webhooks/123456789/abcdefgh"

        # Simulate connection error
        mock_requests_post.side_effect = requests.exceptions.ConnectionError()

        service = NotificationService(webhook_url=webhook_url)

        with patch("time.sleep") as mock_sleep:
            result = service.send_account_complete("test_account", 100, 0, 100)

            assert result is False
            assert mock_requests_post.call_count == MAX_RETRIES
            assert mock_sleep.call_count == MAX_RETRIES - 1
