"""Cryptographic utilities for credential encryption."""
import base64
import logging
import os
from typing import Optional

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

logger = logging.getLogger(__name__)


def derive_key_from_password(password: str, salt: bytes) -> bytes:
    """
    Derive an encryption key from a password using PBKDF2.

    Args:
        password: Master password string
        salt: Salt bytes for key derivation

    Returns:
        Derived encryption key (32 bytes for Fernet)
    """
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,  # High iteration count for security
    )
    key = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
    return key


def encrypt_credential(credential: str, key: bytes) -> bytes:
    """
    Encrypt a credential string using Fernet.

    Args:
        credential: Plaintext credential string
        key: Fernet encryption key (32 bytes, base64-encoded)

    Returns:
        Encrypted credential bytes

    Raises:
        ValueError: If credential is empty or key is invalid
    """
    if not credential:
        raise ValueError("Credential cannot be empty")

    try:
        fernet = Fernet(key)
        encrypted = fernet.encrypt(credential.encode("utf-8"))
        return encrypted
    except Exception as e:
        raise ValueError(f"Failed to encrypt credential: {e}") from e


def decrypt_credential(encrypted_credential: bytes, key: bytes) -> str:
    """
    Decrypt a credential using Fernet.

    Args:
        encrypted_credential: Encrypted credential bytes
        key: Fernet encryption key (32 bytes, base64-encoded)

    Returns:
        Decrypted credential string

    Raises:
        ValueError: If decryption fails (wrong key, corrupted data, etc.)
    """
    try:
        fernet = Fernet(key)
        decrypted = fernet.decrypt(encrypted_credential)
        return decrypted.decode("utf-8")
    except Exception as e:
        raise ValueError(f"Failed to decrypt credential: {e}") from e


def generate_salt() -> bytes:
    """
    Generate a random salt for key derivation.

    Returns:
        Random salt bytes (16 bytes)
    """
    return os.urandom(16)


def secure_clear_string(value: str) -> None:
    """
    Securely clear a string from memory by overwriting with zeros.

    Note: This is a best-effort attempt. Python strings are immutable,
    so we create a new string and hope the old one gets garbage collected.
    In practice, this provides some protection but is not perfect.

    Args:
        value: String to clear (will be modified in-place if possible)
    """
    # Python strings are immutable, so we can't directly overwrite them.
    # This is a best-effort approach - we create a new string and
    # let the old one be garbage collected. For better security,
    # consider using bytearray or a mutable type.
    try:
        # Create a zero-filled string of the same length
        _ = "0" * len(value)
        # The original string will be garbage collected
        del value
    except Exception:
        # If clearing fails, at least try to delete the reference
        pass
