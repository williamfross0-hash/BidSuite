"""Release manifest tooling (design 4.3, 4.5). Standard library only.

Commands:
  build   make the release manifest from deploy/components.json, uv.lock and image digests
  check   refuse a manifest with a component past its supported-until date (AT-I2)
  images  list the third-party images whose digests the release pipeline must resolve

Exit status: 0 on success, 1 when the manifest or its inputs are refused, 2 on usage errors.
The installer and `bidsuite update` run `check` before anything runs (design 4.3 refusal rules).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

SCHEMA = 1
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PLACEHOLDERS = {"", "Not verified", "Unknown"}
KINDS = {"image", "runtime", "package"}
BUILT = "built"
FROM_LOCK = "uv.lock"
FROM_RELEASE = "release"


class Refused(Exception):
    """The manifest or its inputs are refused; the message lists every problem."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


def _today_utc() -> dt.date:
    return dt.datetime.now(dt.UTC).date()


def parse_date(text: object) -> dt.date | None:
    """Return the date for a strict YYYY-MM-DD string, else None."""
    if not isinstance(text, str) or not DATE_RE.match(text):
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def check_manifest(manifest: object, today: dt.date) -> list[str]:
    """Return every problem in the manifest; an empty list means it passes.

    A component is refused when its supported-until date is before `today`
    (the date itself still passes) or when the date is missing or unreadable.
    """
    if not isinstance(manifest, dict):
        return ["manifest: not a JSON object"]
    problems: list[str] = []
    if manifest.get("schema") != SCHEMA:
        problems.append(f"manifest: schema must be {SCHEMA}")
    if not isinstance(manifest.get("release"), str) or manifest["release"] in PLACEHOLDERS:
        problems.append("manifest: release version missing")
    components = manifest.get("components")
    if not isinstance(components, list) or not components:
        return [*problems, "manifest: no components listed"]
    seen: set[str] = set()
    for index, comp in enumerate(components):
        if not isinstance(comp, dict):
            problems.append(f"component #{index + 1}: not a JSON object")
            continue
        name = comp.get("name")
        label = name if isinstance(name, str) and name else f"component #{index + 1}"
        if not isinstance(name, str) or not name:
            problems.append(f"{label}: name missing")
        elif name in seen:
            problems.append(f"{label}: listed twice")
        else:
            seen.add(name)
        version = comp.get("version")
        if not isinstance(version, str) or version in PLACEHOLDERS:
            problems.append(f"{label}: exact version missing")
        digest = comp.get("image_digest")
        if not isinstance(digest, str) or not DIGEST_RE.match(digest):
            problems.append(f"{label}: image digest missing or not sha256:<64 hex>")
        until = parse_date(comp.get("supported_until"))
        if until is None:
            problems.append(f"{label}: supported-until date missing or not YYYY-MM-DD")
        elif until < today:
            problems.append(f"{label}: past its supported-until date {until.isoformat()}")
    return problems


def _lock_versions(lock_path: Path) -> dict[str, str]:
    import tomllib  # only `build` needs it; `check` runs on any Python 3

    data = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    return {
        str(pkg["name"]).lower(): str(pkg["version"])
        for pkg in data.get("package", [])
        if "name" in pkg and "version" in pkg
    }


