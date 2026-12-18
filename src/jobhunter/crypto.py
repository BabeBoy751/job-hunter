"""Fernet encryption for personal CVs. Key comes from env JH_KEY.

CLI:
  python -m jobhunter.crypto keygen
  python -m jobhunter.crypto encrypt   # private/*.docx -> secrets/*.docx.enc
  python -m jobhunter.crypto decrypt   # secrets/*.docx.enc -> private/*.docx
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from cryptography.fernet import Fernet

from jobhunter.config import repo_root

FILES = ["cv_flutter.docx", "cv_se.docx"]


def generate_key() -> str:
    return Fernet.generate_key().decode("ascii")


def _fernet(key: str) -> Fernet:
    if not key:
        raise SystemExit("JH_KEY is not set. Export the Fernet key first (python -m jobhunter.crypto keygen).")
    return Fernet(key.encode("ascii") if isinstance(key, str) else key)


def encrypt_file(src: str | Path, dst: str | Path, key: str) -> None:
    token = _fernet(key).encrypt(Path(src).read_bytes())
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(token)


def decrypt_file(src: str | Path, dst: str | Path, key: str) -> None:
    plain = _fernet(key).decrypt(Path(src).read_bytes())
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(plain)


def _env_key() -> str:
    key = os.environ.get("JH_KEY", "").strip()
    if not key:
        raise SystemExit("JH_KEY environment variable is missing. Set it to the Fernet key.")
    return key


def _pairs(root: Path) -> list[tuple[Path, Path]]:
    return [
        (root / "private" / name, root / "secrets" / f"{name}.enc")
        for name in FILES
    ]


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("keygen", "encrypt", "decrypt"):
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "keygen":
        print(generate_key())
        return 0
    key = _env_key()
    root = repo_root()
    if cmd == "encrypt":
        for plain, enc in _pairs(root):
            if not plain.is_file():
                raise SystemExit(f"Missing plaintext file: {plain}")
            encrypt_file(plain, enc, key)
            print(f"encrypted {plain.name} -> {enc.relative_to(root).as_posix()}")
    else:
        for plain, enc in _pairs(root):
            if not enc.is_file():
                raise SystemExit(f"Missing encrypted file: {enc}")
            decrypt_file(enc, plain, key)
            print(f"decrypted {enc.name} -> {plain.relative_to(root).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
