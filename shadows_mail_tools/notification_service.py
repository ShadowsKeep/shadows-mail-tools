"""Discord webhook notification service for migration events."""
import logging
import time
from collections import deque
from typing import Dict, Optional
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

# Discord embed color codes
COLOR_SUCCESS = 3066993  # Green
COLOR_ERROR = 15158332  # Red
COLOR_WARNING = 16776960  # Yellow

# Discord rate limits
RATE_LIMIT_REQUESTS = 30  # requests per minute
RATE_LIMIT_WINDOW = 60  # seconds
REQUEST_TIMEOUT = 5  # seconds

# Retry configuration
MAX_RETRIES = 3
RETRY_DELAYS = [1, 2, 4]  # Exponential backoff delays in seconds


def sanitize_webhook_url(url: str) -> str:
    """
    Sanitize webhook URL for logging (hide sensitive parts).

    Args:
        url: Full webhook URL

    Returns:
        Sanitized URL with sensitive parts masked
    """
    try:
        parsed = urlparse(url)
        # Show only domain and path, mask query params and fragment
        if parsed.path:
            # Mask the webhook ID and token in the path
            path_parts = parsed.path.split("/")
            if len(path_parts) >= 3:
                # Format: /api/webhooks/{id}/{token}
                masked_path = f"/api/webhooks/{path_parts[2][:8]}.../{path_parts[3][:8]}..."
            else:
                masked_path = parsed.path
        else:
            masked_path = ""

        return f"{parsed.scheme}://{parsed.netloc}{masked_path}"
    except Exception:
        # If parsing fails, return a generic masked URL
        return "https://discord.com/api/webhooks/..."


