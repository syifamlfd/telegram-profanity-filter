"""Telegram group profanity filter bot."""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from telegram import ChatMember, Update
from telegram.constants import ChatType
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from filter_engine import ProfanityFilter

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
WORDS_FILE = BASE_DIR / "bad_words.txt"

load_dotenv(BASE_DIR / ".env")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WARN_USER = os.getenv("WARN_USER", "true").strip().lower() in {"1", "true", "yes", "on"}
WARN_DELETE_AFTER = int(os.getenv("WARN_DELETE_AFTER", "10"))
ADMIN_IDS: set[int] = {
    int(uid.strip())
    for uid in os.getenv("ADMIN_IDS", "").split(",")
    if uid.strip().isdigit()
}

profanity_filter = ProfanityFilter(WORDS_FILE)


async def is_user_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Check if the sender is a configured bot admin or a Telegram group admin."""
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat:
        return False

    if user.id in ADMIN_IDS:
        return True

    if chat.type in {ChatType.GROUP, ChatType.SUPERGROUP}:
        try:
            member = await context.bot.get_chat_member(chat.id, user.id)
            return member.status in {ChatMember.ADMINISTRATOR, ChatMember.OWNER}
        except TelegramError as exc:
            logger.warning("Gagal memeriksa status admin: %s", exc)
            return False

    return False


async def delete_message_later(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    message_id: int,
    delay: int,
) -> None:
    """Delete a bot warning message after a delay."""
    await asyncio.sleep(delay)
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
    except TelegramError:
        pass


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Respond to /start and /help."""
    if not update.effective_message:
        return
    await update.effective_message.reply_text(
        "Halo! Saya bot filter kata kasar untuk grup.\n\n"
        "Perintah admin:\n"
        "/addword <kata> - Tambah kata terlarang\n"
        "/delword <kata> - Hapus kata terlarang\n"
        "/listwords - Lihat jumlah kata terlarang\n"
        "/reload - Muat ulang daftar kata dari file\n\n"
        "Pastikan saya dijadikan Admin grup dengan izin Delete Messages, "
        "dan Group Privacy dimatikan di @BotFather."
    )


async def cmd_addword(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Add a word to the profanity list (admin only)."""
    message = update.effective_message
    if not message:
        return
    if not await is_user_admin(update, context):
        await message.reply_text("Perintah ini hanya untuk admin.")
        return

    word = " ".join(context.args).strip()
    if not word:
        await message.reply_text("Penggunaan: /addword <kata>")
        return

    if profanity_filter.add_word(word):
        await message.reply_text(f"Kata ditambahkan. Total kata terlarang: {len(profanity_filter.words)}")
    else:
        await message.reply_text("Kata tersebut sudah ada atau tidak valid.")


async def cmd_delword(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Remove a word from the profanity list (admin only)."""
    message = update.effective_message
    if not message:
        return
    if not await is_user_admin(update, context):
        await message.reply_text("Perintah ini hanya untuk admin.")
        return

    word = " ".join(context.args).strip()
    if not word:
        await message.reply_text("Penggunaan: /delword <kata>")
        return

    if profanity_filter.remove_word(word):
        await message.reply_text(f"Kata dihapus. Total kata terlarang: {len(profanity_filter.words)}")
    else:
        await message.reply_text("Kata tersebut tidak ditemukan di daftar.")


async def cmd_listwords(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the number of blocked words (and full list in private chat)."""
    message = update.effective_message
    chat = update.effective_chat
    if not message or not chat:
        return
    if not await is_user_admin(update, context):
        await message.reply_text("Perintah ini hanya untuk admin.")
        return

    if chat.type == ChatType.PRIVATE:
        words_preview = ", ".join(profanity_filter.words) if profanity_filter.words else "(kosong)"
        await message.reply_text(f"Total {len(profanity_filter.words)} kata:\n{words_preview}")
    else:
        await message.reply_text(
            f"Saat ini ada {len(profanity_filter.words)} kata terlarang aktif. "
            "Kirim /listwords lewat chat pribadi ke bot untuk melihat daftar lengkapnya."
        )


async def cmd_reload(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Reload bad_words.txt from disk (admin only)."""
    message = update.effective_message
    if not message:
        return
    if not await is_user_admin(update, context):
        await message.reply_text("Perintah ini hanya untuk admin.")
        return

    count = profanity_filter.reload()
    await message.reply_text(f"Daftar kata dimuat ulang ({count} kata aktif).")


async def check_group_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Check incoming or edited group messages for profanity and delete them."""
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if not message or not chat or chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
        return

    content = message.text or message.caption
    matched = profanity_filter.find_match(content)
    if not matched:
        return

    try:
        await message.delete()
        logger.info(
            "Menghapus pesan dari user_id=%s di chat_id=%s (cocok: %s)",
            user.id if user else "unknown",
            chat.id,
            matched,
        )
    except TelegramError as exc:
        logger.error(
            "Gagal menghapus pesan di chat_id=%s. Pastikan bot adalah Admin dengan izin Delete Messages: %s",
            chat.id,
            exc,
        )
        return

    if WARN_USER and user:
        mention = user.mention_html()
        try:
            warn_msg = await context.bot.send_message(
                chat_id=chat.id,
                text=f"⚠️ {mention}, mohon jaga bahasa di grup ini. Pesan Anda telah dihapus.",
                parse_mode="HTML",
            )
            if WARN_DELETE_AFTER > 0:
                asyncio.create_task(
                    delete_message_later(context, chat.id, warn_msg.message_id, WARN_DELETE_AFTER)
                )
        except TelegramError as exc:
            logger.warning("Gagal mengirim pesan peringatan: %s", exc)


def main() -> None:
    """Start the Telegram bot."""
    if not BOT_TOKEN or BOT_TOKEN == "your_telegram_bot_token_here":
        raise RuntimeError(
            "BOT_TOKEN belum diatur. Salin .env.example menjadi .env lalu isi BOT_TOKEN dari @BotFather."
        )

    logger.info("Memuat %d kata terlarang dari %s", len(profanity_filter.words), WORDS_FILE)

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("addword", cmd_addword))
    app.add_handler(CommandHandler("delword", cmd_delword))
    app.add_handler(CommandHandler("listwords", cmd_listwords))
    app.add_handler(CommandHandler("reload", cmd_reload))

    # Tangkap pesan baru maupun pesan yang diedit (teks dan caption media)
    group_filter = filters.ChatType.GROUPS & (filters.TEXT | filters.CAPTION) & ~filters.COMMAND
    app.add_handler(MessageHandler(group_filter, check_group_message))

    logger.info("Bot berjalan... Tekan Ctrl+C untuk berhenti.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
