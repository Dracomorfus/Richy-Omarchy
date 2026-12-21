"""Portable, bounded MCPFS document sets. No symlinks, repo trees or raw chat stores."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import time
import unicodedata


class Problem(Exception):
    pass


LIMIT = 32 * 1024 * 1024
TOTAL = 64 * 1024 * 1024
COUNT = 2048
IGNORE = set(
    "private _private secrets vault node_modules venv build builds dist out target caches cache __pycache__ transcripts logs keys credentials".split()
)
EXT = set(
    "md markdown txt rst csv tsv pdf odt ods docx xlsx pptx png jpg jpeg gif webp svg json yaml yml toml drawio html htm wav mp3 mp4".split()
)
BAD = re.compile(
    rb"(?im)(-----BEGIN [^-\r\n]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|tskey-)[A-Za-z0-9_-]{16,}|(?:password|passwd|authorization|secret|token|api[ _-]?key)[\"']?\s*[:=]\s*[\"']?[^\s\"']{5,}|https?://[^\s/:]+:[^\s@]+@)"
)
SENSITIVE = {
    "auth.json",
    "config.json",
    "credentials.json",
    "machine.json",
    "id_rsa",
    "id_ed25519",
    "tokens.json",
    "cookies.json",
    "settings.json",
    "history.json",
    "history.jsonl",
}


def require(ok, reason):
    if not ok:
        raise Problem(reason)


def slug(name):
    require(
        isinstance(name, str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}", name)
        and not reserved(name),
        "Use a short name containing letters, digits, - or _.",
    )
    return name.lower()


def reserved(part):
    return bool(
        re.fullmatch(
            r"con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$", part.split(".")[0].casefold()
        )
    )


def check_path(name):
    require(
        isinstance(name, str) and 0 < len(name) <= 220 and unicodedata.normalize("NFC", name) == name,
        "Invalid or non-normalized project path.",
    )
    parts = name.split("/")
    for part in parts:
        require(
            part
            and not part.startswith(".")
            and not part.endswith((" ", "."))
            and not reserved(part)
            and not re.search(r'[\\:*?"<>|\x00-\x1f\x7f]', part)
            and part.casefold() not in IGNORE,
            "Unsafe or excluded document path.",
        )
    require(eligible(parts[-1]), "Unsupported document type or private filename.")
    require(not BAD.search(name.encode()), "Sensitive file name held back.")
    return name


def eligible(name):
    return name.casefold() not in SENSITIVE and PurePosixPath(name).suffix[1:].casefold() in EXT


def regular(path):
    require(
        not path.is_symlink() and not getattr(path, "is_junction", lambda: False)(),
        "Linked path refused.",
    )
    if path.exists():
        require(path.is_dir() or (path.is_file() and path.stat().st_nlink == 1), "Special file refused.")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(data):
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def read(path, default=None):
    regular(path)
    return json.loads(path.read_bytes()) if path.exists() else default


def atomic(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    regular(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data if isinstance(data, bytes) else json_bytes(data))
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
        if os.name == "posix":
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        temp.unlink(missing_ok=True)


def exclusions(root):
    path = root / ".richy-local"
    regular(path)
    names = set()
    if path.is_file():
        for line in path.read_text("utf-8-sig").splitlines():
            value = line.strip().replace("\\", "/").strip("/")
            if value and not value.startswith("#"):
                names.add(value.casefold())
    return names


def hidden(key, private):
    return any(key.casefold() == x or key.casefold().startswith(x + "/") for x in private)


def scan(root):
    root = Path(root)
    regular(root)
    require(
        root.is_dir() and not any((root / x).exists() for x in (".git", ".hg", ".svn", ".richy-private")),
        "Select a non-private document folder outside a repository.",
    )
    private = exclusions(root)
    raw, skipped = {}, []

    def visit(folder):
        for path in sorted(folder.iterdir()):
            key = path.relative_to(root).as_posix()
            if path.name.startswith(".") or path.name.casefold() in IGNORE or hidden(key, private):
                skipped.append(key)
                continue
            regular(path)
            if path.is_dir():
                if any((path / mark).exists() for mark in (".git", ".hg", ".svn", ".richy-private")):
                    skipped.append(key)
                    continue
                visit(path)
            elif eligible(path.name):
                check_path(key)
                require(path.stat().st_size <= LIMIT, "File exceeds 32 MiB. Mark it local or reduce it.")
                raw[key] = path.read_bytes()
                require(
                    len(raw) <= COUNT and sum(map(len, raw.values())) <= TOTAL,
                    "Hub workspace limit exceeded.",
                )
            else:
                skipped.append(key)

    visit(root)
    validate(raw)
    return raw, skipped


def validate(raw):
    require(len(raw) <= COUNT and sum(map(len, raw.values())) <= TOTAL, "Project too large.")
    seen = {}
    for path, data in raw.items():
        check_path(path)
        require(len(data) <= LIMIT, "File exceeds 32 MiB.")
        require(not BAD.search(data), "Possible credential detected. Remove it or mark its file local.")
        for i, part in enumerate(path.split("/")):
            prefix = "/".join(path.split("/")[: i + 1])
            tag = (prefix, prefix == path)
            require(seen.setdefault(prefix.casefold(), tag) == tag, "Filename collision across devices.")


def manifest(raw):
    return {key: {"sha": sha(data), "size": len(data)} for key, data in raw.items()}


def validate_manifest(files):
    require(isinstance(files, dict) and 0 < len(files) <= COUNT, "A revision needs documents.")
    total = 0
    for name, row in files.items():
        check_path(name)
        require(
            isinstance(row, dict)
            and set(row) == {"sha", "size"}
            and isinstance(row["size"], int)
            and 0 <= row["size"] <= LIMIT
            and re.fullmatch("[a-f0-9]{64}", str(row["sha"])),
            "Invalid document reference.",
        )
        total += row["size"]
    require(total <= TOTAL, "Project exceeds 64 MiB.")
    validate({k: b"" for k in files})


def safe_dest(root, key):
    path = root
    regular(path)
    require(not hidden(key, exclusions(root)), "Incoming document would overwrite a private path.")
    for part in check_path(key).split("/"):
        require(
            not any((path / x).exists() for x in (".git", ".hg", ".svn", ".richy-private")),
            "Protected tree.",
        )
        path = path / part
        regular(path)
    return path


def timestamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
