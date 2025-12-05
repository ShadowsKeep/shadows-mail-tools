"""Tests for credential provider."""
import base64
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

from shadows_mail_tools.credential_provider import (
    CredentialProvider,
    DEFAULT_CREDENTIALS_FILE,
    DEFAULT_SALT_FILE,
)
from shadows_mail_tools.crypto_utils import decrypt_credential, derive_key_from_password


class TestCredentialProvider:
    """Test cases for CredentialProvider."""

    def test_get_credential_from_env(self, monkeypatch):
        """Test loading credentials from environment variables."""
        credential_ref = "test_cred"
        test_username = "test_user"
        test_password = "test_pass"

        monkeypatch.setenv(f"SHADOWS_CRED_{credential_ref.upper()}_USER", test_username)
        monkeypatch.setenv(f"SHADOWS_CRED_{credential_ref.upper()}_PASS", test_password)

        provider = CredentialProvider()
        username, password = provider.get_credential(credential_ref)

        assert username == test_username
        assert password == test_password

    def test_get_credential_from_env_partial(self, monkeypatch):
        """Test that partial environment variables fall back to next source."""
        credential_ref = "test_cred"
        test_username = "test_user"

        monkeypatch.setenv(f"SHADOWS_CRED_{credential_ref.upper()}_USER", test_username)
        # Missing password env var

        provider = CredentialProvider()

        # Should fall back to prompt (mocked)
        with patch.object(provider, "_get_credential_from_prompt") as mock_prompt:
            mock_prompt.return_value = (test_username, "prompted_password")
            username, password = provider.get_credential(credential_ref)

            # Should have called prompt since password was missing
            mock_prompt.assert_called_once_with(credential_ref)

    def test_get_credential_from_file(self, tmp_path):
        """Test loading credentials from encrypted file."""
        credential_ref = "test_cred"
        test_username = "test_user"
        test_password = "test_pass"
        master_password = "master_pass123"

        # Create temporary credentials file
        cred_file = tmp_path / "credentials.enc"
        salt_file = tmp_path / "salt.bin"

        # Generate salt and key
        from shadows_mail_tools.crypto_utils import generate_salt, encrypt_credential

        salt = generate_salt()
        salt_file.write_bytes(salt)
        key = derive_key_from_password(master_password, salt)

        # Encrypt credentials
        encrypted_username = encrypt_credential(test_username, key)
        encrypted_password = encrypt_credential(test_password, key)

        # Create JSON file
        data = {
            credential_ref: {
                "username": base64.b64encode(encrypted_username).decode("utf-8"),
                "password": base64.b64encode(encrypted_password).decode("utf-8"),
            }
        }
        cred_file.write_text(json.dumps(data), encoding="utf-8")

        # Test loading
        provider = CredentialProvider(
            credentials_file=cred_file, master_password=master_password
        )
        username, password = provider.get_credential(credential_ref)

        assert username == test_username
        assert password == test_password

    def test_get_credential_from_prompt(self, monkeypatch):
        """Test interactive prompt fallback."""
        credential_ref = "test_cred"
        test_username = "test_user"
        test_password = "test_pass"

        # Mock input and getpass
        with patch("builtins.input", return_value=test_username):
            with patch("getpass.getpass", return_value=test_password):
                provider = CredentialProvider()
                username, password = provider.get_credential(credential_ref)

                assert username == test_username
                assert password == test_password

    def test_get_credential_priority_order(self, monkeypatch, tmp_path):
        """Test that priority order is respected: env → file → prompt."""
        credential_ref = "test_cred"
        env_username = "env_user"
        env_password = "env_pass"
        file_username = "file_user"
        file_password = "file_pass"
        master_password = "master_pass123"

        # Set environment variables (highest priority)
        monkeypatch.setenv(f"SHADOWS_CRED_{credential_ref.upper()}_USER", env_username)
        monkeypatch.setenv(f"SHADOWS_CRED_{credential_ref.upper()}_PASS", env_password)

        # Create encrypted file (second priority)
        cred_file = tmp_path / "credentials.enc"
        salt_file = tmp_path / "salt.bin"

        from shadows_mail_tools.crypto_utils import generate_salt, encrypt_credential

        salt = generate_salt()
        salt_file.write_bytes(salt)
        key = derive_key_from_password(master_password, salt)

        encrypted_username = encrypt_credential(file_username, key)
        encrypted_password = encrypt_credential(file_password, key)

        data = {
            credential_ref: {
                "username": base64.b64encode(encrypted_username).decode("utf-8"),
                "password": base64.b64encode(encrypted_password).decode("utf-8"),
            }
        }
        cred_file.write_text(json.dumps(data), encoding="utf-8")

        # Should use environment variables (highest priority)
        provider = CredentialProvider(credentials_file=cred_file, master_password=master_password)
        username, password = provider.get_credential(credential_ref)

        assert username == env_username
        assert password == env_password

        # Remove env vars, should use file
        monkeypatch.delenv(f"SHADOWS_CRED_{credential_ref.upper()}_USER")
        monkeypatch.delenv(f"SHADOWS_CRED_{credential_ref.upper()}_PASS")

        username, password = provider.get_credential(credential_ref)
        assert username == file_username
        assert password == file_password

        # Remove file, should use prompt
        cred_file.unlink()

        with patch("builtins.input", return_value="prompt_user"):
            with patch("getpass.getpass", return_value="prompt_pass"):
                username, password = provider.get_credential(credential_ref)
                assert username == "prompt_user"
                assert password == "prompt_pass"

    def test_store_credential(self, tmp_path):
        """Test storing credentials in encrypted file."""
        credential_ref = "test_cred"
        test_username = "test_user"
        test_password = "test_pass"
        master_password = "master_pass123"

        cred_file = tmp_path / "credentials.enc"
        salt_file = tmp_path / "salt.bin"

        # Generate salt
        from shadows_mail_tools.crypto_utils import generate_salt

        salt = generate_salt()
        salt_file.write_bytes(salt)

        provider = CredentialProvider(
            credentials_file=cred_file, master_password=master_password
        )
        provider.store_credential(credential_ref, test_username, test_password)

        # Verify file was created
        assert cred_file.exists()

        # Verify credentials can be loaded
        username, password = provider.get_credential(credential_ref)
        assert username == test_username
        assert password == test_password

    def test_store_credential_overwrite(self, tmp_path):
        """Test overwriting existing credentials."""
        credential_ref = "test_cred"
        master_password = "master_pass123"

        cred_file = tmp_path / "credentials.enc"
        salt_file = tmp_path / "salt.bin"

        from shadows_mail_tools.crypto_utils import generate_salt

        salt = generate_salt()
        salt_file.write_bytes(salt)

        provider = CredentialProvider(
            credentials_file=cred_file, master_password=master_password
        )

        # Store initial credentials
        provider.store_credential(credential_ref, "old_user", "old_pass")

        # Try to store again without overwrite (should fail)
        with pytest.raises(ValueError, match="already exists"):
            provider.store_credential(credential_ref, "new_user", "new_pass", overwrite=False)

        # Store with overwrite=True (should succeed)
        provider.store_credential(credential_ref, "new_user", "new_pass", overwrite=True)

        # Verify new credentials
        username, password = provider.get_credential(credential_ref)
        assert username == "new_user"
        assert password == "new_pass"

    def test_store_credential_multiple(self, tmp_path):
        """Test storing multiple credentials."""
        master_password = "master_pass123"

        cred_file = tmp_path / "credentials.enc"
        salt_file = tmp_path / "salt.bin"

        from shadows_mail_tools.crypto_utils import generate_salt

        salt = generate_salt()
        salt_file.write_bytes(salt)

        provider = CredentialProvider(
            credentials_file=cred_file, master_password=master_password
        )

        # Store multiple credentials
        provider.store_credential("cred1", "user1", "pass1")
        provider.store_credential("cred2", "user2", "pass2")
        provider.store_credential("cred3", "user3", "pass3")

        # Verify all can be loaded
        user1, pass1 = provider.get_credential("cred1")
        user2, pass2 = provider.get_credential("cred2")
        user3, pass3 = provider.get_credential("cred3")

        assert user1 == "user1"
        assert pass1 == "pass1"
        assert user2 == "user2"
        assert pass2 == "pass2"
        assert user3 == "user3"
        assert pass3 == "pass3"

    def test_get_credential_file_not_found(self):
        """Test behavior when encrypted file doesn't exist."""
        credential_ref = "test_cred"

        # Use non-existent file
        provider = CredentialProvider(credentials_file=Path("/nonexistent/creds.enc"))

        # Should fall back to prompt
        with patch("builtins.input", return_value="prompt_user"):
            with patch("getpass.getpass", return_value="prompt_pass"):
                username, password = provider.get_credential(credential_ref)
                assert username == "prompt_user"
                assert password == "prompt_pass"

    def test_get_credential_invalid_file_format(self, tmp_path):
        """Test behavior with invalid encrypted file format."""
        credential_ref = "test_cred"
        master_password = "master_pass123"

        cred_file = tmp_path / "credentials.enc"
        salt_file = tmp_path / "salt.bin"

        from shadows_mail_tools.crypto_utils import generate_salt

        salt = generate_salt()
        salt_file.write_bytes(salt)

        # Write invalid JSON
        cred_file.write_text("invalid json content", encoding="utf-8")

        provider = CredentialProvider(
            credentials_file=cred_file, master_password=master_password
        )

        # Should fall back to prompt
        with patch("builtins.input", return_value="prompt_user"):
            with patch("getpass.getpass", return_value="prompt_pass"):
                username, password = provider.get_credential(credential_ref)
                assert username == "prompt_user"
                assert password == "prompt_pass"

    def test_get_credential_wrong_master_password(self, tmp_path):
        """Test behavior with wrong master password."""
        credential_ref = "test_cred"
        test_username = "test_user"
        test_password = "test_pass"
        correct_password = "correct_pass123"
        wrong_password = "wrong_pass123"

        cred_file = tmp_path / "credentials.enc"
        salt_file = tmp_path / "salt.bin"

        from shadows_mail_tools.crypto_utils import generate_salt, encrypt_credential

        salt = generate_salt()
        salt_file.write_bytes(salt)
        key = derive_key_from_password(correct_password, salt)

        encrypted_username = encrypt_credential(test_username, key)
        encrypted_password = encrypt_credential(test_password, key)

        data = {
            credential_ref: {
                "username": base64.b64encode(encrypted_username).decode("utf-8"),
                "password": base64.b64encode(encrypted_password).decode("utf-8"),
            }
        }
        cred_file.write_text(json.dumps(data), encoding="utf-8")

        # Try with wrong password
        provider = CredentialProvider(
            credentials_file=cred_file, master_password=wrong_password
        )

        # Should raise ValueError when trying to decrypt
        with pytest.raises(ValueError, match="Failed to decrypt"):
            provider.get_credential(credential_ref)

    def test_clear_master_password(self, tmp_path):
        """Test clearing master password from memory."""
        master_password = "master_pass123"

        cred_file = tmp_path / "credentials.enc"
        salt_file = tmp_path / "salt.bin"

        from shadows_mail_tools.crypto_utils import generate_salt

        salt = generate_salt()
        salt_file.write_bytes(salt)

        provider = CredentialProvider(
            credentials_file=cred_file, master_password=master_password
        )

        # Use provider to trigger key derivation
        provider._get_encryption_key()

        # Clear master password
        provider.clear_master_password()

        # Verify it's cleared
        assert provider._master_password is None
        assert provider._encryption_key is None

    def test_credential_ref_case_insensitive_env(self, monkeypatch):
        """Test that environment variable lookup is case-insensitive for credential_ref."""
        credential_ref = "TestCred"
        test_username = "test_user"
        test_password = "test_pass"

        # Environment variables are uppercase
        monkeypatch.setenv(f"SHADOWS_CRED_{credential_ref.upper()}_USER", test_username)
        monkeypatch.setenv(f"SHADOWS_CRED_{credential_ref.upper()}_PASS", test_password)

        provider = CredentialProvider()
        username, password = provider.get_credential(credential_ref)

        assert username == test_username
        assert password == test_password

    def test_store_and_load_unicode_credentials(self, tmp_path):
        """Test storing and loading credentials with unicode characters."""
        credential_ref = "test_cred"
        test_username = "user_测试"
        test_password = "pass_пароль"
        master_password = "master_pass123"

        cred_file = tmp_path / "credentials.enc"
        salt_file = tmp_path / "salt.bin"

        from shadows_mail_tools.crypto_utils import generate_salt

        salt = generate_salt()
        salt_file.write_bytes(salt)

        provider = CredentialProvider(
            credentials_file=cred_file, master_password=master_password
        )
        provider.store_credential(credential_ref, test_username, test_password)

        # Verify unicode credentials can be loaded
        username, password = provider.get_credential(credential_ref)
        assert username == test_username
        assert password == test_password

    def test_encrypted_file_directory_creation(self, tmp_path):
        """Test that encrypted file directory is created if it doesn't exist."""
        credential_ref = "test_cred"
        test_username = "test_user"
        test_password = "test_pass"
        master_password = "master_pass123"

        # Use nested directory that doesn't exist
        nested_dir = tmp_path / "nested" / "deep" / "path"
        cred_file = nested_dir / "credentials.enc"
        salt_file = nested_dir / "salt.bin"

        from shadows_mail_tools.crypto_utils import generate_salt

        salt = generate_salt()
        salt_file.write_bytes(salt)

        provider = CredentialProvider(
            credentials_file=cred_file, master_password=master_password
        )

        # Directory should be created when storing
        assert not nested_dir.exists()
        provider.store_credential(credential_ref, test_username, test_password)
        assert nested_dir.exists()
        assert cred_file.exists()

    def test_get_credential_missing_in_file(self, tmp_path):
        """Test behavior when credential_ref doesn't exist in file."""
        credential_ref = "missing_cred"
        master_password = "master_pass123"

        cred_file = tmp_path / "credentials.enc"
        salt_file = tmp_path / "salt.bin"

        from shadows_mail_tools.crypto_utils import generate_salt, encrypt_credential

        salt = generate_salt()
        salt_file.write_bytes(salt)
        key = derive_key_from_password(master_password, salt)

        # Store a different credential
        encrypted_username = encrypt_credential("other_user", key)
        encrypted_password = encrypt_credential("other_pass", key)

        data = {
            "other_cred": {
                "username": base64.b64encode(encrypted_username).decode("utf-8"),
                "password": base64.b64encode(encrypted_password).decode("utf-8"),
            }
        }
        cred_file.write_text(json.dumps(data), encoding="utf-8")

        provider = CredentialProvider(
            credentials_file=cred_file, master_password=master_password
        )

        # Should fall back to prompt
        with patch("builtins.input", return_value="prompt_user"):
            with patch("getpass.getpass", return_value="prompt_pass"):
                username, password = provider.get_credential(credential_ref)
                assert username == "prompt_user"
                assert password == "prompt_pass"
