"""Utility functions for imap-tools MailBox creation."""
from typing import Optional

from imap_tools import MailBox, MailBoxStartTls, MailBoxUnencrypted


def create_mailbox(
    host: str, port: int, use_ssl: bool = True, starttls: bool = False
) -> MailBox:
    """
    Create appropriate MailBox instance based on connection settings.

    Args:
        host: IMAP server hostname
        port: IMAP server port
        use_ssl: Whether to use SSL/TLS (default: True)
        starttls: Whether to use STARTTLS (default: False)

    Returns:
        MailBox instance (MailBox, MailBoxStartTls, or MailBoxUnencrypted)
    """
    # Port 993 is standard IMAPS (SSL/TLS), always use SSL for this port
    if use_ssl or port == 993:
        # SSL/TLS connection (default port 993)
        return MailBox(host, port=port)
    elif starttls or port == 143:
        # STARTTLS connection (default port 143)
        # Automatically use STARTTLS for port 143 to satisfy servers requiring encryption
        return MailBoxStartTls(host, port=port)
    else:
        # Unencrypted connection (only for non-standard ports when explicitly requested)
        return MailBoxUnencrypted(host, port=port)
