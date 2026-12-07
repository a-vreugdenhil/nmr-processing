"""Replace names, machine names and folder names recorded inside Bruker data with placeholders.

TopSpin writes the operating-system account, the computer name and the data folder names (user
group and sample) into the headers and audit trails of every data set. Run this on test data
before sharing it::

    python -m nmrproc.anonymize testdata            # rewrite the files in place
    python -m nmrproc.anonymize testdata --dry-run  # only report what would change

The identifying strings are found in each data set's own headers and then replaced everywhere in
its text files, byte for byte (line endings and all other content are untouched). The numerical
data files are never modified. Session files (``.nmrproc``) also lose their saved absolute path.
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

USER, HOST, SAMPLE = b"user", b"instrument", b"sample"

# Strings that are already harmless and must never be treated as identifying.
SAFE = {b"user", b"instrument", b"sample", b"root", b"demo", b"guest", b"nmr", b"data",
        b"topspin", b"bruker", b"default", b"admin"}

HEADER = re.compile(rb"^\$\$ \d{4}-\d{2}-\d{2} [\d:.]+ [+-]\d{4}[ \t]+([^@\s]+)@(\S+)", re.MULTILINE)
DATA_PATH = re.compile(rb"[/\\]data[/\\]([^/\\\r\n]+)[/\\]nmr[/\\]([^/\\\r\n]+)[/\\]\d+", re.IGNORECASE)
LOCAL_ACQU = re.compile(rb"local_acqu[/\\]([^/\\\r\n]+)[/\\]\d+")
CONFIG = re.compile(rb"\.topspin-([^/\\\s]+)")
WINDOWS_USER = re.compile(rb"[A-Za-z]:[/\\]+Users[/\\]+([^/\\\r\n\"']+)", re.IGNORECASE)
EMAIL = re.compile(rb"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
SESSION_PATH = re.compile(rb'("data_path"\s*:\s*)"(?:[^"\\]|\\.)*"')
MIN_TOKEN_LENGTH = 3
# Bruker's own contacts appear in the programs it ships with TopSpin (e.g. au/src files).
VENDOR_DOMAINS = (b"bruker.com", b"bruker.de", b"bruker-biospin.com")
EXTRA_PLACEHOLDER = b"anonymous"


@dataclass
class Report:
    """What was found and done: tokens by placeholder, changed files, and leftovers."""

    tokens: dict = field(default_factory=dict)  # identifying string -> placeholder
    changed: dict = field(default_factory=dict)  # file -> number of replacements
    leftovers: list = field(default_factory=list)  # (file, description) the tool cannot fix
    too_short: int = 0  # identifying strings too short to replace safely (check by hand)
    files_scanned: int = 0

    @property
    def clean(self) -> bool:
        return not self.leftovers and not self.too_short

    def lines(self, show_names: bool = False) -> list[str]:
        out = [f"Scanned {self.files_scanned} files."]
        for token, placeholder in sorted(self.tokens.items(), key=lambda kv: kv[1]):
            out.append(f"  found {describe(token, show_names)}  ->  '{placeholder.decode()}'")
        for path, count in sorted(self.changed.items()):
            out.append(f"  changed {path}  ({count} replacements)")
        for path, what in self.leftovers:
            out.append(f"  WARNING {path}: {what}")
        if self.too_short:
            out.append(f"  WARNING {self.too_short} identifying string(s) were shorter than "
                       f"{MIN_TOKEN_LENGTH} characters and were not replaced; edit them by hand.")
        if not self.tokens and not self.changed:
            out.append("Nothing to anonymize.")
        elif self.clean:
            out.append("Done: no identifying strings remain.")
        return out


def describe(token: bytes, show_names: bool) -> str:
    text = token.decode("utf-8", errors="replace")
    return f"'{text}'" if show_names else f"'{text[:1]}...' ({len(text)} characters)"


def is_binary(data: bytes) -> bool:
    return b"\0" in data[:8192]


def _identifying(token: bytes) -> bool:
    return token.lower() not in SAFE


def discover(texts: list[bytes]) -> tuple[dict, int]:
    """Find identifying strings in the headers of the given text files.

    Returns ({token: placeholder}, number of strings too short to be replaced safely).
    """
    found: dict = {}
    for data in texts:
        for account, host in HEADER.findall(data):
            found[account.strip()] = USER
            found[host.strip()] = HOST
        for folder, sample in DATA_PATH.findall(data):
            found[folder.strip()] = USER
            found[sample.strip()] = SAMPLE
        for sample in LOCAL_ACQU.findall(data):
            found[sample.strip()] = SAMPLE
        for config in CONFIG.findall(data):
            found[config.strip()] = HOST
        for name in WINDOWS_USER.findall(data):
            found[name.strip()] = USER
    real = {token: placeholder for token, placeholder in found.items() if _identifying(token)}
    usable = {token: placeholder for token, placeholder in real.items()
              if len(token) >= MIN_TOKEN_LENGTH}
    return usable, len(real) - len(usable)


def apply(data: bytes, tokens: dict) -> tuple[bytes, int]:
    """Replace every token (longest first, so a token inside another cannot spoil it)."""
    count = 0
    for token in sorted(tokens, key=len, reverse=True):
        count += data.count(token)
        data = data.replace(token, tokens[token])
    return data, count


def anonymize(paths, dry_run: bool = False, extra=()) -> Report:
    """Anonymize every file under the given folders (or the given files).

    ``extra`` lists further names to replace (and to look for in every file, binary ones
    included) that the data headers do not reveal.
    """
    files: list[Path] = []
    names: dict = {}  # file -> its name below the folder given (what may need renaming)
    for path in map(Path, paths):
        found = [p for p in sorted(path.rglob("*")) if p.is_file()] if path.is_dir() else [path]
        for p in found:
            names[p] = str(p.relative_to(path)) if path.is_dir() else p.name
        files += found
    contents = {p: p.read_bytes() for p in files}
    report = Report(files_scanned=len(files))
    texts = [data for data in contents.values() if not is_binary(data)]
    report.tokens, report.too_short = discover(texts)
    for name in extra:
        encoded = name.encode("utf-8")
        if len(encoded) >= MIN_TOKEN_LENGTH:
            report.tokens[encoded] = EXTRA_PLACEHOLDER
        else:
            report.too_short += 1
    for path, data in contents.items():
        if is_binary(data):
            continue
        new, count = apply(data, report.tokens)
        if path.suffix == ".nmrproc":  # a saved session: drop the absolute path of the data
            new, n = SESSION_PATH.subn(rb"\1null", new)
            count += n
        if new != data:
            report.changed[str(path)] = count
            if not dry_run:
                path.write_bytes(new)
            contents[path] = new
    report.leftovers = verify(contents, report.tokens, names)
    return report


def has_personal_email(data: bytes) -> bool:
    """True for an e-mail address that is not one of the instrument vendor's own."""
    for match in EMAIL.finditer(data):
        domain = match.group().rsplit(b"@", 1)[1].lower()
        if not any(domain == vendor or domain.endswith(b"." + vendor) for vendor in VENDOR_DOMAINS):
            return True
    return False


