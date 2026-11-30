import asyncio
import html
import os

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command
from aiogram.types import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LinkPreviewOptions,
    Message,
    ReplyKeyboardMarkup,
)

from audio_downloader import router as audio_router

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is required")

bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher()
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[
            KeyboardButton(text="🎧 Голосовые / MP3"),
            KeyboardButton(text="⚙️ Тех. Поддержка"),
        ]],
        resize_keyboard=True,
        is_persistent=True,
    )


def support_link() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="Открыть техподдержку",
            url="https://t.me/Razrabik217",
        )
    ]])


@dp.message(Command("start"))
async def start(message: Message) -> None:
    await message.answer(
        "👋 <b>Привет! Я аудиобот.</b>\n\n"
        "Отправляй мне голосовые сообщения подряд. "
        "После паузы я отправлю каждое отдельно в MP3, "
        "затем соберу общий файл с плавным наложением записей "
        "и пришлю ZIP-архив.\n\n"
        "<b>Команды:</b>\n"
        "/name название — задать имя файлов (например, /name Кефир)\n"
        "Пример: Кефир 1.mp3, Кефир 2.mp3 и далее; общий файл — Кефир итог.mp3.\n"
        "/name — сбросить имя\n"
        "/done — завершить партию сейчас\n"
        "/cancel — отменить текущую партию\n"
        "/audiohelp или /help — подробная справка и все команды\n"
        reply_markup=main_menu(),
    )


@dp.message(F.text == "🎧 Голосовые / MP3")
async def audio_menu(message: Message) -> None:
    await state.clear()
    await message.answer(
        "🎧 <b>Режим обработки голосовых</b>\\n\\n"
        "Просто отправляй голосовые одно за другим. "
        "Когда закончишь, подожди автоматическую обработку "
        "или отправь /done.",
        reply_markup=main_menu(),
    )


@dp.message(F.text == "⚙️ Тех. Поддержка")
async def support_menu(message: Message) -> None:
    await message.answer(
        "Нажми кнопку ниже, чтобы открыть Telegram техподдержки:",
        reply_markup=support_link(),
    )


async def main() -> None:
    dp.include_router(audio_router)
    await bot.set_my_commands([
        BotCommand(command="start", description="Запустить бота и открыть меню"),
        BotCommand(command="name", description="Задать или сбросить имя MP3"),
        BotCommand(command="done", description="Завершить и обработать партию"),
        BotCommand(command="cancel", description="Отменить текущую партию"),
        BotCommand(command="audiohelp", description="Справка по аудиоботу"),
        BotCommand(command="help", description="Показать все команды"),
    ])
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
