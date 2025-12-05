"""OAuth2 authentication handler for email providers."""
import base64
import json
import logging
import secrets
import time
import urllib.parse
import webbrowser
from typing import Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import requests

from shadows_mail_tools.credential_provider import CredentialProvider

logger = logging.getLogger(__name__)


class OAuth2Provider:
    """OAuth2 provider configuration."""

    def __init__(
        self,
        name: str,
        auth_url: str,
        token_url: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        scope: str,
    ):
        """
        Initialize OAuth2 provider.

        Args:
            name: Provider name (gmail, outlook, yahoo)
            auth_url: Authorization URL
            token_url: Token exchange URL
            client_id: OAuth2 client ID
            client_secret: OAuth2 client secret
            redirect_uri: Redirect URI (must match OAuth2 app configuration)
            scope: OAuth2 scope string
        """
        self.name = name
        self.auth_url = auth_url
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.scope = scope


class OAuth2Handler:
    """Handles OAuth2 authentication for email providers."""

    # Provider configurations
    PROVIDERS = {
        "gmail": {
            "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
            "token_url": "https://oauth2.googleapis.com/token",
            "scope": "https://mail.google.com/",
        },
        "outlook": {
            "auth_url": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
            "token_url": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
            "scope": "https://outlook.office.com/IMAP.AccessAsUser.All offline_access",
        },
        "yahoo": {
            "auth_url": "https://api.login.yahoo.com/oauth2/request_auth",
            "token_url": "https://api.login.yahoo.com/oauth2/get_token",
            "scope": "mail-r",
        },
    }

    def __init__(
        self,
        provider: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str = "http://localhost:8080/callback",
        credential_provider: Optional[CredentialProvider] = None,
    ):
        """
        Initialize OAuth2 handler.

        Args:
            provider: Provider name (gmail, outlook, yahoo)
            client_id: OAuth2 client ID
            client_secret: OAuth2 client secret
            redirect_uri: Redirect URI (default: http://localhost:8080/callback)
            credential_provider: Optional credential provider for storing refresh tokens
        """
        if provider.lower() not in self.PROVIDERS:
            raise ValueError(f"Unsupported provider: {provider}. Supported: {list(self.PROVIDERS.keys())}")

        self.provider_name = provider.lower()
        self.provider_config = self.PROVIDERS[self.provider_name]
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.credential_provider = credential_provider

    def get_authorization_url(self, state: Optional[str] = None) -> str:
        """
        Generate authorization URL for user consent.

        Args:
            state: Optional state parameter for CSRF protection

        Returns:
            Authorization URL
        """
        if state is None:
            state = secrets.token_urlsafe(32)

        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": self.provider_config["scope"],
            "state": state,
            "access_type": "offline",  # Request refresh token
        }

        # Provider-specific parameters
        if self.provider_name == "outlook":
            params["response_mode"] = "query"

        auth_url = f"{self.provider_config['auth_url']}?{urllib.parse.urlencode(params)}"
        return auth_url

    def exchange_authorization_code(self, authorization_code: str) -> Dict[str, str]:
        """
        Exchange authorization code for access token and refresh token.

        Args:
            authorization_code: Authorization code from callback

        Returns:
            Dictionary with access_token, refresh_token, expires_in, etc.

        Raises:
            ValueError: If token exchange fails
        """
        token_data = {
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "code": authorization_code,
            "redirect_uri": self.redirect_uri,
            "grant_type": "authorization_code",
        }

        try:
            response = requests.post(
                self.provider_config["token_url"],
                data=token_data,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=10,
            )

            if response.status_code != 200:
                error_msg = f"Token exchange failed: {response.status_code} - {response.text}"
                logger.error(error_msg)
                raise ValueError(error_msg)

            token_response = response.json()

            if "error" in token_response:
                raise ValueError(f"OAuth2 error: {token_response.get('error_description', token_response['error'])}")

            return token_response

        except requests.exceptions.RequestException as e:
            raise ValueError(f"Failed to exchange authorization code: {e}") from e

    def refresh_access_token(self, refresh_token: str) -> Dict[str, str]:
        """
        Refresh access token using refresh token.

        Args:
            refresh_token: Refresh token

        Returns:
            Dictionary with new access_token, expires_in, etc.

        Raises:
            ValueError: If token refresh fails
        """
        token_data = {
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }

        try:
            response = requests.post(
                self.provider_config["token_url"],
                data=token_data,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=10,
            )

            if response.status_code != 200:
                error_msg = f"Token refresh failed: {response.status_code} - {response.text}"
                logger.error(error_msg)
                raise ValueError(error_msg)

            token_response = response.json()

            if "error" in token_response:
                raise ValueError(f"OAuth2 error: {token_response.get('error_description', token_response['error'])}")

            # Include refresh_token in response if provided (some providers return it)
            if "refresh_token" not in token_response:
                token_response["refresh_token"] = refresh_token

            return token_response

        except requests.exceptions.RequestException as e:
            raise ValueError(f"Failed to refresh access token: {e}") from e

    def get_access_token(
        self, username: str, refresh_token: Optional[str] = None
    ) -> Tuple[str, Optional[str]]:
        """
        Get access token, refreshing if necessary.

        Args:
            username: Email username
            refresh_token: Optional refresh token (loaded from credential provider if not provided)

        Returns:
            Tuple of (access_token, refresh_token)

        Raises:
            ValueError: If token acquisition fails
        """
        # Try to load refresh token from credential provider
        if refresh_token is None and self.credential_provider:
            try:
                _, refresh_token = self.credential_provider.get_credential(f"{username}_oauth2_refresh")
            except Exception:
                pass  # No refresh token stored

        if refresh_token:
            try:
                # Try to refresh access token
                token_response = self.refresh_access_token(refresh_token)
                access_token = token_response["access_token"]
                new_refresh_token = token_response.get("refresh_token", refresh_token)

                # Store new refresh token if different
                if new_refresh_token != refresh_token and self.credential_provider:
                    try:
                        self.credential_provider.store_credential(
                            f"{username}_oauth2_refresh",
                            username,
                            new_refresh_token,
                            overwrite=True,
                        )
                    except Exception as e:
                        logger.warning(f"Failed to store refresh token: {e}")

                return (access_token, new_refresh_token)

            except ValueError as e:
                logger.warning(f"Token refresh failed, need new authorization: {e}")
                # Fall through to authorization flow

        # Need new authorization
        raise ValueError("No valid refresh token. Authorization required.")

    def store_refresh_token(self, username: str, refresh_token: str) -> None:
        """
        Store refresh token securely.

        Args:
            username: Email username
            refresh_token: Refresh token to store
        """
        if self.credential_provider:
            try:
                self.credential_provider.store_credential(
                    f"{username}_oauth2_refresh", username, refresh_token, overwrite=True
                )
                logger.debug(f"Stored refresh token for {username}")
            except Exception as e:
                logger.error(f"Failed to store refresh token: {e}")
        else:
            logger.warning("No credential provider configured, refresh token not stored")

    def authorize_interactive(self, username: str) -> Tuple[str, str]:
        """
        Perform interactive OAuth2 authorization flow.

        Args:
            username: Email username

        Returns:
            Tuple of (access_token, refresh_token)

        Raises:
            ValueError: If authorization fails
        """
        # Generate authorization URL with state
        state = secrets.token_urlsafe(32)
        auth_url = self.get_authorization_url(state)

        print(f"\nPlease authorize access to your {self.provider_name} account.")
        print(f"Opening browser to: {auth_url}")
        print("\nAfter authorization, you will be redirected to a callback URL.")
        print("Please copy the full callback URL and paste it here.")

        # Open browser
        try:
            webbrowser.open(auth_url)
        except Exception as e:
            logger.warning(f"Failed to open browser: {e}")
            print(f"\nPlease open this URL in your browser:\n{auth_url}\n")

        # Get authorization code from user
        callback_url = input("\nPaste the callback URL here: ").strip()

        # Extract authorization code from callback URL
        try:
            parsed = urlparse(callback_url)
            query_params = parse_qs(parsed.query)

            # Check state
            callback_state = query_params.get("state", [None])[0]
            if callback_state != state:
                raise ValueError("State mismatch - possible CSRF attack")

            # Get authorization code
            auth_code = query_params.get("code", [None])[0]
            if not auth_code:
                # Check for error
                error = query_params.get("error", [None])[0]
                if error:
                    error_desc = query_params.get("error_description", ["Unknown error"])[0]
                    raise ValueError(f"Authorization failed: {error} - {error_desc}")
                raise ValueError("No authorization code in callback URL")

        except Exception as e:
            raise ValueError(f"Failed to parse callback URL: {e}") from e

        # Exchange authorization code for tokens
        token_response = self.exchange_authorization_code(auth_code)

        access_token = token_response["access_token"]
        refresh_token = token_response.get("refresh_token")

        if refresh_token:
            self.store_refresh_token(username, refresh_token)

        return (access_token, refresh_token or "")


def generate_xoauth2_string(username: str, access_token: str) -> str:
    """
    Generate XOAUTH2 authentication string for IMAP.

    Args:
        username: Email username
        access_token: OAuth2 access token

    Returns:
        Base64-encoded XOAUTH2 string
    """
    auth_string = f"user={username}\x01auth=Bearer {access_token}\x01\x01"
    return base64.b64encode(auth_string.encode("utf-8")).decode("utf-8")
