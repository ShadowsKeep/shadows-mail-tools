"""Email client for IMAP connections and operations."""
import imaplib
import logging
from typing import List, Optional, Tuple, Union

logger = logging.getLogger(__name__)


class EmailClient:
    """IMAP email client for connecting to email servers."""

    def __init__(self, host: str, port: int = 993, use_ssl: bool = True):
        """Initialize email client.

        Args:
            host: IMAP server hostname
            port: IMAP server port (default: 993 for SSL)
            use_ssl: Whether to use SSL/TLS (default: True)
        """
        self.host = host
        self.port = port
        self.use_ssl = use_ssl
        self.connection: Optional[Union[imaplib.IMAP4, imaplib.IMAP4_SSL]] = None
        self.authenticated = False

    def connect(self, username: str, password: str) -> bool:
        """Connect and authenticate to the email server.

        Args:
            username: Email username
            password: Email password

        Returns:
            True if connection successful, False otherwise
        """
        try:
            if self.use_ssl:
                self.connection = imaplib.IMAP4_SSL(self.host, self.port)
            else:
                self.connection = imaplib.IMAP4(self.host, self.port)

            self.connection.login(username, password)
            self.authenticated = True
            logger.info(f"Successfully connected to {self.host}")
            return True
        except imaplib.IMAP4.error as e:
            logger.error(f"IMAP authentication error: {e}")
            self.authenticated = False
            return False
        except Exception as e:
            logger.error(f"Connection error: {e}")
            self.authenticated = False
            return False

    def list_folders(self) -> List[str]:
        """List all available folders/mailboxes.

        Returns:
            List of folder names
        """
        if not self.authenticated or not self.connection:
            return []

        try:
            status, folders = self.connection.list()
            if status == "OK":
                folder_names = []
                for folder in folders:
                    # Parse folder string (format: '(\\HasNoChildren) "/" "INBOX"')
                    if isinstance(folder, bytes):
                        parts = folder.decode().split('"')
                        if len(parts) >= 3:
                            folder_names.append(parts[-2])
                return folder_names
            return []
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

        try:
            status, data = self.connection.select(folder, readonly=True)
            if status == "OK":
                return int(data[0])
            return 0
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

        try:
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

        try:
            status, _ = self.connection.select(folder)
            if status != "OK":
                # Try to create folder if it doesn't exist
                self.connection.create(folder)
                status, _ = self.connection.select(folder)
                if status != "OK":
                    return False

            self.connection.append(folder, None, None, message_data)
            return True
        except Exception as e:
            logger.error(f"Error uploading message: {e}")
            return False

    def disconnect(self):
        """Disconnect from the email server."""
        if self.connection:
            try:
                self.connection.close()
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
