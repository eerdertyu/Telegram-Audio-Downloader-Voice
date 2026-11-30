import asyncio
import html
import os

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)

from audio_downloader import router as audio_router

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is required")

bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher()
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


class RefillState(StatesGroup):
    waiting_post = State()


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🎧 Голосовые / MP3", callback_data="audio_mode"),
                InlineKeyboardButton(text="⚙️ Тех. Поддержка", url="https://t.me/Razrabik217"),
            ],
        ],
    )


@dp.message(Command("start"))
async def start(message: Message, state: FSMContext) -> None:
    await state.clear()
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
        "/audiohelp — подробная справка",
        reply_markup=main_menu(),
    )


@dp.callback_query(F.data == "audio_mode")
async def audio_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    if callback.message is None:
        return
    await callback.message.answer(
        "🎧 <b>Режим обработки голосовых</b>\n\n"
        "Просто отправляй голосовые одно за другим. "
        "Когда закончишь, подожди автоматическую обработку "
        "или отправь /done.",
        reply_markup=main_menu(),
    )


@dp.message(F.text == "🎧 Голосовые / MP3")
async def legacy_audio_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "🎧 <b>Режим обработки голосовых</b>\\n\\n"
        "Просто отправляй голосовые одно за другим. "
        "Когда закончишь, подожди автоматическую обработку "
        "или отправь /done."
    )


async def begin_refill(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(RefillState.waiting_post)
    await message.answer(
        "Отправь сообщение или медиафайл для обработки. "
        "Для выхода отправь /start."
    )


@dp.message(Command("refil"))
async def refill_command(message: Message, state: FSMContext) -> None:
    await begin_refill(message, state)


@dp.message(F.text == "♻️ Refill")
async def refill_button(message: Message, state: FSMContext) -> None:
    await begin_refill(message, state)


@dp.message(RefillState.waiting_post)
async def refill_post(message: Message, state: FSMContext) -> None:
    footer = '<a href="https://t.me/wzhgame"><b>WZH | Игровые новости</b></a>'
    try:
        if message.text:
            body = message.html_text or html.escape(message.text)
            await message.bot.send_message(
                chat_id=message.chat.id,
                text=f"{body}\n\n{footer}",
                link_preview_options=NO_PREVIEW,
            )
        elif message.caption is not None and (
            message.photo or message.video or message.document
            or message.audio or message.animation
        ):
            caption = f"{html.escape(message.caption)}\n\n{footer}"
            if len(caption) <= 1024:
                await message.copy_to(
                    chat_id=message.chat.id,
                    caption=caption,
                    parse_mode="HTML",
                )
            else:
                await message.copy_to(chat_id=message.chat.id)
                await message.bot.send_message(message.chat.id, footer)
        elif message.photo or message.video or message.document or message.audio or message.animation:
            await message.copy_to(
                chat_id=message.chat.id,
                caption=footer,
                parse_mode="HTML",
            )
        else:
            await message.copy_to(chat_id=message.chat.id)
            await message.bot.send_message(message.chat.id, footer)
        await state.clear()
    except Exception as exc:
        await message.answer(
            f"Не удалось обработать сообщение: {html.escape(str(exc)[:300])}"
        )


async def main() -> None:
    dp.include_router(audio_router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
