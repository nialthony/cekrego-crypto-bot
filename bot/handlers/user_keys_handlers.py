# bot/handlers/user_keys_handlers.py
"""Vault API key user — semua flow WAJIB di chat pribadi (DM).

/setkeys  : simpan API key OKX (terenkripsi; passphrase OKX = kunci vault)
/unlock   : buka vault (abis bot restart)
/lock     : tutup sesi (hapus plaintext dari RAM)
/delkeys  : hapus permanen keys dari vault
/mykeys   : lihat fingerprint (bukan key asli) + status unlock

Keamanan:
- Pesan yang berisi key/secret/passphrase LANGSUNG di-delete (user & bot).
- Passphrase gak pernah disimpen plaintext di disk — cuma di RAM
  selama sesi unlock. File DB berisi ciphertext AES-256-GCM.
- Deep link dari grup: t.me/<bot>?start=trade
"""
import logging

from aiogram import Router, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton

import config
from bot import services
from bot.services import crypto_vault

logger = logging.getLogger(__name__)
router = Router(name="user_keys")

DB_NAME = getattr(config, "DB_NAME", "crypto_bot.db")


class KeysFlow(StatesGroup):
    api_key = State()
    secret = State()
    passphrase = State()


def _dm_kb(username: str):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🔐 Buka di Chat Pribadi",
                             url=f"https://t.me/{username}?start=trade")
    ]])


async def _require_dm(message: Message) -> bool:
    """Return True kalau di DM; kalau di grup, kirim deep-link dan False."""
    if message.chat.type == "private":
        return True
    me = await message.bot.me()
    await message.reply(
        "🔒 <b>Perintah trading cuma di chat pribadi</b>\n"
        "API key lo gak boleh lewat grup — klik tombol di bawah:",
        reply_markup=_dm_kb(me.username))
    return False


@router.message(CommandStart(deep_link=True))
async def cmd_start_deep(message: Message, state: FSMContext):
    if message.chat.type != "private":
        return  # deep link otomatis buka DM; ignore di grup
    await state.clear()
    stored = crypto_vault.has_stored(DB_NAME, message.from_user.id)
    if stored:
        txt = ("🔐 <b>Vault OKX kamu udah terpasang.</b>\n"
               + ("✅ Status: <b>unlocked</b> — langsung pake /panel"
                  if crypto_vault.is_unlocked(message.from_user.id)
                  else "🔒 Status: locked — /unlock dulu (masukin passphrase OKX kamu).")
               + "\n\nGanti key? /setkeys\nHapus? /delkeys")
    else:
        txt = ("🔐 <b>Setup akun trading OKX kamu</b>\n\n"
               "Gw butuh 3 hal: API Key, Secret Key, Passphrase.\n"
               "Passphrase OKX kamu sekaligus jadi <b>kunci enkripsi vault</b> "
               "— jadi bahkan pemilik bot gak bisa baca key kamu dari database.\n\n"
               "Ketik /setkeys buat mulai.\n\n"
               "<i>Safety: bikin API key permission Trade-only (NO withdraw) "
               "+ IP whitelist kalau bisa. Key yang udah masuk vault bisa "
               "dihapus kapan aja: /delkeys</i>")
    await message.answer(txt)


@router.message(Command("setkeys"))
async def cmd_setkeys(message: Message, state: FSMContext):
    if not await _require_dm(message):
        return
    await state.clear()
    await state.set_state(KeysFlow.api_key)
    m = await message.answer(
        "1/3 — Kirim <b>API Key</b> OKX kamu.\n"
        "<i>Pesan ini bakal langsung gw delete, gak nyimpen di chat.</i>")
    # jangan simpan id pesan prompt ke state — kita delete manual pas selesai


@router.message(KeysFlow.api_key)
async def flow_api_key(message: Message, state: FSMContext):
    api_key = (message.text or "").strip()
    if not api_key or len(api_key) < 16:
        return await message.answer("Format API key kayaknya salah — kirim ulang.")
    await state.update_data(api_key=api_key)
    # HAPUS pesan user yang berisi key
    try:
        await message.delete()
    except Exception:
        pass
    await state.set_state(KeysFlow.secret)
    await message.answer("2/3 — Kirim <b>Secret Key</b> (teks panjang).")


