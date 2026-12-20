# tests/test_vault.py
"""PROOF bahwa vault aman dari pemilik bot.

Dijalankan CI/manual: python -m unittest tests.test_vault
Bukti yang dihasilkan (fail = vault bocor):
 1. ciphertext di DB != plaintext, gak ada byte plaintext di file DB
 2. passphrase salah => decrypt gagal (GCM auth)
 3. owner pegang file DB + semua row => tetep gak bisa baca key
 4. logging gak pernah nulis plaintext key
"""
import importlib.util
import logging
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, relpath))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


try:
    import cryptography  # noqa: F401
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False


@unittest.skipUnless(HAS_CRYPTO, "paket cryptography tidak terinstall")
class TestVaultProof(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.gettempdir(), "vault_proof_test.db")
        if os.path.exists(self.db):
            os.remove(self.db)
        self.vault = _load("crypto_vault", "bot/services/crypto_vault.py")
        self.vault.init_db(self.db)
        self.api_key = "okx-api-key-ABC123SUPERSECRET"
        self.secret = "okx-secret-XYZ999TOPSECRET"
        self.passphrase = "passphrase-user-rahasia"

    def tearDown(self):
        self.vault._unlocked.clear()
        if os.path.exists(self.db):
            os.remove(self.db)

    def test_db_contains_no_plaintext(self):
        self.vault.store_keys(self.db, 4242, self.api_key, self.secret, self.passphrase)
        raw = open(self.db, "rb").read()
        # proof #1: nol byte plaintext di file DB
        self.assertNotIn(self.api_key.encode(), raw)
        self.assertNotIn(self.secret.encode(), raw)
        self.assertNotIn(self.passphrase.encode(), raw)
        # row DB harus cuma salt/nonce/ct/fp
        with sqlite3.connect(self.db) as db:
            row = db.execute("SELECT salt, nonce, ct, key_fp FROM user_okx_keys").fetchone()
        self.assertEqual(len(row[0]), 16)  # salt
        self.assertEqual(len(row[1]), 12)  # nonce
        self.assertGreater(len(row[2]), 60)  # ct (AESGCM: blob + 16 tag)
        self.assertNotEqual(row[3], self.api_key)  # fingerprint, bukan key

    def test_wrong_passphrase_fails(self):
        self.vault.store_keys(self.db, 4242, self.api_key, self.secret, self.passphrase)
        self.vault.lock(4242)  # store_keys auto-unlock; simulasi bot restart
        self.assertFalse(self.vault.unlock(self.db, 4242, "passphrase-salah"))
        self.assertFalse(self.vault.is_unlocked(4242))
        # passphrase bener -> bisa unlock
        self.assertTrue(self.vault.unlock(self.db, 4242, self.passphrase))
        keys = self.vault.get_keys(4242)
        self.assertEqual(keys[0], self.api_key)
        self.assertEqual(keys[1], self.secret)
        self.assertEqual(keys[2], self.passphrase)

    def test_owner_with_db_file_cannot_read(self):
        """Simulasi: owner copy file DB + baca semua row = tetap gak dapat key."""
        self.vault.store_keys(self.db, 4242, self.api_key, self.secret, self.passphrase)
        self.vault.lock(4242)  # bot "restart"
        stolen = self.db + ".stolen"
        with sqlite3.connect(stolen) as src:
            row = sqlite3.connect(self.db).execute(
                "SELECT salt, nonce, ct FROM user_okx_keys").fetchone()
        self.assertIsNone(self.vault.get_keys(4242))
        # owner coba brute force manual dengan passphrase ngawur:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.exceptions import InvalidTag
        salt, nonce, ct = row
        for guess in ("admin", "owner", "123456", "password", ""):
            try:
                AESGCM(self.vault._derive(guess, salt)).decrypt(nonce, ct, None)
                self.fail("VAHAN: tebakan passphrase berhasil — vault bocor!")
            except InvalidTag:
                pass  # benar: gagal
        os.remove(stolen)

    def test_no_plaintext_in_logs(self):
        records = []

        class Capture(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        cap = Capture()
        logging.getLogger().addHandler(cap)
        try:
            self.vault.store_keys(self.db, 4242, self.api_key, self.secret, self.passphrase)
            self.vault.unlock(self.db, 4242, self.passphrase)
            self.vault.lock(4242)
        finally:
            logging.getLogger().removeHandler(cap)
        for msg in records:
            self.assertNotIn(self.api_key, msg)
            self.assertNotIn(self.secret, msg)
            self.assertNotIn(self.passphrase, msg)

    def test_delete_and_fingerprint(self):
        self.vault.store_keys(self.db, 4242, self.api_key, self.secret, self.passphrase)
        fp = self.vault.stored_fingerprint(self.db, 4242)
        self.assertEqual(len(fp), 12)
        self.assertNotIn(self.api_key, fp)
        self.vault.delete_keys(self.db, 4242)
        self.assertFalse(self.vault.has_stored(self.db, 4242))
        self.assertFalse(self.vault.unlock(self.db, 4242, self.passphrase))


if __name__ == "__main__":
    unittest.main()
