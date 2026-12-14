"""Gmail API sending with OAuth2 (installed-app flow).

Uses google-auth + google-auth-oauthlib and talks to the Gmail REST API
directly, so no extra API client package is required.
"""

from __future__ import annotations

import base64
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Optional

SCOPES = ["https://www.googleapis.com/auth/gmail.send"]
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
TIMEOUT = 30


from src.errors import AppError


class GmailAPIError(AppError):
    """Actionable Gmail API error."""

    category = "auth"


def load_credentials(token_path: str | Path, scopes: list[str] | None = None):
    """Load and refresh saved OAuth credentials, or return None."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    path = Path(token_path)
    if not path.exists():
        return None
    try:
        credentials = Credentials.from_authorized_user_file(str(path), scopes or SCOPES)
    except Exception:
        return None
    if credentials.expired and credentials.refresh_token:
        try:
            credentials.refresh(Request())
        except Exception as exc:  # noqa: BLE001
            raise GmailAPIError(
                "Could not refresh the Gmail token. Reconnect Gmail in Settings. "
                f"({exc})"
            ) from exc
        save_credentials(credentials, path)
    return credentials if credentials.valid else None


def save_credentials(credentials: Any, token_path: str | Path) -> None:
    """Persist OAuth credentials to disk (owner read/write where supported)."""
    path = Path(token_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(credentials.to_json(), encoding="utf-8")
    from src.fsutil import restrict_permissions

    restrict_permissions(path)


def connect(
    client_secret_file: str | Path,
    token_path: str | Path,
    scopes: list[str] | None = None,
    port: int = 0,
    timeout_seconds: int | None = None,
) -> str:
    """Run the browser consent flow and return the connected Gmail address."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    secret = Path(client_secret_file)
    if not secret.exists():
        raise FileNotFoundError(f"OAuth client secret file not found: {secret}")
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), scopes or SCOPES)
    credentials = flow.run_local_server(
        port=port, open_browser=True, timeout_seconds=timeout_seconds
    )
    save_credentials(credentials, token_path)
    try:
        return get_account_email(credentials)
    except GmailAPIError:
        # gmail.send alone cannot read the profile; the token is still usable.
        return ""


def disconnect(token_path: str | Path) -> None:
    """Delete the saved OAuth token."""
    Path(token_path).unlink(missing_ok=True)


def _authorized_session(credentials: Any):
    from google.auth.transport.requests import AuthorizedSession

    return AuthorizedSession(credentials)


def _response_error(response: Any) -> str:
    try:
        payload = response.json()
        error = payload.get("error", {})
        return f"{error.get('code', response.status_code)} {error.get('message', '')}".strip()
    except Exception:
        return f"{getattr(response, 'status_code', '?')} {getattr(response, 'reason', '')}".strip()


def get_account_email(credentials: Any, session: Any = None) -> str:
    """Return the Gmail address the credentials belong to."""
    session = session or _authorized_session(credentials)
    response = session.get(PROFILE_URL, timeout=TIMEOUT)
    if not response.ok:
        raise GmailAPIError(f"Could not read the Gmail profile: {_response_error(response)}")
    return str(response.json().get("emailAddress", ""))


def send_message(credentials: Any, message: EmailMessage, session: Any = None) -> str:
    """Send a prebuilt message through the Gmail API and return its id."""
    session = session or _authorized_session(credentials)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    response = session.post(SEND_URL, json={"raw": raw}, timeout=TIMEOUT)
    if not response.ok:
        raise GmailAPIError(f"Gmail API rejected the message: {_response_error(response)}")
    return str(response.json().get("id", ""))


def send_application(
    credentials: Any,
    *,
    sender_email: str,
    applicant_name: str,
    recipient_email: str,
    subject: str,
    body: str,
    resume_path: str,
    session: Any = None,
) -> str:
    """Build and send an application email (with resume) via the Gmail API."""
    from src.mailer import build_message

    message = build_message(
        sender_email=sender_email,
        applicant_name=applicant_name,
        recipient_email=recipient_email,
        subject=subject,
        body=body,
        resume_path=resume_path,
    )
    return send_message(credentials, message, session=session)