class NotificationService:
    """Service for sending Discord webhook notifications."""

    def __init__(self, webhook_url: Optional[str] = None):
        """
        Initialize the notification service.

        Args:
            webhook_url: Discord webhook URL (optional, can be set later)
        """
        self.webhook_url = webhook_url
        self._request_times: deque = deque(maxlen=RATE_LIMIT_REQUESTS)

    def _check_rate_limit(self) -> bool:
        """
        Check if we can make a request without exceeding rate limit.

        Returns:
            True if request can be made, False if rate limit would be exceeded
        """
        current_time = time.time()

        # Remove requests older than the rate limit window
        while self._request_times and self._request_times[0] < current_time - RATE_LIMIT_WINDOW:
            self._request_times.popleft()

        # Check if we're at the rate limit
        if len(self._request_times) >= RATE_LIMIT_REQUESTS:
            # Calculate wait time
            oldest_request = self._request_times[0]
            wait_time = RATE_LIMIT_WINDOW - (current_time - oldest_request)
            if wait_time > 0:
                logger.warning(
                    f"Rate limit approached. Waiting {wait_time:.1f}s before next request"
                )
                time.sleep(wait_time)
                # Clean up again after waiting
                current_time = time.time()
                while (
                    self._request_times
                    and self._request_times[0] < current_time - RATE_LIMIT_WINDOW
                ):
                    self._request_times.popleft()

        return True

    def _record_request(self) -> None:
        """Record a request timestamp for rate limit tracking."""
        self._request_times.append(time.time())

    def _create_embed(
        self,
        notification_type: str,
        title: str,
        description: str,
        fields: Optional[Dict[str, str]] = None,
    ) -> Dict:
        """
        Create a Discord embed structure.

        Args:
            notification_type: Type of notification (account_complete, domain_batch_complete, error)
            title: Embed title
            description: Embed description
            fields: Optional dictionary of field name/value pairs

        Returns:
            Discord embed dictionary
        """
        # Determine color based on notification type
        color_map = {
            "account_complete": COLOR_SUCCESS,
            "domain_batch_complete": COLOR_SUCCESS,
            "error": COLOR_ERROR,
        }
        color = color_map.get(notification_type, COLOR_WARNING)

        embed = {
            "title": title,
            "description": description,
            "color": color,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }

        # Add fields if provided
        if fields:
            embed["fields"] = [
                {"name": name, "value": value, "inline": True} for name, value in fields.items()
            ]

        return embed

    def _send_webhook(self, embed: Dict) -> bool:
        """
        Send webhook request with retry logic.

        Args:
            embed: Discord embed dictionary

        Returns:
            True if successful, False otherwise
        """
        if not self.webhook_url:
            logger.debug("No webhook URL configured, skipping notification")
            return False

        # Check rate limit
        self._check_rate_limit()

        payload = {"embeds": [embed]}

        # Retry logic with exponential backoff
        for attempt in range(MAX_RETRIES):
            try:
                response = requests.post(
                    self.webhook_url,
                    json=payload,
                    timeout=REQUEST_TIMEOUT,
                    headers={"Content-Type": "application/json"},
                )

                # Record successful request
                self._record_request()

                # Check response status
                if response.status_code == 204:  # Discord returns 204 on success
                    sanitized_url = sanitize_webhook_url(self.webhook_url)
                    logger.debug(f"Notification sent successfully to {sanitized_url}")
                    return True
                elif response.status_code == 429:  # Rate limited
                    retry_after = int(response.headers.get("Retry-After", RETRY_DELAYS[attempt]))
                    logger.warning(
                        f"Discord rate limit hit. Waiting {retry_after}s before retry"
                    )
                    time.sleep(retry_after)
                    continue
                else:
                    logger.warning(
                        f"Discord webhook returned status {response.status_code}: {response.text[:100]}"
                    )
                    if attempt < MAX_RETRIES - 1:
                        delay = RETRY_DELAYS[attempt]
                        logger.debug(f"Retrying in {delay}s (attempt {attempt + 1}/{MAX_RETRIES})")
                        time.sleep(delay)
                        continue
                    else:
                        return False

            except requests.exceptions.Timeout:
                logger.warning(f"Webhook request timed out after {REQUEST_TIMEOUT}s")
                if attempt < MAX_RETRIES - 1:
                    delay = RETRY_DELAYS[attempt]
                    logger.debug(f"Retrying in {delay}s (attempt {attempt + 1}/{MAX_RETRIES})")
                    time.sleep(delay)
                    continue
                else:
                    return False

            except requests.exceptions.RequestException as e:
                sanitized_url = sanitize_webhook_url(self.webhook_url)
                logger.warning(f"Webhook request failed to {sanitized_url}: {e}")
                if attempt < MAX_RETRIES - 1:
                    delay = RETRY_DELAYS[attempt]
                    logger.debug(f"Retrying in {delay}s (attempt {attempt + 1}/{MAX_RETRIES})")
                    time.sleep(delay)
                    continue
                else:
                    return False

        return False

    def send_account_complete(
        self, account_name: str, migrated: int, failed: int, total: int
    ) -> bool:
        """
        Send notification for account migration completion.

        Args:
            account_name: Name of the account
            migrated: Number of messages migrated
            failed: Number of messages that failed
            total: Total number of messages

        Returns:
            True if notification sent successfully, False otherwise
        """
        title = f"✅ Account Migration Complete: {account_name}"
        description = f"Migration completed for account **{account_name}**"

        fields = {
            "Total Messages": str(total),
            "Migrated": str(migrated),
            "Failed": str(failed),
            "Success Rate": f"{(migrated / total * 100):.1f}%" if total > 0 else "0%",
        }

        embed = self._create_embed("account_complete", title, description, fields)

        try:
            return self._send_webhook(embed)
        except Exception as e:
            # Log error but don't raise - migration should continue
            logger.error(f"Failed to send account completion notification: {e}", exc_info=True)
            return False

    def send_domain_batch_complete(
        self, domain: str, accounts_completed: int, total_accounts: int
    ) -> bool:
        """
        Send notification for domain batch completion.

        Args:
            domain: Domain name
            accounts_completed: Number of accounts completed
            total_accounts: Total number of accounts in batch

        Returns:
            True if notification sent successfully, False otherwise
        """
        title = f"✅ Domain Batch Complete: {domain}"
        description = f"All accounts for domain **{domain}** have been migrated"

        fields = {
            "Domain": domain,
            "Accounts Completed": f"{accounts_completed}/{total_accounts}",
            "Completion Rate": f"{(accounts_completed / total_accounts * 100):.1f}%"
            if total_accounts > 0
            else "0%",
        }

        embed = self._create_embed("domain_batch_complete", title, description, fields)

        try:
            return self._send_webhook(embed)
        except Exception as e:
            # Log error but don't raise - migration should continue
            logger.error(f"Failed to send domain batch completion notification: {e}", exc_info=True)
            return False

    def send_error(self, error_type: str, message: str, account_name: Optional[str] = None) -> bool:
        """
        Send notification for critical errors.

        Args:
            error_type: Type of error (e.g., "Connection Error", "Migration Error")
            message: Error message
            account_name: Optional account name associated with the error

        Returns:
            True if notification sent successfully, False otherwise
        """
        title = f"❌ Error: {error_type}"
        description = message

        fields = {"Error Type": error_type, "Message": message}
        if account_name:
            fields["Account"] = account_name

        embed = self._create_embed("error", title, description, fields)

        try:
            return self._send_webhook(embed)
        except Exception as e:
            # Log error but don't raise - migration should continue
            logger.error(f"Failed to send error notification: {e}", exc_info=True)
            return False

    def send_notification(
        self,
        notification_type: str,
        title: str,
        description: str,
        fields: Optional[Dict[str, str]] = None,
    ) -> bool:
        """
        Send a generic notification.

        Args:
            notification_type: Type of notification
            title: Notification title
            description: Notification description
            fields: Optional fields dictionary

        Returns:
            True if notification sent successfully, False otherwise
        """
        embed = self._create_embed(notification_type, title, description, fields)

        try:
            return self._send_webhook(embed)
        except Exception as e:
            logger.error(f"Failed to send notification: {e}", exc_info=True)
            return False
