# bot/services/crypto_vault.py
"""Vault API key multi-user — encrypted at rest, owner PROVABLY can't read.

DESAIN:
- Enkripsi: AES-256-GCM (authenticated) via paket `cryptography`.
- Kunci enkripsi: scrypt(okx_passphrase_user, salt_acak) — passphrase
  DIPAKAI sebagai password vault tapi TIDAK PERNAH disimpan.
  File DB (SQLite) cuma berisi: user_id, salt, nonce, ciphertext, fingerprint.
  Tanpa passphrase user, ciphertext gak bisa dibuka — termasuk oleh
  pemilik VPS/bot yang pegang file DB-nya.
- Plaintext (api key/secret/passphrase) cuma hidup di RAM cache setelah
  user unlock (per bot-restart). Bot mati = cache ilang, DB tetap aman.
- Prove-it: tests/test_vault.py membuktikan (1) ciphertext != plaintext,
  (2) passphrase salah = gagal, (3) dump DB bebas plaintext,
  (4) logging gak pernah nulis key.

Batas jujur: selama bot berjalan, key user yang udah di-unlock ADA di RAM
proses — itu kebutuhan mutlak untuk nge-sign request ke exchange.
Owner yang jahat bisa teksnikal dump RAM. Yang DIPERSEGARAKAN: DB at rest,
log, chat history, dan pembacaan pasif. User WAJIB juga set IP whitelist
+ permission Trade-only di OKX biar key bocor pun gak terpakai.
"""
import hashlib
import json
import logging
import os
import sqlite3
import time
from typing import Dict, Optional, Tuple

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS user_okx_keys (
    user_id INTEGER PRIMARY KEY,
    salt BLOB NOT NULL,
    nonce BLOB NOT NULL,
    ct BLOB NOT NULL,
    key_fp TEXT NOT NULL,
    created INTEGER NOT NULL,
    updated INTEGER NOT NULL
);
"""

# RAM cache: user_id -> {"api_key","secret_key","passphrase","ts"}
_unlocked: Dict[int, Dict[str, str]] = {}

N = 2 ** 15  # scrypt cost


def _derive(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt,
                          n=N, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)


def fingerprint(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()[:12]


def store_keys(db_path: str, user_id: int, api_key: str,
               secret_key: str, passphrase: str) -> None:
    """Simpan keys terenkripsi. Passphrase user = password vault."""
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive(passphrase, salt)
    blob = json.dumps({"a": api_key, "s": secret_key, "p": passphrase},
                      separators=(",", ":")).encode("utf-8")
    ct = AESGCM(key).encrypt(nonce, blob, None)
    with sqlite3.connect(db_path) as db:
        db.execute(
            """INSERT INTO user_okx_keys (user_id, salt, nonce, ct, key_fp, created, updated)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET
                 salt=excluded.salt, nonce=excluded.nonce, ct=excluded.ct,
                 key_fp=excluded.key_fp, updated=excluded.updated""",
            (user_id, salt, nonce, ct, fingerprint(api_key),
             int(time.time()), int(time.time())))
        db.commit()
    _unlocked[user_id] = {"api_key": api_key, "secret_key": secret_key,
                          "passphrase": passphrase, "ts": int(time.time())}


def unlock(db_path: str, user_id: int, passphrase: str) -> bool:
    """Coba buka vault dengan passphrase. Sukses -> cache RAM."""
    with sqlite3.connect(db_path) as db:
        row = db.execute(
            "SELECT salt, nonce, ct FROM user_okx_keys WHERE user_id=?",
            (user_id,)).fetchone()
    if not row:
        return False
    salt, nonce, ct = row
    try:
        blob = AESGCM(_derive(passphrase, salt)).decrypt(nonce, ct, None)
    except InvalidTag:
        return False
    d = json.loads(blob)
    _unlocked[user_id] = {"api_key": d["a"], "secret_key": d["s"],
                          "passphrase": d["p"], "ts": int(time.time())}
    return True


def lock(user_id: int) -> bool:
    return _unlocked.pop(user_id, None) is not None


def get_keys(user_id: int) -> Optional[Tuple[str, str, str]]:
    entry = _unlocked.get(user_id)
    if not entry:
        return None
    return entry["api_key"], entry["secret_key"], entry["passphrase"]


def is_unlocked(user_id: int) -> bool:
    return user_id in _unlocked


def has_stored(db_path: str, user_id: int) -> bool:
    with sqlite3.connect(db_path) as db:
        row = db.execute("SELECT 1 FROM user_okx_keys WHERE user_id=?",
                         (user_id,)).fetchone()
    return row is not None


def stored_fingerprint(db_path: str, user_id: int) -> Optional[str]:
    with sqlite3.connect(db_path) as db:
        row = db.execute("SELECT key_fp FROM user_okx_keys WHERE user_id=?",
                         (user_id,)).fetchone()
    return row[0] if row else None


def delete_keys(db_path: str, user_id: int) -> None:
    with sqlite3.connect(db_path) as db:
        db.execute("DELETE FROM user_okx_keys WHERE user_id=?", (user_id,))
        db.commit()
    _unlocked.pop(user_id, None)


def init_db(db_path: str) -> None:
    with sqlite3.connect(db_path) as db:
        db.executescript(SCHEMA)
        db.commit()
