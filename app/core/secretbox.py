"""Install secrets kept in the database, encrypted (design 11.1; block B89).

Used for the SMTP password (Administration -> Install settings -> Email). The text is
encrypted with the install's secret key file, the same root-only file the installer writes
for AI connector keys (BIDSUITE_AI_KEY_FILE, /etc/bidsuite/secrets/ai_key, B87). Only the
ciphertext is stored, so the database and its backups never hold the password itself; the
key file is backed up separately by the Administrator. Nothing here logs a secret.

TODO(design): 4B and 7.9c state no SMTP authentication; B89 stores the password this way
because 11.1 keeps secrets out of the database in clear (B89 plan Q1). Unlike AI keys (B88),
the web process may decrypt it, because a supplier message is sent when a person presses
Send on a web page (7.9c).
"""

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

KEY_FILE_ENV = "BIDSUITE_AI_KEY_FILE"
KEY_FILE_HELP = (
    "the install's secret key file is missing: run 'sudo bidsuite update' on the host, which "
    "writes /etc/bidsuite/secrets/ai_key, then try again"
)


class SecretUnavailable(OSError):
    """The key file is missing or unreadable, or a stored secret cannot be decrypted. An
    OSError, so senders that already catch SMTP failures record this one the same way."""


def _fernet() -> Fernet:
    path = os.environ.get(KEY_FILE_ENV, "")
    if not path:
        raise SecretUnavailable(KEY_FILE_HELP)
    try:
        return Fernet(Path(path).read_bytes().strip())
    except OSError, ValueError:
        raise SecretUnavailable(KEY_FILE_HELP) from None


def seal(text: str) -> str:
    """The ciphertext of text; "" stays ""."""
    return _fernet().encrypt(text.encode()).decode() if text else ""


def unseal(token: str) -> str:
    """The text of a sealed value; "" stays ""."""
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise SecretUnavailable(
            "a stored secret cannot be read with this install's key file: enter it again"
        ) from None
