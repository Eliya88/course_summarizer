"""The Anthropic API key: ANTHROPIC_API_KEY (from the shell or .env) if set,
else the one saved in the app, kept in Windows Credential Manager or the
macOS Keychain (via keyring), never in a file."""
from __future__ import annotations

import os
import sys

SERVICE, USERNAME = "Course Summarizer", "ANTHROPIC_API_KEY"
# Where keyring keeps it, as the user knows it.
STORE_NAME = "the macOS Keychain" if sys.platform == "darwin" else "Windows Credential Manager"


# On a Mac the key goes into the login Keychain through /usr/bin/security, and is read back through it
# too. The Keychain trusts the program that saved an item; with keyring that would be the app, and every
# rebuild of the app looks like a new program to it: a password prompt each time. /usr/bin/security never
# changes, so there's no prompt, and other apps still have to ask before they can read the key.
MAC = sys.platform == "darwin"
SECURITY = "/usr/bin/security"


def _security(*args: str, stdin: str | None = None):
    import subprocess
    return subprocess.run([SECURITY, *args], input=stdin, capture_output=True, text=True, timeout=30)


def _keyring():
    try:
        import keyring
        return keyring
    except Exception:  # noqa: BLE001 - no keyring: only the environment variable works
        return None


def stored() -> str:
    """The key saved in the app, or ""."""
    if MAC:
        try:
            proc = _security("find-generic-password", "-s", SERVICE, "-a", USERNAME, "-w")
        except Exception:  # noqa: BLE001 - no security tool, a locked keychain
            return ""
        return proc.stdout.strip() if proc.returncode == 0 else ""
    kr = _keyring()
    try:
        return (kr.get_password(SERVICE, USERNAME) or "").strip() if kr else ""
    except Exception:  # noqa: BLE001 - a locked or missing credential store
        return ""


def get() -> str:
    return os.environ.get("ANTHROPIC_API_KEY", "").strip() or stored()


def save(key: str) -> None:
    if MAC:
        key = key.strip()
        if not key.replace("-", "").replace("_", "").isalnum():
            raise RuntimeError("That doesn't look like an Anthropic API key.")
        delete()
        # `security -i` reads the command from stdin, so the key never shows in the process list.
        proc = _security("-i", stdin=f'add-generic-password -U -s "{SERVICE}" -a "{USERNAME}" -w "{key}"\n')
        if proc.returncode or stored() != key:
            raise RuntimeError(f"Couldn't save the key in the Keychain: {(proc.stderr or proc.stdout).strip()}")
        return
    kr = _keyring()
    if kr is None:
        raise RuntimeError("Can't save the key: the keyring package is missing.")
    kr.set_password(SERVICE, USERNAME, key.strip())


def delete() -> None:
    if MAC:
        try:
            _security("delete-generic-password", "-s", SERVICE, "-a", USERNAME)
        except Exception:  # noqa: BLE001 - nothing saved
            pass
        return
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
