"""AI connector key storage (design 10.1 "Key storage", 11.1).

Each connector's key is encrypted with a key held in a root-only secret file on the host
and stored on the connector row; it is decrypted only when a call is made, and only the
last four characters are ever shown again. Nothing here logs a key.

TODO(design): 10.1 names no file path: the path comes from the environment variable
BIDSUITE_AI_KEY_FILE (B27 plan Q4); the installer writes /etc/bidsuite/secrets/ai_key
(B87). With no file, keys can be neither stored nor read (fail closed).
B88: with settings.BIDSUITE_AI_IN_WORKER (production) reveal() works only in the worker
process (app.ai.relay.in_worker); the web hands every AI call to the worker.
"""

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.ai.models import AiConnector

KEY_FILE_ENV = "BIDSUITE_AI_KEY_FILE"


class KeyFileMissing(Exception):
    """The host secret file for AI keys is not configured or cannot be read."""


class KeyUnreadable(Exception):
    """A stored key cannot be decrypted with the current host secret."""


def _fernet() -> Fernet:
    path = os.environ.get(KEY_FILE_ENV, "")
    if not path:
        raise KeyFileMissing(f"{KEY_FILE_ENV} is not set")
    try:
        secret = Path(path).read_bytes().strip()
    except OSError as error:
        raise KeyFileMissing(f"cannot read the AI key file ({error.strerror})") from None
    return Fernet(secret)


def store_key(connector: AiConnector, key: str) -> None:
    """Encrypt and save a connector's key. An empty key clears it (10.1: a local server
    that needs no key may have none)."""
    if key:
        connector.key_ciphertext = _fernet().encrypt(key.encode()).decode()
        connector.key_last4 = key[-4:]
    else:
        connector.key_ciphertext = ""
        connector.key_last4 = ""
    connector.save(update_fields=["key_ciphertext", "key_last4"])


def last_four(connector: AiConnector) -> str:
    """What an Administrator sees (10.1); "" when the connector has no key."""
    return connector.key_last4


class DbKeyStore:
    """Satisfies app.ai.contracts.KeyStore."""

    def reveal(self, connector_id: str) -> str | None:
        from app.ai import relay

        if relay.relay_on() and not relay.in_worker():  # B88: decrypted in the worker only
            raise KeyUnreadable("AI keys are read only in the worker")
        token = AiConnector.objects.values_list("key_ciphertext", flat=True).get(pk=connector_id)
        if not token:
            return None
        try:
            return _fernet().decrypt(token.encode()).decode()
        except InvalidToken:
            raise KeyUnreadable(f"the key of connector {connector_id} cannot be read") from None
