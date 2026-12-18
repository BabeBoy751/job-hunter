from datetime import datetime

import pytest
from cryptography.fernet import Fernet, InvalidToken

from jobhunter.config import in_active_hours, load_companies
from jobhunter.crypto import decrypt_file, encrypt_file, generate_key

SETTINGS = {"active_hours": {"start": 8, "end": 24}}


def at(h: int, m: int = 0) -> datetime:
    return datetime(2026, 12, 18, h, m)  # naive: hour is read as Cairo wall-clock time


@pytest.mark.parametrize(
    "hour, minute, expected",
    [(7, 59, False), (8, 0, True), (23, 59, True), (0, 30, False)],
)
def test_in_active_hours(hour, minute, expected):
    assert in_active_hours(SETTINGS, at(hour, minute)) is expected


def test_in_active_hours_end_before_midnight():
    settings = {"active_hours": {"start": 8, "end": 22}}
    assert in_active_hours(settings, at(21, 59)) is True
    assert in_active_hours(settings, at(22, 0)) is False


def test_load_companies_reads_existing_and_skips_missing(tmp_path):
    a = tmp_path / "a.yaml"
    a.write_text("companies:\n  - name: Acme\n  - name: Beta\n", encoding="utf-8")
    b = tmp_path / "b.yaml"
    b.write_text("companies:\n  - name: Gamma\n", encoding="utf-8")
    settings = {
        "search": {
            "careers": {
                "companies_files": [str(a), str(tmp_path / "missing.yaml"), str(b)]
            }
        }
    }
    names = [c["name"] for c in load_companies(settings)]
    assert names == ["Acme", "Beta", "Gamma"]


def test_load_companies_empty_when_no_files():
    assert load_companies({"search": {"careers": {"companies_files": []}}}) == []


def test_encrypt_decrypt_roundtrip(tmp_path):
    key = generate_key()
    src = tmp_path / "cv.docx"
    payload = b"PK\x03\x04 fake docx bytes \x00\xff"
    src.write_bytes(payload)

    enc = tmp_path / "secrets" / "cv.docx.enc"
    encrypt_file(src, enc, key)
    assert enc.read_bytes() != payload

    out = tmp_path / "private" / "cv.docx"
    decrypt_file(enc, out, key)
    assert out.read_bytes() == payload


def test_decrypt_with_wrong_key_fails(tmp_path):
    src = tmp_path / "cv.docx"
    src.write_bytes(b"data")
    enc = tmp_path / "cv.enc"
    encrypt_file(src, enc, Fernet.generate_key().decode())
    with pytest.raises(InvalidToken):
        decrypt_file(enc, tmp_path / "out.docx", Fernet.generate_key().decode())
