"""THIRD_PARTY_NOTICES.txt: the outside software in BidSuite, with its licences.

    uv run python deploy/third_party_notices.py          write the file
    uv run python deploy/third_party_notices.py --check  fail when it is out of date

The Python packages, their licences and licence texts are read from the installed packages that
uv.lock names for the web and worker image. The parts that are not Python packages are listed
below; each says where its licence was read, or "Not verified".
"""

import re
import subprocess  # noqa: S404
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "THIRD_PARTY_NOTICES.txt"
LINE = "=" * 78
PDFJS = ROOT / "app/takeoff/static/takeoff/pdfjs/LICENSE"
# name, licence, how it reaches a customer, where the licence was read (2026-12-30)
PARTS: tuple[tuple[str, str, str, str], ...] = (
    ("PDF.js (pdfjs-dist)", "Apache-2.0", "In BidSuite's own files", "its LICENSE file, below"),
    ("Python", "Python Software Foundation License", "In the BidSuite image", "Not verified"),
    ("Debian packages of the image", "Various; each package's file /usr/share/doc/<name>/copyright",
     "In the BidSuite image", "Not verified one by one"),
    ("Tesseract OCR", "Apache-2.0", "In the BidSuite image", "Debian copyright file"),
    ("HarfBuzz", "MIT (Old MIT style)", "In the BidSuite image", "its COPYING file"),
    ("Pango", "LGPL", "In the BidSuite image", "Not verified"),
    ("DejaVu fonts", "Bitstream Vera and Arev font licences", "In the BidSuite image",
     "Not verified"),
    ("Caddy", "Apache-2.0", "Downloaded by the installer", "Debian copyright file"),
    ("PostgreSQL", "PostgreSQL License", "Downloaded by the installer",
     "postgresql.org/about/licence"),
    ("ClamAV", "GPL-2.0; its RAR reader has its own UnRAR licence",
     "Downloaded by the installer", "its README"),
    ("Docker Engine and Compose", "Apache-2.0", "Installed by the installer", "Not verified"),
    ("Sigstore cosign", "Apache-2.0", "Downloaded by the installer", "Not verified"),
)  # fmt: skip


def runtime() -> list[str]:
    """The packages uv.lock gives the image that are installed here, by name."""
    command = ["uv", "export", "--no-dev", "--no-hashes", "--no-emit-project", "--quiet"]
    text = subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True).stdout  # noqa: S603
    out = []
    for name in re.findall(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==", text, re.MULTILINE):
        try:
            metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue  # for another platform only
        out.append(name)
    return sorted(out, key=str.casefold)


def licence_of(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    if meta.get("License-Expression"):
        return str(meta["License-Expression"])
    found = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or []
             if c.startswith("License ::") and c.count("::") > 1]  # fmt: skip
    if found:
        return "; ".join(found)
    text = str(meta.get("License") or "").strip()
    return text if text and len(text) < 80 else "Not stated; see its text below"


def texts_of(dist: metadata.Distribution) -> list[tuple[str, str]]:
    out: dict[str, str] = {}
    for file in dist.files or []:
        name = file.name.casefold()
        folder = any(re.match(r"licen[cs]es?$", p, re.IGNORECASE) for p in file.parts[:-1])
        named = re.match(r"(licen[cs]e|copying|notice|authors)", name)
        if not (folder or named) or name.endswith((".py", ".pyc")):
            continue
        path = Path(str(file.locate()))
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            if text not in out.values():
                out[str(file)] = text
    return sorted(out.items())


def build() -> str:
    dists = [metadata.distribution(n) for n in runtime()]
    out = [
        "BidSuite: third-party software notices", LINE, "",
        "BidSuite includes or uses the software below, which belongs to others. Each part is",
        "covered by its own licence, not by the BidSuite licence. Keep this file with every copy.",
        "", "Parts that are not Python packages", LINE, "",
    ]  # fmt: skip
    for name, licence, how, source in PARTS:
        out += [name, f"  Licence: {licence}", f"  {how}", f"  Licence read from: {source}", ""]
    out += ["Python packages in the BidSuite image", LINE, ""]
    out += [f"{d.name} {d.version}: {licence_of(d)}" for d in dists]
    out += ["", "", "Licence texts", LINE, "", "PDF.js", LINE, PDFJS.read_text().strip(), ""]
    for d in dists:
        out += ["", LINE, f"{d.name} {d.version}: {licence_of(d)}", LINE]
        texts = texts_of(d)
        if not texts:
            out.append("The package holds no licence text.")
        for file, text in texts:
            out += [f"[{file}]", "", text, ""]
    lines = "\n".join(out).splitlines()
    return "\n".join(line.rstrip() for line in lines).rstrip() + "\n"


def main() -> int:
    text = build()
    if "--check" in sys.argv[1:]:
        if OUT.exists() and OUT.read_text(encoding="utf-8") == text:
            return 0
        print("THIRD_PARTY_NOTICES.txt is out of date: run deploy/third_party_notices.py")
        return 1
    OUT.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