def build_manifest(
    components_doc: dict[str, Any],
    lock_versions: dict[str, str],
    release: str,
    digests: dict[str, str],
    created: dt.date,
) -> dict[str, Any]:
    """Build the manifest; raise Refused if any input is a placeholder or missing."""
    problems: list[str] = []
    if components_doc.get("schema") != SCHEMA:
        problems.append(f"components file: schema must be {SCHEMA}")
    if release in PLACEHOLDERS:
        problems.append("release version missing")
    out: list[dict[str, Any]] = []
    for comp in components_doc.get("components", []):
        name = str(comp.get("name", ""))
        kind = comp.get("kind")
        if kind not in KINDS:
            problems.append(f"{name}: kind must be one of {sorted(KINDS)}")
            continue
        version = str(comp.get("version", ""))
        if version == FROM_LOCK:
            version = lock_versions.get(name.lower(), "")
            if not version:
                problems.append(f"{name}: not found in uv.lock")
        elif version == FROM_RELEASE:
            version = release
        if version in PLACEHOLDERS:
            problems.append(f"{name}: exact version is Not verified")
        image_name = name if kind == "image" else str(comp.get("in_image", ""))
        digest = digests.get(image_name, "")
        if not DIGEST_RE.match(digest):
            problems.append(f"{name}: no sha256 digest given for image {image_name or '?'}")
        until = str(comp.get("supported_until", ""))
        if parse_date(until) is None:
            problems.append(f"{name}: supported-until date is Not verified or not YYYY-MM-DD")
        source = str(comp.get("supported_until_source", ""))
        if source in PLACEHOLDERS:
            problems.append(f"{name}: source of the supported-until date is Not verified")
        entry: dict[str, Any] = {
            "name": name,
            "kind": kind,
            "version": version,
            "image_digest": digest,
            "supported_until": until,
            "supported_until_source": source,
        }
        if kind == "image":
            entry["image"] = comp.get("image")
        else:
            entry["in_image"] = image_name
        out.append(entry)
    if not out:
        problems.append("components file: no components listed")
    if problems:
        raise Refused(problems)
    return {"schema": SCHEMA, "release": release, "created": created.isoformat(), "components": out}


def third_party_images(components_doc: dict[str, Any]) -> list[tuple[str, str]]:
    """(name, image reference) for every image the pipeline pulls rather than builds."""
    return [
        (str(c["name"]), str(c["image"]))
        for c in components_doc.get("components", [])
        if c.get("kind") == "image" and c.get("image") not in (None, BUILT)
    ]


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="release_manifest", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_check = sub.add_parser("check", help="refuse expired or incomplete manifests")
    p_check.add_argument("manifest", type=Path)
    p_check.add_argument("--today", help="YYYY-MM-DD (default: today's UTC date)")
    p_build = sub.add_parser("build", help="build the release manifest")
    p_build.add_argument("--components", type=Path, required=True)
    p_build.add_argument("--lock", type=Path, required=True)
    p_build.add_argument("--release", required=True)
    p_build.add_argument("--digest", action="append", default=[], metavar="NAME=sha256:HEX")
    p_build.add_argument("--out", type=Path, required=True)
    p_images = sub.add_parser("images", help="list third-party images as NAME REF lines")
    p_images.add_argument("--components", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "images":
        for name, ref in third_party_images(_read_json(args.components)):
            print(f"{name} {ref}")
        return 0

    if args.command == "check":
        today = _today_utc() if args.today is None else parse_date(args.today)
        if today is None:
            parser.error("--today must be YYYY-MM-DD")
        try:
            manifest = _read_json(args.manifest)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"REFUSED: cannot read manifest: {exc}", file=sys.stderr)
            return 1
        problems = check_manifest(manifest, today)
        if problems:
            print("REFUSED: release manifest failed the end-of-life check:", file=sys.stderr)
            for problem in problems:
                print(f"  - {problem}", file=sys.stderr)
            return 1
        print(f"OK: every component is supported on {today.isoformat()}")
        return 0

    digests: dict[str, str] = {}
    for item in args.digest:
        name, sep, value = item.partition("=")
        if not sep:
            parser.error(f"--digest {item!r}: expected NAME=sha256:HEX")
        digests[name] = value
    try:
        manifest = build_manifest(
            _read_json(args.components),
            _lock_versions(args.lock),
            args.release,
            digests,
            _today_utc(),
        )
    except Refused as exc:
        print("REFUSED: cannot build the release manifest:", file=sys.stderr)
        for problem in exc.problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    args.out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
