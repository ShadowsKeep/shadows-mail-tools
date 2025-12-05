"""Tests for cryptographic utilities."""
import pytest

from shadows_mail_tools.crypto_utils import (
    decrypt_credential,
    derive_key_from_password,
    encrypt_credential,
    generate_salt,
)


class TestCryptoUtils:
    """Test cases for cryptographic utilities."""

    def test_encrypt_decrypt_credential(self):
        """Test encrypting and decrypting a credential."""
        credential = "test_password_123"
        salt = generate_salt()
        master_password = "master_pass123"

        key = derive_key_from_password(master_password, salt)
        encrypted = encrypt_credential(credential, key)
        decrypted = decrypt_credential(encrypted, key)

        assert decrypted == credential
        assert encrypted != credential.encode("utf-8")  # Should be different

    def test_encrypt_decrypt_unicode(self):
        """Test encrypting and decrypting unicode credentials."""
        credential = "пароль_测试_🔐"
        salt = generate_salt()
        master_password = "master_pass123"

        key = derive_key_from_password(master_password, salt)
        encrypted = encrypt_credential(credential, key)
        decrypted = decrypt_credential(encrypted, key)

        assert decrypted == credential

    def test_encrypt_empty_credential(self):
        """Test that encrypting empty credential raises error."""
        salt = generate_salt()
        master_password = "master_pass123"
        key = derive_key_from_password(master_password, salt)

        with pytest.raises(ValueError, match="cannot be empty"):
            encrypt_credential("", key)

    def test_decrypt_wrong_key(self):
        """Test that decrypting with wrong key raises error."""
        credential = "test_password"
        salt1 = generate_salt()
        salt2 = generate_salt()
        master_password = "master_pass123"

        key1 = derive_key_from_password(master_password, salt1)
        key2 = derive_key_from_password(master_password, salt2)

        encrypted = encrypt_credential(credential, key1)

        # Try to decrypt with different key
        with pytest.raises(ValueError, match="Failed to decrypt"):
            decrypt_credential(encrypted, key2)

    def test_derive_key_deterministic(self):
        """Test that key derivation is deterministic for same password and salt."""
        salt = generate_salt()
        master_password = "master_pass123"

        key1 = derive_key_from_password(master_password, salt)
        key2 = derive_key_from_password(master_password, salt)

        assert key1 == key2

    def test_derive_key_different_salt(self):
        """Test that different salts produce different keys."""
        salt1 = generate_salt()
        salt2 = generate_salt()
        master_password = "master_pass123"

        key1 = derive_key_from_password(master_password, salt1)
        key2 = derive_key_from_password(master_password, salt2)

        assert key1 != key2

    def test_derive_key_different_password(self):
        """Test that different passwords produce different keys."""
        salt = generate_salt()
        password1 = "password1"
        password2 = "password2"

        key1 = derive_key_from_password(password1, salt)
        key2 = derive_key_from_password(password2, salt)

        assert key1 != key2

    def test_generate_salt_random(self):
        """Test that generated salts are random."""
        salt1 = generate_salt()
        salt2 = generate_salt()

        # Very unlikely to be the same (but not impossible)
        assert salt1 != salt2

    def test_generate_salt_length(self):
        """Test that generated salt has correct length."""
        salt = generate_salt()
        assert len(salt) == 16

    def test_encrypt_decrypt_long_credential(self):
        """Test encrypting and decrypting a very long credential."""
        credential = "a" * 10000  # Very long credential
        salt = generate_salt()
        master_password = "master_pass123"

        key = derive_key_from_password(master_password, salt)
        encrypted = encrypt_credential(credential, key)
        decrypted = decrypt_credential(encrypted, key)

        assert decrypted == credential

    def test_encrypt_decrypt_special_characters(self):
        """Test encrypting and decrypting credentials with special characters."""
        credential = "!@#$%^&*()_+-=[]{}|;':\",./<>?"
        salt = generate_salt()
        master_password = "master_pass123"

        key = derive_key_from_password(master_password, salt)
        encrypted = encrypt_credential(credential, key)
        decrypted = decrypt_credential(encrypted, key)

        assert decrypted == credential

    def test_encrypt_decrypt_multiple_credentials(self):
        """Test encrypting and decrypting multiple credentials with same key."""
        credentials = ["cred1", "cred2", "cred3", "cred4"]
        salt = generate_salt()
        master_password = "master_pass123"
        key = derive_key_from_password(master_password, salt)

        encrypted_creds = []
        for cred in credentials:
            encrypted = encrypt_credential(cred, key)
            encrypted_creds.append(encrypted)

        # Verify all can be decrypted
        for i, cred in enumerate(credentials):
            decrypted = decrypt_credential(encrypted_creds[i], key)
            assert decrypted == cred

        # Verify encrypted values are different
        assert encrypted_creds[0] != encrypted_creds[1]
        assert encrypted_creds[1] != encrypted_creds[2]
