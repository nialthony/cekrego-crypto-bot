# bot/utils/chat_action.py
"""Chat action aman: indikator typing/upload_photo tanpa risiko gagal.

Dipakai di command berat supaya user langsung lihat bot lagi kerja,
bukan layar diam. Kegagalan kirim action tidak boleh menggagalkan command.
"""


async def send_chat_action_safe(message, action: str = "typing") -> None:
    try:
        await message.bot.send_chat_action(message.chat.id, action)
    except Exception:
        pass
