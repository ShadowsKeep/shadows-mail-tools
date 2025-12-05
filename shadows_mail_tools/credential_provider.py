"""Credential provider for loading credentials from multiple sources."""
import base64
import json
import logging
import os
from getpass import getpass
from pathlib import Path
from typing import Dict, Optional, Tuple

from shadows_mail_tools.crypto_utils import (
    decrypt_credential,
    derive_key_from_password,
    encrypt_credential,
    generate_salt,
    secure_clear_string,
)
from shadows_mail_tools.platform_utils import PlatformUtils

logger = logging.getLogger(__name__)

# Try to import keyring for Windows Credential Manager
try:
    import keyring

    KEYRING_AVAILABLE = True
except ImportError:
    KEYRING_AVAILABLE = False
    keyring = None

# Default location for encrypted credentials file
DEFAULT_CREDENTIALS_FILE = Path.home() / ".shadows-mail-tools" / "credentials.enc"
DEFAULT_SALT_FILE = Path.home() / ".shadows-mail-tools" / "salt.bin"

# Environment variable prefix
ENV_VAR_PREFIX = "SHADOWS_CRED"


class CredentialProvider:
    """Provides credentials from multiple sources with priority ordering."""

    def __init__(
        self,
        credentials_file: Optional[Path] = None,
        master_password: Optional[str] = None,
    ):
        """
        Initialize the credential provider.

        Args:
            credentials_file: Path to encrypted credentials file (default: ~/.shadows-mail-tools/credentials.enc)
            master_password: Master password for decrypting credentials (prompted if not provided)
        """
        self.credentials_file = credentials_file or DEFAULT_CREDENTIALS_FILE
        self.salt_file = DEFAULT_SALT_FILE
        self._master_password: Optional[str] = master_password
        self._encryption_key: Optional[bytes] = None
        self._encrypted_credentials: Optional[Dict[str, Dict[str, bytes]]] = None

    def _get_master_password(self) -> str:
        """
        Get master password, prompting user if not already set.

        Returns:
            Master password string
        """
        if self._master_password is None:
            self._master_password = getpass("Enter master password for encrypted credentials: ")
        return self._master_password

    def _get_encryption_key(self) -> bytes:
        """
        Get or derive encryption key from master password.

        Returns:
            Encryption key bytes
        """
        if self._encryption_key is not None:
            return self._encryption_key

        master_password = self._get_master_password()

        # Load or generate salt
        if self.salt_file.exists():
            salt = self.salt_file.read_bytes()
        else:
            salt = generate_salt()
            # Create directory if it doesn't exist
            self.salt_file.parent.mkdir(parents=True, exist_ok=True)
            self.salt_file.write_bytes(salt)

        self._encryption_key = derive_key_from_password(master_password, salt)
        return self._encryption_key

    def _load_encrypted_credentials(self) -> Dict[str, Dict[str, bytes]]:
        """
        Load encrypted credentials from file.

        Returns:
            Dictionary mapping credential_ref to {username: encrypted_bytes, password: encrypted_bytes}

        Raises:
            FileNotFoundError: If credentials file doesn't exist
            ValueError: If file format is invalid or decryption fails
        """
        if self._encrypted_credentials is not None:
            return self._encrypted_credentials

        if not self.credentials_file.exists():
            return {}

        try:
            # File format: JSON with base64-encoded encrypted credentials
            data = json.loads(self.credentials_file.read_text(encoding="utf-8"))

            if not isinstance(data, dict):
                raise ValueError("Invalid credentials file format: expected dictionary")

            # Decode base64 strings back to bytes
            encrypted_creds = {}
            for cred_ref, cred_data in data.items():
                if not isinstance(cred_data, dict):
                    raise ValueError(f"Invalid format for credential {cred_ref}")
                encrypted_creds[cred_ref] = {
                    "username": base64.b64decode(cred_data["username"]),
                    "password": base64.b64decode(cred_data["password"]),
                }

            self._encrypted_credentials = encrypted_creds
            return encrypted_creds
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in credentials file: {e}") from e
        except Exception as e:
            raise ValueError(f"Failed to load encrypted credentials: {e}") from e

    def _get_credential_from_keyring(self, credential_ref: str) -> Optional[Tuple[str, str]]:
        """
        Get credentials from Windows Credential Manager (via keyring).

        Args:
            credential_ref: Credential reference identifier

        Returns:
            Tuple of (username, password) if found, None otherwise
        """
        if not KEYRING_AVAILABLE or not PlatformUtils.is_windows():
            return None

        try:
            service_name = "shadows-mail-tools"
            username_key = f"{credential_ref}_username"
            password_key = f"{credential_ref}_password"

            username = keyring.get_password(service_name, username_key)
            password = keyring.get_password(service_name, password_key)

            if username and password:
                logger.debug(f"Credentials for {credential_ref} loaded from Windows Credential Manager")
                return (username, password)

            return None
        except Exception as e:
            logger.debug(f"Could not load credentials from keyring for {credential_ref}: {e}")
            return None

    def _get_credential_from_env(self, credential_ref: str) -> Optional[Tuple[str, str]]:
        """
        Get credentials from environment variables.

        Args:
            credential_ref: Credential reference identifier

        Returns:
            Tuple of (username, password) if found, None otherwise
        """
        username_var = f"{ENV_VAR_PREFIX}_{credential_ref.upper()}_USER"
        password_var = f"{ENV_VAR_PREFIX}_{credential_ref.upper()}_PASS"

        username = os.environ.get(username_var)
        password = os.environ.get(password_var)

        if username and password:
            logger.debug(f"Credentials for {credential_ref} loaded from environment variables")
            return (username, password)

        return None

    def _get_credential_from_file(self, credential_ref: str) -> Optional[Tuple[str, str]]:
        """
        Get credentials from encrypted file.

        Args:
            credential_ref: Credential reference identifier

        Returns:
            Tuple of (username, password) if found, None otherwise

        Raises:
            ValueError: If decryption fails
        """
        try:
            encrypted_creds = self._load_encrypted_credentials()
        except FileNotFoundError:
            return None

        if credential_ref not in encrypted_creds:
            return None

        try:
            key = self._get_encryption_key()
            encrypted_data = encrypted_creds[credential_ref]

            username = decrypt_credential(encrypted_data["username"], key)
            password = decrypt_credential(encrypted_data["password"], key)

            logger.debug(f"Credentials for {credential_ref} loaded from encrypted file")
            return (username, password)
        except ValueError as e:
            logger.error(f"Failed to decrypt credentials for {credential_ref}: {e}")
            raise

    def _get_credential_from_prompt(self, credential_ref: str) -> Tuple[str, str]:
        """
        Get credentials from interactive prompt.

        Args:
            credential_ref: Credential reference identifier

        Returns:
            Tuple of (username, password)
        """
        print(f"Enter credentials for {credential_ref}:")
        username = input(f"Username for {credential_ref}: ")
        password = getpass(f"Password for {credential_ref}: ")

        logger.debug(f"Credentials for {credential_ref} obtained from interactive prompt")
        return (username, password)

    def get_credential(self, credential_ref: str) -> Tuple[str, str]:
        """
        Get credentials using priority order: Windows Credential Manager (Windows only) →
        env vars → encrypted file → prompt.

        Args:
            credential_ref: Credential reference identifier (e.g., "gmail_user1")

        Returns:
            Tuple of (username, password)

        Raises:
            ValueError: If credential decryption fails
        """
        # Priority 1: Windows Credential Manager (Windows only)
        if PlatformUtils.is_windows():
            creds = self._get_credential_from_keyring(credential_ref)
            if creds:
                return creds

        # Priority 2: Environment variables
        creds = self._get_credential_from_env(credential_ref)
        if creds:
            return creds

        # Priority 3: Encrypted file
        creds = self._get_credential_from_file(credential_ref)
        if creds:
            return creds

        # Priority 4: Interactive prompt
        return self._get_credential_from_prompt(credential_ref)

    def store_credential_in_keyring(self, credential_ref: str, username: str, password: str) -> bool:
        """
        Store credentials in Windows Credential Manager (via keyring).

        Args:
            credential_ref: Credential reference identifier
            username: Username to store
            password: Password to store

        Returns:
            True if stored successfully, False otherwise
        """
        if not KEYRING_AVAILABLE or not PlatformUtils.is_windows():
            return False

        try:
            service_name = "shadows-mail-tools"
            username_key = f"{credential_ref}_username"
            password_key = f"{credential_ref}_password"

            keyring.set_password(service_name, username_key, username)
            keyring.set_password(service_name, password_key, password)

            logger.debug(f"Credentials for {credential_ref} stored in Windows Credential Manager")
            return True
        except Exception as e:
            logger.warning(f"Failed to store credentials in keyring for {credential_ref}: {e}")
            return False

    def store_credential(
        self, credential_ref: str, username: str, password: str, overwrite: bool = False
    ) -> None:
        """
        Store credentials in encrypted file.

        Args:
            credential_ref: Credential reference identifier
            username: Username to store
            password: Password to store
            overwrite: Whether to overwrite existing credentials

        Raises:
            ValueError: If credential_ref already exists and overwrite=False
            ValueError: If encryption fails
        """
        # Load existing credentials
        try:
            encrypted_creds = self._load_encrypted_credentials()
        except FileNotFoundError:
            encrypted_creds = {}

        if credential_ref in encrypted_creds and not overwrite:
            raise ValueError(f"Credential {credential_ref} already exists. Use overwrite=True to replace.")

        try:
            key = self._get_encryption_key()

            encrypted_username = encrypt_credential(username, key)
            encrypted_password = encrypt_credential(password, key)

            encrypted_creds[credential_ref] = {
                "username": encrypted_username,
                "password": encrypted_password,
            }

            # Save to file (base64-encode for JSON storage)
            data = {}
            for cred_ref, cred_data in encrypted_creds.items():
                data[cred_ref] = {
                    "username": base64.b64encode(cred_data["username"]).decode("utf-8"),
                    "password": base64.b64encode(cred_data["password"]).decode("utf-8"),
                }

            # Create directory if it doesn't exist
            self.credentials_file.parent.mkdir(parents=True, exist_ok=True)
            self.credentials_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

            # Update cached credentials
            self._encrypted_credentials = encrypted_creds

            logger.info(f"Stored credentials for {credential_ref} in encrypted file")
        except Exception as e:
            raise ValueError(f"Failed to store credentials: {e}") from e
        finally:
            # Securely clear credentials from memory
            secure_clear_string(username)
            secure_clear_string(password)

    def clear_master_password(self) -> None:
        """Clear master password and encryption key from memory."""
        if self._master_password:
            secure_clear_string(self._master_password)
            self._master_password = None
        self._encryption_key = None

    def __del__(self):
        """Cleanup: clear sensitive data from memory."""
        self.clear_master_password()
