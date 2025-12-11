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
        self._thread_id: Optional[int] = None  # Thread ID for threaded notifications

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

    def _extract_channel_id_from_webhook(self) -> Optional[int]:
        """
        Extract channel ID from webhook URL by parsing the webhook info.

        Returns:
            Channel ID if available, None otherwise
        """
        if not self.webhook_url:
            return None
        
        try:
            # Discord webhook format: https://discord.com/api/webhooks/{webhook_id}/{webhook_token}
            # We need to make a GET request to get channel_id
            # But webhooks don't expose this easily, so we'll use the thread_id from the first message
            # For now, return None and let the thread_id be set from the first message response
            return None
        except Exception:
            return None

    def _send_webhook(self, embed: Dict, thread_id: Optional[int] = None) -> Optional[int]:
        """
        Send webhook request with retry logic.

        Args:
            embed: Discord embed dictionary
            thread_id: Optional thread ID to send message in thread

        Returns:
            Message ID if wait=true was used and message created, True if successful, False otherwise
        """
        if not self.webhook_url:
            logger.debug("No webhook URL configured, skipping notification")
            return False

        # Check rate limit
        self._check_rate_limit()

        payload = {"embeds": [embed]}
        
        # Build webhook URL - add ?wait=true to get message ID, and thread_id if provided
        webhook_url = self.webhook_url
        if thread_id or self._thread_id:
            # Use stored thread_id if provided, otherwise use parameter
            use_thread_id = thread_id if thread_id is not None else self._thread_id
            if use_thread_id:
                separator = "&" if "?" in webhook_url else "?"
                webhook_url = f"{webhook_url}{separator}thread_id={use_thread_id}"
        
        # Add ?wait=true to get message ID for first message (to create thread)
        if not self._thread_id and thread_id is None:
            separator = "&" if "?" in webhook_url else "?"
            webhook_url = f"{webhook_url}{separator}wait=true"

        # Retry logic with exponential backoff
        for attempt in range(MAX_RETRIES):
            try:
                response = requests.post(
                    webhook_url,
                    json=payload,
                    timeout=REQUEST_TIMEOUT,
                    headers={"Content-Type": "application/json"},
                )

                # Record successful request
                self._record_request()

                # Check response status
                if response.status_code == 200:  # Discord returns 200 with message object when wait=true
                    try:
                        message_data = response.json()
                        message_id = message_data.get("id")
                        channel_id = message_data.get("channel_id")
                        sanitized_url = sanitize_webhook_url(self.webhook_url)
                        logger.debug(f"Notification sent successfully to {sanitized_url}, message ID: {message_id}")
                        
                        # If we don't have a thread_id yet, check if this is in a thread
                        # For forum channels, we get thread_id in the response
                        # For regular channels with threads, we need to check the channel_id
                        if not self._thread_id:
                            thread_id = message_data.get("thread", {}).get("id") if message_data.get("thread") else None
                            if thread_id:
                                # Message was posted in an existing thread
                                self._thread_id = int(thread_id)
                            elif channel_id:
                                # For forum channels, the channel_id of the message IS the thread
                                # We can use this channel_id as the thread_id for subsequent messages
                                # Store channel_id as thread_id - in forum channels this works
                                self._thread_id = int(channel_id)
                        
                        return int(message_id) if message_id else True
                    except (ValueError, KeyError) as e:
                        logger.warning(f"Failed to parse message response: {e}")
                        # If we can't parse message ID, just return True
                        return True
                elif response.status_code == 204:  # Discord returns 204 on success (no wait)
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

    def send_migration_started(
        self, total_accounts: int, total_batches: int, migration_id: Optional[str] = None
    ) -> bool:
        """
        Send initial migration started notification and create thread.

        Args:
            total_accounts: Total number of accounts to migrate
            total_batches: Total number of domain batches
            migration_id: Optional migration identifier

        Returns:
            True if notification sent successfully, False otherwise
        """
        title = f"📧 Migration Started"
        description = f"**Email Migration** has begun"
        
        fields = {
            "Operation": "📧 Email Migration",
            "Total Accounts": str(total_accounts),
            "Total Batches": str(total_batches),
        }
        
        if migration_id:
            fields["Migration ID"] = migration_id

        embed = self._create_embed("migration_started", title, description, fields)

        try:
            # Send with wait=true to get message ID for threading
            result = self._send_webhook(embed, thread_id=None)
            if result:
                logger.info(f"Migration started notification sent, thread_id: {self._thread_id}")
            return bool(result)
        except Exception as e:
            logger.error(f"Failed to send migration started notification: {e}", exc_info=True)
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
        title = f"📧 Account Migration Complete: {account_name}"
        description = f"**Migration** completed for account **{account_name}**"

        fields = {
            "Operation": "📧 Email Migration",
            "Total Messages": str(total),
            "Migrated": f"✅ {migrated}",
            "Failed": f"❌ {failed}" if failed > 0 else "✅ 0",
            "Success Rate": f"{(migrated / total * 100):.1f}%" if total > 0 else "0%",
        }

        embed = self._create_embed("account_complete", title, description, fields)

        try:
            # Send in thread if available
            result = self._send_webhook(embed, thread_id=self._thread_id)
            return bool(result)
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
        title = f"📧 Domain Batch Migration Complete: {domain}"
        description = f"**Migration** batch completed for domain **{domain}**"

        fields = {
            "Operation": "📧 Email Migration",
            "Domain": domain,
            "Accounts Completed": f"✅ {accounts_completed}/{total_accounts}",
            "Completion Rate": f"{(accounts_completed / total_accounts * 100):.1f}%"
            if total_accounts > 0
            else "0%",
        }

        embed = self._create_embed("domain_batch_complete", title, description, fields)

        try:
            # Send in thread if available
            result = self._send_webhook(embed, thread_id=self._thread_id)
            return bool(result)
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
            # Send in thread if available
            result = self._send_webhook(embed, thread_id=self._thread_id)
            return bool(result)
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
