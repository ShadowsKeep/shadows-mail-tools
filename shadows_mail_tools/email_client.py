"""Email client for IMAP connections and operations."""
import base64
import imaplib
import logging
import time
from enum import Enum
from typing import Callable, List, Optional, Tuple, Union

from shadows_mail_tools.notification_service import NotificationService
from shadows_mail_tools.oauth2_handler import OAuth2Handler, generate_xoauth2_string

logger = logging.getLogger(__name__)


class ErrorType(Enum):
    """Error classification types."""

    TRANSIENT = "transient"  # Retryable errors
    PERMANENT = "permanent"  # Non-retryable errors
    RATE_LIMIT = "rate_limit"  # Rate limit errors requiring manual intervention


# Rate limit error patterns
RATE_LIMIT_PATTERNS = [
    "OVERQUOTA",
    "THROTTLED",
    "RATE LIMIT",
    "RATE_LIMIT",
    "TOO MANY",
    "QUOTA EXCEEDED",
    "BANDWIDTH",
]

# Transient error patterns
TRANSIENT_ERROR_PATTERNS = [
    "TIMEOUT",
    "TEMPORARY",
    "TRY AGAIN",
    "SERVICE UNAVAILABLE",
    "CONNECTION",
    "NETWORK",
]

# Permanent error patterns
PERMANENT_ERROR_PATTERNS = [
    "AUTHENTICATION",
    "INVALID",
    "PERMISSION DENIED",
    "NOT FOUND",
    "NO SUCH",
    "BAD",
]


