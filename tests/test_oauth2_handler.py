"""Tests for OAuth2 handler."""
import base64
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import parse_qs, urlparse

import pytest
import requests

from shadows_mail_tools.credential_provider import CredentialProvider
from shadows_mail_tools.oauth2_handler import (
    OAuth2Handler,
    generate_xoauth2_string,
)


class TestOAuth2Handler:
    """Test cases for OAuth2Handler."""

    def test_get_authorization_url_gmail(self):
        """Test generating Gmail authorization URL."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        auth_url = handler.get_authorization_url()

        assert "accounts.google.com" in auth_url
        assert "client_id=test_client_id" in auth_url
        assert "response_type=code" in auth_url
        assert "scope=https://mail.google.com/" in auth_url
        assert "access_type=offline" in auth_url

    def test_get_authorization_url_outlook(self):
        """Test generating Outlook authorization URL."""
        handler = OAuth2Handler(
            provider="outlook",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        auth_url = handler.get_authorization_url()

        assert "login.microsoftonline.com" in auth_url
        assert "client_id=test_client_id" in auth_url
        assert "response_mode=query" in auth_url

    def test_get_authorization_url_yahoo(self):
        """Test generating Yahoo authorization URL."""
        handler = OAuth2Handler(
            provider="yahoo",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        auth_url = handler.get_authorization_url()

        assert "api.login.yahoo.com" in auth_url
        assert "client_id=test_client_id" in auth_url
        assert "scope=mail-r" in auth_url

    def test_get_authorization_url_with_state(self):
        """Test authorization URL with custom state."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        custom_state = "custom_state_123"
        auth_url = handler.get_authorization_url(state=custom_state)

        assert f"state={custom_state}" in auth_url

    def test_exchange_authorization_code_success(self, requests_mock):
        """Test exchanging authorization code for tokens."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        token_response = {
            "access_token": "access_token_123",
            "refresh_token": "refresh_token_456",
            "expires_in": 3600,
            "token_type": "Bearer",
        }

        requests_mock.post(
            "https://oauth2.googleapis.com/token",
            json=token_response,
            status_code=200,
        )

        result = handler.exchange_authorization_code("auth_code_123")

        assert result["access_token"] == "access_token_123"
        assert result["refresh_token"] == "refresh_token_456"
        assert result["expires_in"] == 3600

    def test_exchange_authorization_code_failure(self, requests_mock):
        """Test handling of failed token exchange."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        requests_mock.post(
            "https://oauth2.googleapis.com/token",
            json={"error": "invalid_grant"},
            status_code=400,
        )

        with pytest.raises(ValueError, match="Token exchange failed"):
            handler.exchange_authorization_code("invalid_code")

    def test_refresh_access_token_success(self, requests_mock):
        """Test refreshing access token."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        token_response = {
            "access_token": "new_access_token_123",
            "expires_in": 3600,
            "token_type": "Bearer",
        }

        requests_mock.post(
            "https://oauth2.googleapis.com/token",
            json=token_response,
            status_code=200,
        )

        result = handler.refresh_access_token("refresh_token_456")

        assert result["access_token"] == "new_access_token_123"
        assert "refresh_token" in result  # Should include original refresh token

    def test_refresh_access_token_with_new_refresh_token(self, requests_mock):
        """Test refresh that returns new refresh token."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        token_response = {
            "access_token": "new_access_token_123",
            "refresh_token": "new_refresh_token_789",
            "expires_in": 3600,
        }

        requests_mock.post(
            "https://oauth2.googleapis.com/token",
            json=token_response,
            status_code=200,
        )

        result = handler.refresh_access_token("old_refresh_token")

        assert result["access_token"] == "new_access_token_123"
        assert result["refresh_token"] == "new_refresh_token_789"

    def test_refresh_access_token_failure(self, requests_mock):
        """Test handling of failed token refresh."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        requests_mock.post(
            "https://oauth2.googleapis.com/token",
            json={"error": "invalid_grant"},
            status_code=400,
        )

        with pytest.raises(ValueError, match="Token refresh failed"):
            handler.refresh_access_token("invalid_refresh_token")

    def test_get_access_token_with_refresh_token(self, requests_mock):
        """Test getting access token using refresh token."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        token_response = {
            "access_token": "access_token_123",
            "expires_in": 3600,
        }

        requests_mock.post(
            "https://oauth2.googleapis.com/token",
            json=token_response,
            status_code=200,
        )

        access_token, refresh_token = handler.get_access_token("user@example.com", "refresh_token_456")

        assert access_token == "access_token_123"
        assert refresh_token == "refresh_token_456"

    def test_get_access_token_from_credential_provider(self, requests_mock):
        """Test getting access token from credential provider."""
        mock_cred_provider = MagicMock(spec=CredentialProvider)
        mock_cred_provider.get_credential.return_value = ("user@example.com", "stored_refresh_token")

        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
            credential_provider=mock_cred_provider,
        )

        token_response = {
            "access_token": "access_token_123",
            "expires_in": 3600,
        }

        requests_mock.post(
            "https://oauth2.googleapis.com/token",
            json=token_response,
            status_code=200,
        )

        access_token, refresh_token = handler.get_access_token("user@example.com")

        assert access_token == "access_token_123"
        assert mock_cred_provider.get_credential.called

    def test_get_access_token_no_refresh_token(self):
        """Test getting access token when no refresh token available."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        with pytest.raises(ValueError, match="No valid refresh token"):
            handler.get_access_token("user@example.com")

    def test_store_refresh_token(self):
        """Test storing refresh token."""
        mock_cred_provider = MagicMock(spec=CredentialProvider)

        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
            credential_provider=mock_cred_provider,
        )

        handler.store_refresh_token("user@example.com", "refresh_token_123")

        mock_cred_provider.store_credential.assert_called_once_with(
            "user@example.com_oauth2_refresh",
            "user@example.com",
            "refresh_token_123",
            overwrite=True,
        )

    def test_store_refresh_token_no_provider(self):
        """Test storing refresh token without credential provider."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
            credential_provider=None,
        )

        # Should not raise, just log warning
        handler.store_refresh_token("user@example.com", "refresh_token_123")

    def test_unsupported_provider(self):
        """Test that unsupported provider raises error."""
        with pytest.raises(ValueError, match="Unsupported provider"):
            OAuth2Handler(
                provider="unsupported",
                client_id="test_client_id",
                client_secret="test_client_secret",
            )

    def test_authorize_interactive(self, requests_mock, monkeypatch):
        """Test interactive authorization flow."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        # Mock browser opening
        with patch("webbrowser.open") as mock_browser:
            # Generate URL to get the state
            auth_url = handler.get_authorization_url()
            parsed = urlparse(auth_url)
            query_params = parse_qs(parsed.query)
            state = query_params.get("state", [None])[0]

            # Mock user input with correct state
            callback_url = f"http://localhost:8080/callback?code=auth_code_123&state={state}"
            monkeypatch.setattr("builtins.input", lambda _: callback_url)

            token_response = {
                "access_token": "access_token_123",
                "refresh_token": "refresh_token_456",
                "expires_in": 3600,
            }

            requests_mock.post(
                "https://oauth2.googleapis.com/token",
                json=token_response,
                status_code=200,
            )

            # Mock the authorization flow
            access_token, refresh_token = handler.authorize_interactive("user@example.com")

            assert access_token == "access_token_123"
            assert refresh_token == "refresh_token_456"

    def test_authorize_interactive_with_error(self, monkeypatch):
        """Test interactive authorization with error in callback."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        with patch("webbrowser.open"):
            # Mock user input with error
            callback_url = "http://localhost:8080/callback?error=access_denied&error_description=User denied"
            monkeypatch.setattr("builtins.input", lambda _: callback_url)

            with pytest.raises(ValueError, match="Authorization failed"):
                handler.authorize_interactive("user@example.com")

    def test_authorize_interactive_state_mismatch(self, monkeypatch):
        """Test interactive authorization with state mismatch."""
        handler = OAuth2Handler(
            provider="gmail",
            client_id="test_client_id",
            client_secret="test_client_secret",
        )

        with patch("webbrowser.open"):
            # Mock user input with wrong state
            callback_url = "http://localhost:8080/callback?code=auth_code_123&state=wrong_state"
            monkeypatch.setattr("builtins.input", lambda _: callback_url)

            with pytest.raises(ValueError, match="State mismatch"):
                handler.authorize_interactive("user@example.com")


class TestXOAUTH2String:
    """Test cases for XOAUTH2 string generation."""

    def test_generate_xoauth2_string(self):
        """Test generating XOAUTH2 authentication string."""
        username = "user@example.com"
        access_token = "access_token_123"

        xoauth2_string = generate_xoauth2_string(username, access_token)

        # Should be base64 encoded
        decoded = base64.b64decode(xoauth2_string).decode("utf-8")
        assert f"user={username}" in decoded
        assert f"auth=Bearer {access_token}" in decoded

    def test_generate_xoauth2_string_format(self):
        """Test XOAUTH2 string format."""
        username = "test@example.com"
        access_token = "token123"

        xoauth2_string = generate_xoauth2_string(username, access_token)

        # Decode and verify format
        decoded = base64.b64decode(xoauth2_string).decode("utf-8")
        parts = decoded.split("\x01")
        assert len(parts) == 3  # user, auth, empty
        assert parts[0] == f"user={username}"
        assert parts[1] == f"auth=Bearer {access_token}"
        assert parts[2] == ""
