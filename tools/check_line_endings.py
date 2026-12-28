"""Check the tracked Git index and working-tree newline policy without writing files."""

from pathlib import Path, PurePosixPath
import subprocess


LF_SUFFIXES = frozenset(
    {".py", ".json", ".toml", ".yaml", ".yml", ".md", ".txt", ".html", ".ps1", ".spec"}
)
CRLF_SUFFIXES = frozenset({".bat", ".cmd"})
MANAGED_DOTFILES = frozenset({".gitattributes", ".gitignore", ".editorconfig"})
PROTECTED_DIRS = frozenset({"tests_fixtures", "third_party", "cores"})
PROTECTED_ROOT_FILES = frozenset({"LICENSE", "COPYRIGHT"})


def is_protected(path: str) -> bool:
    posix_path = PurePosixPath(path)
    return posix_path.parts[0] in PROTECTED_DIRS or path in PROTECTED_ROOT_FILES


def expected_eol(path: str) -> str | None:
    if is_protected(path):
        return None
    posix_path = PurePosixPath(path)
    if posix_path.suffix.lower() in CRLF_SUFFIXES:
        return "crlf"
    if posix_path.suffix.lower() in LF_SUFFIXES or posix_path.name in MANAGED_DOTFILES:
        return "lf"
    return None


def valid_worktree_bytes(data: bytes, eol: str) -> bool:
    if b"\x00" in data:
        return False
    if eol == "lf":
        return b"\r" not in data
    without_pairs = data.replace(b"\r\n", b"")
    return b"\r" not in without_pairs and b"\n" not in without_pairs


def check(root: Path) -> tuple[int, list[str]]:
    listing = subprocess.check_output(["git", "ls-files", "--eol", "-z"], cwd=root)
    errors = []
    checked = 0
    for entry in listing.split(b"\x00"):
        if not entry:
            continue
        metadata, raw_path = entry.split(b"\t", 1)
        path = raw_path.decode("utf-8", errors="surrogateescape")
        fields = metadata.decode("ascii").split()
        if is_protected(path):
            if "attr/-text" not in fields:
                errors.append(f"{path}: byte-preserved file must have -text attributes")
            continue
        eol = expected_eol(path)
        if eol is None:
            continue
        checked += 1
        if "attr/text" not in fields or f"eol={eol}" not in fields:
            errors.append(f"{path}: expected Git text eol={eol} attributes")
        if fields[0] not in ("i/lf", "i/none"):
            errors.append(f"{path}: Git index must contain LF, found {fields[0]}")
        try:
            data = (root / path).read_bytes()
        except OSError as exc:
            errors.append(f"{path}: cannot read working tree: {exc}")
            continue
        if not valid_worktree_bytes(data, eol):
            errors.append(f"{path}: working tree must contain {eol.upper()} only")
    return checked, errors


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    checked, errors = check(root)
    for error in errors:
        print(error)
    print(f"Line endings: {checked} managed files checked, {len(errors)} violation(s)")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