NAME_MESSAGE = "a file or folder name contains an identifying string; rename it by hand"


def verify(contents: dict, tokens: dict, names: dict | None = None) -> list:
    """Anything identifying that is still present, including in files that are not edited.

    File and folder names are checked only below the folder being anonymized (``names``):
    the folders above it, such as C:\\Users\\<you>\\..., are not part of the data.
    """
    left = []
    lowered = [token.lower() for token in tokens]
    for path, data in contents.items():
        binary = is_binary(data)
        low = data.lower()
        shown = names.get(path, str(path)) if names else str(path)
        name = shown.lower().encode("utf-8", errors="replace")
        for token in lowered:
            if token in low:
                where = "a binary data file (not edited)" if binary else "a text file"
                left.append((str(path), f"still contains an identifying string in {where}"))
            if token in name:
                left.append((str(path), NAME_MESSAGE))
        if not binary:
            if any(m.strip().lower() not in SAFE for m in WINDOWS_USER.findall(data)):
                left.append((str(path), "contains a Windows user folder name"))
            if has_personal_email(data):
                left.append((str(path), "contains something that looks like an e-mail address"))
    return left


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m nmrproc.anonymize",
        description="Replace user, computer and sample names in Bruker data with placeholders.")
    parser.add_argument("paths", nargs="+", help="data folders (or files) to anonymize")
    parser.add_argument("--dry-run", action="store_true", help="report only; change nothing")
    parser.add_argument("--also", action="append", default=[], metavar="NAME",
                        help="another name to replace and look for everywhere (repeatable)")
    parser.add_argument("--show-names", action="store_true",
                        help="print the names found (by default they are masked)")
    args = parser.parse_args(argv)
    report = anonymize(args.paths, dry_run=args.dry_run, extra=args.also)
    print("\n".join(report.lines(show_names=args.show_names)))
    if args.dry_run and report.changed:
        print("Dry run: nothing was written.")
    return 0 if report.clean else 1


if __name__ == "__main__":
    sys.exit(main())
