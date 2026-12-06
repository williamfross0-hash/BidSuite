"""10.2 prompt assets: the three source prompts (Appendix C1-C3) shipped as versioned
files and split into task-scoped system prompts, plus the shared rules every task prompt
ends with (10.2 and the 4D.7 missing-inputs footer). Block B28a.

A task names its system prompt as "<asset>@<version>:<section>,<section>", for example
"estimating@10.1:§3,§4" (Estimating §3 and §4). The gateway records that ID on every call
(ai_call_log.prompt_version), so every result carries the asset version (10.2).

TODO(design): 10.2 "versioned prompt assets" gives no version numbering: the version is
the design revision the text was copied from (10.1), and the file's SHA-256 is kept with it.
"""

import hashlib
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

ASSET_DIR = Path(__file__).resolve().parent / "prompt_assets"

# 10.2: "use only supplied documents; return Unknown or Not verified rather than guessing;
# cite document ID and page for every value; never output approvals, signatures or
# statuses", then the 4D.7 1 footer, quoted as written.
SHARED_RULES: tuple[str, ...] = (
    "Use only the supplied documents.",
    "Return Unknown or Not verified rather than guessing.",
    "Cite the document ID and page for every value.",
    "Never output approvals, signatures or statuses.",
    "If a value you need is not in the supplied documents or the supplied inputs, return it "
    "in missing_inputs with the reason. Do not assume, estimate or use a typical value. "
    "Return Unknown for missing information and Not verified for an unconfirmed claim, and "
    "name the section to check.",
)


class PromptAssetError(Exception):
    """An unknown asset, version or section in a system prompt ID."""


@dataclass(frozen=True)
class PromptAsset:
    asset_id: str  # "estimating", "takeoff", "purchasing"
    title: str  # the heading word: "Estimating §3. ..."
    appendix: str  # design Appendix C section the text was copied from
    version: str
    filename: str

    @property
    def text(self) -> str:
        return (ASSET_DIR / self.filename).read_text(encoding="utf-8")

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


ASSETS: dict[str, PromptAsset] = {
    a.asset_id: a
    for a in (
        PromptAsset("estimating", "Estimating", "C1", "10.1", "estimating.md"),
        PromptAsset("takeoff", "Takeoff", "C2", "10.1", "takeoff.md"),
        PromptAsset("purchasing", "Purchasing", "C3", "10.1", "purchasing.md"),
    )
}

PREAMBLE = "preamble"  # the text before the first section heading
_HEADING = re.compile(r"^#### (?P<title>.+)$", re.MULTILINE)


@cache
def sections(asset_id: str) -> dict[str, str]:
    """Section key → text (heading included). "#### Estimating §3. Build ..." has key "§3";
    a heading without § ("#### Purchasing: Role and deliverable") is keyed by its words
    ("Role and deliverable"); the text before the first heading is PREAMBLE."""
    asset = _asset(asset_id)
    text = asset.text
    found = list(_HEADING.finditer(text))
    out = {PREAMBLE: text[: found[0].start()].strip()} if found else {PREAMBLE: text.strip()}
    for i, m in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else len(text)
        title = m.group("title").removeprefix(asset.title).lstrip(": ")
        key = title.split(".", 1)[0] if title.startswith("§") else title
        out[key] = text[m.start() : end].strip()
    return out


def parse_id(system_prompt_id: str) -> tuple[PromptAsset, tuple[str, ...]]:
    """ "estimating@10.1:§3,§4" → (asset, ("§3", "§4")); refuses a wrong version."""
    head, _, keys = system_prompt_id.partition(":")
    asset_id, _, version = head.partition("@")
    asset = _asset(asset_id)
    if version != asset.version:
        raise PromptAssetError(f"{asset_id} is at version {asset.version}, not {version!r}")
    chosen = tuple(k.strip() for k in keys.split(",") if k.strip())
    if not chosen:
        raise PromptAssetError(f"{system_prompt_id!r} names no section")
    return asset, chosen


def asset_text(system_prompt_id: str) -> str:
    """The task-scoped system prompt: the named sections, in the order named."""
    asset, keys = parse_id(system_prompt_id)
    parts = sections(asset.asset_id)
    unknown = [k for k in keys if k not in parts]
    if unknown:
        raise PromptAssetError(f"{asset.asset_id} has no section {', '.join(unknown)}")
    return "\n\n".join(parts[k] for k in keys)


def _asset(asset_id: str) -> PromptAsset:
    try:
        return ASSETS[asset_id]
    except KeyError:
        raise PromptAssetError(f"no prompt asset {asset_id!r}") from None