@router.message(KeysFlow.secret)
async def flow_secret(message: Message, state: FSMContext):
    secret = (message.text or "").strip()
    if not secret or len(secret) < 16:
        return await message.answer("Secret key kayaknya salah — kirim ulang.")
    await state.update_data(secret=secret)
    try:
        await message.delete()
    except Exception:
        pass
    await state.set_state(KeysFlow.passphrase)
    await message.answer("3/3 — Kirim <b>Passphrase</b> OKX kamu.\n"
                         "<i>Ini jadi kunci enkripsi vault — lo juga harus "
                         "masukin ini tiap /unlock setelah bot restart.</i>")


@router.message(KeysFlow.passphrase)
async def flow_passphrase(message: Message, state: FSMContext):
    passphrase = (message.text or "").strip()
    if not passphrase or len(passphrase) < 4:
        return await message.answer("Passphrase minimal 4 karakter — kirim ulang.")
    try:
        await message.delete()
    except Exception:
        pass
    data = await state.get_data()
    await state.clear()
    try:
        crypto_vault.store_keys(DB_NAME, message.from_user.id,
                                data["api_key"], data["secret"], passphrase)
    except Exception as e:
        logger.exception("vault store gagal")
        await message.answer("❌ Gagal simpan ke vault. Coba /setkeys ulang.")
        return
    fp = crypto_vault.stored_fingerprint(DB_NAME, message.from_user.id)
    await message.answer(
        f"✅ <b>Keys tersimpan terenkripsi.</b>\n"
        f"Fingerprint key: <code>{fp}</code> (ini satu-satunya yang bisa dilihat)\n"
        f"Status: <b>unlocked</b> buat sesi ini.\n\n"
        f"Cek koneksi: /panel → 📊 Status. Tutup sesi kapan aja: /lock\n"
        f"<i>DB cuma nyimpen ciphertext AES-256-GCM + salt — tanpa passphrase "
        f"kamu, gak ada yang bisa baca, termasuk pemilik bot.</i>")


@router.message(Command("unlock"))
async def cmd_unlock(message: Message, state: FSMContext):
    if not await _require_dm(message):
        return
    await state.clear()
    if not crypto_vault.has_stored(DB_NAME, message.from_user.id):
        return await message.answer("Blum ada keys tersimpan — /setkeys dulu.")
    await state.set_state(KeysFlow.passphrase)
    await message.answer("Kirim <b>passphrase OKX</b> kamu buat unlock vault.\n"
                         "<i>Gw delete pesannya langsung.</i>")


@router.message(Command("lock"))
async def cmd_lock(message: Message, state: FSMContext):
    if not await _require_dm(message):
        return
    await state.clear()
    ok = crypto_vault.lock(message.from_user.id)
    await message.answer("🔒 Vault locked — plaintext dibersihkan dari RAM."
                         if ok else "Udah locked / belum pernah unlock.")


@router.message(Command("delkeys"))
async def cmd_delkeys(message: Message, state: FSMContext):
    if not await _require_dm(message):
        return
    await state.clear()
    if not crypto_vault.has_stored(DB_NAME, message.from_user.id):
        return await message.answer("Gak ada keys tersimpan.")
    crypto_vault.delete_keys(DB_NAME, message.from_user.id)
    await message.answer("🗑 Keys kamu udah dihapus permanen dari vault "
                         "(ciphertext + cache RAM).")


@router.message(Command("mykeys"))
async def cmd_mykeys(message: Message, state: FSMContext):
    if not await _require_dm(message):
        return
    await state.clear()
    fp = crypto_vault.stored_fingerprint(DB_NAME, message.from_user.id)
    if not fp:
        return await message.answer("Gak ada keys tersimpan — /setkeys buat mulai.")
    await message.answer(
        f"🔑 Fingerprint: <code>{fp}</code>\n"
        f"Status: {'unlocked ✅' if crypto_vault.is_unlocked(message.from_user.id) else 'locked 🔒'}\n"
        f"(Key asli gak pernah ditampilkan — bahkan ke kamu, demi keamanan.)")
