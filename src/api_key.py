"""The Anthropic API key: ANTHROPIC_API_KEY (from the shell or .env) if set,
else the one saved in the app, kept in Windows Credential Manager or the
macOS Keychain (via keyring), never in a file."""
from __future__ import annotations

import os
import sys

SERVICE, USERNAME = "Course Summarizer", "ANTHROPIC_API_KEY"
# Where keyring keeps it, as the user knows it.
STORE_NAME = "the macOS Keychain" if sys.platform == "darwin" else "Windows Credential Manager"


def _keyring():
    try:
        import keyring
        return keyring
    except Exception:  # noqa: BLE001 - no keyring: only the environment variable works
        return None


def stored() -> str:
    """The key saved in the app, or ""."""
    kr = _keyring()
    try:
        return (kr.get_password(SERVICE, USERNAME) or "").strip() if kr else ""
    except Exception:  # noqa: BLE001 - a locked or missing credential store
        return ""


def get() -> str:
    return os.environ.get("ANTHROPIC_API_KEY", "").strip() or stored()


def save(key: str) -> None:
    kr = _keyring()
    if kr is None:
        raise RuntimeError("Can't save the key: the keyring package is missing.")
    kr.set_password(SERVICE, USERNAME, key.strip())


def delete() -> None:
    kr = _keyring()
    try:
        if kr:
            kr.delete_password(SERVICE, USERNAME)
    except Exception:  # noqa: BLE001 - nothing saved
        pass


def check(key: str) -> tuple[bool, str]:
    """(ok, message): does Anthropic accept the key? Lists one model, which costs nothing."""
    import anthropic
    try:
        anthropic.Anthropic(api_key=key.strip(), max_retries=1, timeout=20).models.list(limit=1)
    except anthropic.AuthenticationError:
        return False, "Anthropic rejected this key."
    except anthropic.APIConnectionError:
        return False, "Couldn't reach Anthropic. Check the internet connection."
    except anthropic.APIError as e:
        return False, f"Anthropic answered: {e}"
    return True, "The key works."
