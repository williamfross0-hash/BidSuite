"""B162 (BS-089): a failed AI call says why, in plain words, and never shows a secret."""

import pytest

from app.ai.transport import ProviderError, meaning


@pytest.mark.parametrize(
    ("status", "reason", "words"),
    [
        (401, "error", "key was not accepted"),
        (404, "error", "model or the address"),
        (429, "error", "limit or credit"),
        (503, "error", "try again later"),
        (None, "ReadTimeout", "took too long"),
        (None, "ConnectTimeout", "could not be reached"),
        (None, "ConnectionError", "could not be reached"),
    ],
)
def test_b162_each_failure_has_a_plain_meaning(status: int | None, reason: str, words: str) -> None:
    assert words in meaning(status, reason)
    assert words in str(ProviderError("SAMPLE", status, reason))