class EmailClient:
    """IMAP email client for connecting to email servers."""

    def __init__(
        self,
        host: str,
        port: int = 993,
        use_ssl: bool = True,
        max_retries: int = 3,
        retry_delay: float = 1.0,
        backoff_multiplier: float = 2.0,
        notification_service: Optional[NotificationService] = None,
    ):
        """Initialize email client.

        Args:
            host: IMAP server hostname
            port: IMAP server port (default: 993 for SSL)
            use_ssl: Whether to use SSL/TLS (default: True)
            max_retries: Maximum retry attempts for transient errors (default: 3)
            retry_delay: Initial retry delay in seconds (default: 1.0)
            backoff_multiplier: Exponential backoff multiplier (default: 2.0)
            notification_service: Optional notification service for rate limit alerts
        """
        self.host = host
        self.port = port
        self.use_ssl = use_ssl
        self.connection: Optional[Union[imaplib.IMAP4, imaplib.IMAP4_SSL]] = None
        self.authenticated = False
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.backoff_multiplier = backoff_multiplier
        self.notification_service = notification_service
        self._rate_limited = False

    def connect(
        self,
        username: str,
        password: Optional[str] = None,
        auth_method: str = "basic",
        oauth2_handler: Optional[OAuth2Handler] = None,
    ) -> bool:
        """Connect and authenticate to the email server.

        Args:
            username: Email username
            password: Email password (required for basic auth)
            auth_method: Authentication method ("basic" or "oauth2")
            oauth2_handler: OAuth2Handler instance (required for oauth2 auth)

        Returns:
            True if connection successful, False otherwise
        """
        try:
            if self.use_ssl:
                self.connection = imaplib.IMAP4_SSL(self.host, self.port)
            else:
                self.connection = imaplib.IMAP4(self.host, self.port)

            if auth_method == "oauth2":
                if not oauth2_handler:
                    logger.error("OAuth2 handler required for OAuth2 authentication")
                    self.authenticated = False
                    return False

                # Get access token
                try:
                    access_token, _ = oauth2_handler.get_access_token(username)
                except ValueError as e:
                    logger.error(f"Failed to get OAuth2 access token: {e}")
                    self.authenticated = False
                    return False

                # Authenticate using XOAUTH2
                if self._authenticate_xoauth2(username, access_token):
                    self.authenticated = True
                    logger.info(f"Successfully connected to {self.host} using OAuth2")
                    return True
                else:
                    self.authenticated = False
                    return False

            else:
                # Basic authentication
                if not password:
                    logger.error("Password required for basic authentication")
                    self.authenticated = False
                    return False

                self.connection.login(username, password)
                self.authenticated = True
                logger.info(f"Successfully connected to {self.host} using basic auth")
                return True

        except imaplib.IMAP4.error as e:
            logger.error(f"IMAP authentication error: {e}")
            self.authenticated = False
            return False
        except Exception as e:
            logger.error(f"Connection error: {e}")
            self.authenticated = False
            return False

    def _authenticate_xoauth2(self, username: str, access_token: str) -> bool:
        """
        Authenticate using XOAUTH2 mechanism.

        Args:
            username: Email username
            access_token: OAuth2 access token

        Returns:
            True if authentication successful, False otherwise
        """
        try:
            # Generate XOAUTH2 string
            xoauth2_string = generate_xoauth2_string(username, access_token)

            # Send AUTHENTICATE command manually
            tag = self.connection._new_tag()
            cmd = f"{tag} AUTHENTICATE XOAUTH2"
            self.connection.send(f"{cmd}\r\n".encode("utf-8"))

            # Read response (should be "+" or error)
            response = self.connection.readline().decode("utf-8").strip()

            if response.startswith("+"):
                # Send base64-encoded XOAUTH2 string
                self.connection.send(f"{xoauth2_string}\r\n".encode("utf-8"))

                # Read final response
                response = self.connection.readline().decode("utf-8").strip()

                if response.startswith(f"{tag} OK"):
                    return True
                else:
                    logger.error(f"XOAUTH2 authentication failed: {response}")
                    return False
            elif response.startswith(f"{tag} NO") or response.startswith(f"{tag} BAD"):
                logger.error(f"XOAUTH2 authentication failed: {response}")
                return False
            else:
                # Try to read more lines for multi-line responses
                lines_read = 0
                while lines_read < 10:  # Limit to prevent infinite loop
                    line = self.connection.readline().decode("utf-8").strip()
                    if line.startswith(f"{tag} OK"):
                        return True
                    elif line.startswith(f"{tag} NO") or line.startswith(f"{tag} BAD"):
                        logger.error(f"XOAUTH2 authentication failed: {line}")
                        return False
                    if not line:
                        break
                    lines_read += 1

                logger.error(f"XOAUTH2 authentication failed: unexpected response")
                return False

        except Exception as e:
            logger.error(f"XOAUTH2 authentication error: {e}")
            return False

    def _classify_error(self, error: Exception) -> ErrorType:
        """
        Classify error as transient, permanent, or rate limit.

        Args:
            error: Exception to classify

        Returns:
            ErrorType classification
        """
        error_str = str(error).upper()

        # Check for rate limit errors
        for pattern in RATE_LIMIT_PATTERNS:
            if pattern in error_str:
                return ErrorType.RATE_LIMIT

        # Check for permanent errors
        for pattern in PERMANENT_ERROR_PATTERNS:
            if pattern in error_str:
                return ErrorType.PERMANENT

        # Check for transient errors
        for pattern in TRANSIENT_ERROR_PATTERNS:
            if pattern in error_str:
                return ErrorType.TRANSIENT

        # Default: classify IMAP errors as transient, others as permanent
        if isinstance(error, (imaplib.IMAP4.error, imaplib.IMAP4.abort)):
            # Check IMAP response codes
            if "AUTHENTICATIONFAILED" in error_str or "LOGIN" in error_str:
                return ErrorType.PERMANENT
            return ErrorType.TRANSIENT

        # Connection errors are typically transient
        if isinstance(error, (ConnectionError, TimeoutError)):
            return ErrorType.TRANSIENT

        # Default to permanent for unknown errors
        return ErrorType.PERMANENT

    def _handle_rate_limit(self, error: Exception, operation: str) -> None:
        """
        Handle rate limit error by sending notification and marking as rate limited.

        Args:
            error: Rate limit error
            operation: Operation that triggered rate limit
        """
        self._rate_limited = True
        error_msg = str(error)

        logger.error(f"Rate limit detected for {operation}: {error_msg}")

        if self.notification_service:
            try:
                self.notification_service.send_error(
                    error_type="IMAP Rate Limit",
                    message=f"Rate limit detected on {self.host} during {operation}. Manual intervention required.",
                    account_name=f"{self.host}:{self.port}",
                )
            except Exception as e:
                logger.warning(f"Failed to send rate limit notification: {e}")

    def _retry_with_backoff(
        self, func: Callable, *args, operation_name: str = "", **kwargs
    ):
        """
        Execute function with retry logic and exponential backoff.

        Args:
            func: Function to execute
            *args: Positional arguments for function
            operation_name: Name of operation for logging
            **kwargs: Keyword arguments for function

        Returns:
            Function result

        Raises:
            Exception: If all retries exhausted or permanent error
        """
        last_exception = None
        delay = self.retry_delay

        for attempt in range(self.max_retries + 1):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                last_exception = e
                error_type = self._classify_error(e)

                # Permanent errors: fail immediately
                if error_type == ErrorType.PERMANENT:
                    logger.error(f"Permanent error in {operation_name}: {e}")
                    raise

                # Rate limit errors: notify and raise
                if error_type == ErrorType.RATE_LIMIT:
                    self._handle_rate_limit(e, operation_name or str(func))
                    raise

                # Transient errors: retry with backoff
                if attempt < self.max_retries:
                    logger.warning(
                        f"Transient error in {operation_name} (attempt {attempt + 1}/{self.max_retries + 1}): {e}"
                    )
                    logger.info(f"Retrying in {delay}s...")
                    time.sleep(delay)
                    delay *= self.backoff_multiplier
                else:
                    logger.error(f"Max retries exceeded for {operation_name}: {e}")
                    raise

        # Should not reach here, but raise last exception if we do
        if last_exception:
            raise last_exception

    def list_folders(self) -> List[str]:
        """List all available folders/mailboxes.

        Returns:
            List of folder names
        """
        if not self.authenticated or not self.connection:
            return []

        def _list():
            # Try different LIST commands - some servers need explicit pattern
            # First try: list() - lists all folders
            # Second try: list('', '*') - explicit pattern for all folders
            status, folders = self.connection.list()
            
            # If first attempt fails or returns empty, try with explicit pattern
            if status != "OK" or not folders:
                logger.debug(f"Initial LIST returned status={status}, trying with explicit pattern...")
                try:
                    status, folders = self.connection.list('', '*')
                except Exception as e:
                    logger.debug(f"LIST with pattern failed: {e}, using original result")
            
            if status == "OK" and folders:
                logger.info(f"LIST command returned {len(folders)} folder entries")
                folder_names = []
                for idx, folder in enumerate(folders):
                    try:
                        # Parse folder string (format: '(\\HasNoChildren) "/" "INBOX"')
                        if isinstance(folder, bytes):
                            folder_str = folder.decode('utf-8', errors='replace')
                        else:
                            folder_str = str(folder)
                        
                        logger.info(f"Folder entry {idx + 1}: {folder_str}")
                        
                        # Extract folder name from IMAP LIST response
                        # Format can vary:
                        # 1. '(\\HasNoChildren) "/" "INBOX"' (quoted, with separator)
                        # 2. '"/" "INBOX"' (quoted, simple)
                        # 3. '(\\HasNoChildren) "." INBOX' (unquoted, with dot separator) - THIS SERVER'S FORMAT
                        # 4. '(\\HasNoChildren) "." "INBOX"' (quoted, with dot separator)
                        
                        folder_name = None
                        parsed = False
                        
                        # Strategy 1: Handle unquoted format with dot separator (this server's format)
                        # Format: '(\HasNoChildren) "." INBOX' or '(\HasNoChildren) "." INBOX.recuring'
                        # The separator is ' "." ' (space, dot in quotes, space) followed by folder name
                        # Check this FIRST since it's what this server uses
                        if ' "." ' in folder_str:
                            logger.debug(f"Found unquoted dot format, splitting by ' \"\" '")
                            parts = folder_str.split(' "." ')
                            logger.debug(f"Split result: {parts}")
                            if len(parts) >= 2:
                                # Last part is the folder name
                                folder_name = parts[-1].strip()
                                logger.debug(f"Extracted folder name (before cleanup): {repr(folder_name)}")
                                # Remove any trailing whitespace, quotes, or parentheses
                                folder_name = folder_name.strip('"').strip(')').strip()
                                logger.debug(f"Extracted folder name (after cleanup): {repr(folder_name)}")
                                if folder_name and folder_name != "." and len(folder_name) > 0:
                                    folder_names.append(folder_name)
                                    logger.info(f"Added folder (unquoted dot format): {folder_name}")
                                    parsed = True
                                else:
                                    logger.warning(f"Folder name '{folder_name}' is invalid after cleanup")
                            else:
                                logger.warning(f"Split by ' \"\" ' resulted in {len(parts)} parts, expected >= 2")
                        else:
                            logger.debug(f"String does not contain ' \"\" ' pattern")
                        
                        # Strategy 2: Try quoted format (for other servers) - but skip if we already found one
                        if not parsed:
                            # Only try quoted format if there are actual quotes AND we haven't parsed yet
                            # Be careful not to match the ' "." ' separator itself
                            quoted_parts = [p for p in folder_str.split('"') if p.strip() and p.strip() not in ['/', '.']]
                            if len(quoted_parts) >= 2 and ' "." ' not in folder_str:
                                # This is a different format (quoted with slash separator)
                                folder_name = quoted_parts[-1].strip()
                                if folder_name and folder_name != "." and len(folder_name.strip()) > 0:
                                    folder_names.append(folder_name)
                                    logger.info(f"Added folder (quoted format): {folder_name}")
                                    parsed = True
                        
                        # Strategy 3: Fallback - extract last word that's not a flag or separator
                        if not parsed:
                            logger.debug(f"Standard parsing failed for entry {idx + 1}, trying fallback: {folder_str[:200]}")
                            # Find the last meaningful word (not flags, not separators)
                            words = folder_str.split()
                            # Look backwards for folder name (usually after flags and separator)
                            skip_tokens = ['/', '.', '\\HasNoChildren', '\\HasChildren', '\\Noselect', 
                                          '\\UnMarked', '\\Marked', '\\Archive', '\\Trash', '\\Drafts', 
                                          '\\Sent', '\\Junk', '"."']
                            for word in reversed(words):
                                word_clean = word.strip('()"')
                                if word_clean and word_clean not in skip_tokens:
                                    # Check if it looks like a folder name (not starting with backslash)
                                    if len(word_clean) > 0 and not word_clean.startswith('\\'):
                                        folder_names.append(word_clean)
                                        logger.info(f"Added folder (fallback word parse): {word_clean}")
                                        parsed = True
                                        break
                            
                            if not parsed:
                                logger.warning(f"Could not parse folder entry {idx + 1}: {folder_str[:200]}")
                    except Exception as e:
                        logger.error(f"Error parsing folder entry {idx + 1}: {e}, folder data: {repr(folder)[:200]}")
                        continue
                
                logger.info(f"Successfully parsed {len(folder_names)} folder(s) from {len(folders)} entries")
                if folder_names:
                    logger.info(f"Folders found: {', '.join(folder_names)}")
                return folder_names
            else:
                logger.warning(f"LIST command failed or returned no folders: status={status}, folders={folders}")
                # Fallback: Try to access INBOX directly as it's almost always available
                logger.info("Attempting fallback: checking if INBOX is accessible...")
                try:
                    inbox_status, _ = self.connection.select("INBOX", readonly=True)
                    if inbox_status == "OK":
                        logger.info("INBOX is accessible, adding it to folder list")
                        return ["INBOX"]
                except Exception as e:
                    logger.debug(f"INBOX fallback failed: {e}")
            return []

        try:
            return self._retry_with_backoff(_list, operation_name="list_folders")
        except Exception as e:
            logger.error(f"Error listing folders: {e}")
            return []

    def get_message_count(self, folder: str = "INBOX") -> int:
        """Get the number of messages in a folder.

        Args:
            folder: Folder name (default: "INBOX")

        Returns:
            Number of messages, or 0 on error
        """
        if not self.authenticated or not self.connection:
            return 0

        def _get_count():
            status, data = self.connection.select(folder, readonly=True)
            if status == "OK":
                return int(data[0])
            return 0

        try:
            return self._retry_with_backoff(_get_count, operation_name=f"get_message_count({folder})")
        except Exception as e:
            logger.error(f"Error getting message count: {e}")
            return 0

    def fetch_messages(
        self, folder: str = "INBOX", limit: Optional[int] = None
    ) -> List[Tuple[str, bytes]]:
        """Fetch messages from a folder.

        Args:
            folder: Folder name (default: "INBOX")
            limit: Maximum number of messages to fetch (None for all)

        Returns:
            List of tuples (message_id, message_data)
        """
        if not self.authenticated or not self.connection:
            return []

        def _fetch():
            status, _ = self.connection.select(folder, readonly=True)
            if status != "OK":
                return []

            status, messages = self.connection.search(None, "ALL")
            if status != "OK":
                return []

            message_ids = messages[0].split()
            if limit:
                message_ids = message_ids[:limit]

            fetched_messages = []
            for msg_id in message_ids:
                status, data = self.connection.fetch(msg_id, "(RFC822)")
                if status == "OK" and data and len(data) > 0:
                    msg_data = data[0]
                    if isinstance(msg_data, tuple) and len(msg_data) > 1:
                        msg_id_str = msg_id.decode() if isinstance(msg_id, bytes) else str(msg_id)
                        msg_content = msg_data[1] if isinstance(msg_data[1], bytes) else bytes()
                        fetched_messages.append((msg_id_str, msg_content))

            return fetched_messages

        try:
            return self._retry_with_backoff(_fetch, operation_name=f"fetch_messages({folder})")
        except Exception as e:
            logger.error(f"Error fetching messages: {e}")
            return []

    def upload_message(self, folder: str, message_data: bytes) -> bool:
        """Upload a message to a folder.

        Args:
            folder: Target folder name
            message_data: Raw email message data

        Returns:
            True if successful, False otherwise
        """
        if not self.authenticated or not self.connection:
            return False

        def _upload():
            status, _ = self.connection.select(folder)
            if status != "OK":
                # Try to create folder if it doesn't exist
                self.connection.create(folder)
                status, _ = self.connection.select(folder)
                if status != "OK":
                    return False

            self.connection.append(folder, None, None, message_data)
            return True

        try:
            return self._retry_with_backoff(_upload, operation_name=f"upload_message({folder})")
        except Exception as e:
            logger.error(f"Error uploading message: {e}")
            return False

    @property
    def is_rate_limited(self) -> bool:
        """
        Check if client is currently rate limited.

        Returns:
            True if rate limited, False otherwise
        """
        return self._rate_limited

    def clear_rate_limit(self) -> None:
        """Clear rate limit flag."""
        self._rate_limited = False

    def disconnect(self):
        """Disconnect from the email server."""
        if self.connection:
            try:
                # Try to close the selected mailbox first (only works if in SELECTED state)
                # If we're in AUTH state (e.g., folder selection failed), this will fail
                # but that's okay - we can still logout
                try:
                    self.connection.close()
                except Exception as close_error:
                    # Close failed (likely because we're not in SELECTED state)
                    # This is expected if folder selection failed, so we just log at debug level
                    logger.debug(f"Could not close mailbox (connection may not be in SELECTED state): {close_error}")
                
                # Always try to logout, regardless of close() result
                self.connection.logout()
            except Exception as e:
                logger.error(f"Error disconnecting: {e}")
            finally:
                self.connection = None
                self.authenticated = False

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.disconnect()
