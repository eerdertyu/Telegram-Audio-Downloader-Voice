import asyncio
import io
import logging
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, BufferedInputFile

router = Router(name="audio-downloader")
log = logging.getLogger("audio-downloader")
IDLE_SECONDS = max(1, int(os.getenv("BATCH_IDLE_SECONDS", "8")))
MAX_VOICE_BYTES = 20 * 1024 * 1024
CROSSFADE_SECONDS = 0.7


@dataclass
class ChatBatch:
    name: str = ""
    items: dict[int, tuple[asyncio.Task, int]] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    timer: asyncio.Task | None = None


batches: dict[int, ChatBatch] = {}


def get_batch(chat_id: int) -> ChatBatch:
    return batches.setdefault(chat_id, ChatBatch())


def safe_filename(value: str) -> str:
    value = re.sub(r"[^\w\- ]+", "", value, flags=re.UNICODE).strip()
    value = re.sub(r"\s+", " ", value)
    return value[:60].strip(" ._-") or "audio"


async def download_voice(bot, file_id: str) -> bytes:
    buffer = io.BytesIO()
    await bot.download(file_id, destination=buffer)
    return buffer.getvalue()


@router.message(Command("name"))
async def set_name(message: Message) -> None:
    batch = get_batch(message.chat.id)
    parts = (message.text or "").split(maxsplit=1)
    raw = parts[1].strip() if len(parts) > 1 else ""
    async with batch.lock:
        batch.name = safe_filename(raw) if raw else ""
        current_name = batch.name
    if current_name:
        await message.answer(
            f"Название установлено: «{current_name}».\n"
            f"Отдельные файлы: {current_name} 1.mp3, {current_name} 2.mp3, "
            f"{current_name} 3.mp3 и так далее.\n"
            f"Общий файл: {current_name} итог.mp3."
        )
    else:
        await message.answer(
            "Название сброшено. Файлы будут называться 1.mp3, 2.mp3 и далее, "
            "общий файл — итог.mp3."
        )


@router.message(Command("done"))
async def done(message: Message) -> None:
    await flush_batch(message.chat.id, message.bot, message)


@router.message(Command("cancel"))
async def cancel(message: Message) -> None:
    batch = get_batch(message.chat.id)
    async with batch.lock:
        if batch.timer and not batch.timer.done():
            batch.timer.cancel()
        batch.timer = None
        count = len(batch.items)
        tasks = [task for task, _duration in batch.items.values()]
        batch.items.clear()
    for task in tasks:
        if not task.done():
            task.cancel()
    await message.answer(
        f"Партия отменена. Удалено голосовых: {count}."
        if count else "Очередь пуста."
    )


@router.message(Command(commands=["audiohelp", "help"]))
async def audio_help(message: Message) -> None:
    await message.answer(
        "🎧 <b>Обработка голосовых в MP3</b>\n"
        "/name название — задать имя файлов. Например: /name Кефир\n"
        "Отдельные файлы: «Кефир 1.mp3», «Кефир 2.mp3» и далее; общий: «Кефир итог.mp3».\n"
        "/name — сбросить имя и вернуться к стандартным названиям\n"
        "/done — немедленно завершить партию и начать обработку\n"
        "/cancel — отменить текущую партию и удалить очередь\n"
        "/start — открыть главное меню\n"
        "/audiohelp или /help — показать эту справку\n"
        "\n"
        f"Отправляй голосовые подряд: через {IDLE_SECONDS} сек. тишины "
        "начнётся автоматическая обработка. Также можно отправить /done, "
        "не дожидаясь паузы. Бот пришлёт каждый voice отдельно в MP3, "
        "затем общий MP3 со склейкой-перекрытием 0,7 секунды и ZIP-архив.\n"
        "Кнопка «🎧 Голосовые / MP3» открывает режим голосовых, "
        "«⚙️ Тех. Поддержка» — ссылку на поддержку."
    )


@router.message(F.voice)
async def receive_voice(message: Message) -> None:
    voice = message.voice
    if voice.file_size and voice.file_size > MAX_VOICE_BYTES:
        await message.answer("Голосовое слишком большое: лимит 20 МБ.")
        return

    batch = get_batch(message.chat.id)
    download_task = asyncio.create_task(download_voice(message.bot, voice.file_id))
    async with batch.lock:
        batch.items[message.message_id] = (download_task, voice.duration or 0)
        count = len(batch.items)
        if batch.timer and not batch.timer.done():
            batch.timer.cancel()
        batch.timer = asyncio.create_task(delayed_flush(message.chat.id, message.bot))

    await message.answer(f"Принято: {count} голосовых в партии.")


async def delayed_flush(chat_id: int, bot) -> None:
    try:
        await asyncio.sleep(IDLE_SECONDS)
        await flush_batch(chat_id, bot)
    except asyncio.CancelledError:
        return


async def run_ffmpeg(*args: str) -> None:
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    if process.returncode != 0:
        raise RuntimeError(stderr.decode("utf-8", errors="replace")[:1000])


async def convert_to_mp3(source: bytes) -> bytes:
    with tempfile.TemporaryDirectory(prefix="voice-convert-") as directory:
        input_path = Path(directory) / "voice.ogg"
        output_path = Path(directory) / "audio.mp3"
        input_path.write_bytes(source)
        await run_ffmpeg(
            "-i", str(input_path), "-vn", "-codec:a", "libmp3lame",
            "-q:a", "2", str(output_path),
        )
        if not output_path.exists():
            raise RuntimeError("ffmpeg не создал MP3.")
        return output_path.read_bytes()


async def merge_mp3_with_crossfade(segments: list[bytes]) -> bytes:
    if not segments:
        raise ValueError("Нет аудиофайлов для объединения.")
    if len(segments) == 1:
        return segments[0]

    with tempfile.TemporaryDirectory(prefix="voice-merge-") as directory:
        paths = []
        for index, data in enumerate(segments):
            path = Path(directory) / f"part_{index:04d}.mp3"
            path.write_bytes(data)
            paths.append(path)

        inputs = []
        for path in paths:
            inputs.extend(["-i", str(path)])

        filters = []
        previous = "[0:a]"
        for index in range(1, len(paths)):
            output = f"[mix{index}]"
            filters.append(
                f"{previous}[{index}:a]acrossfade=d={CROSSFADE_SECONDS}:"
                f"c1=tri:c2=tri{output}"
            )
            previous = output

        output_path = Path(directory) / "итог.mp3"
        await run_ffmpeg(
            *inputs,
            "-filter_complex", ";".join(filters),
            "-map", previous,
            "-vn", "-codec:a", "libmp3lame", "-q:a", "2",
            str(output_path),
        )
        if not output_path.exists():
            raise RuntimeError("ffmpeg не создал объединённый MP3.")
        return output_path.read_bytes()


async def flush_batch(chat_id: int, bot, reply_to: Message | None = None) -> None:
    batch = get_batch(chat_id)
    async with batch.lock:
        if not batch.items:
            if reply_to:
                await reply_to.answer("Пока нет голосовых для обработки.")
            return

        items = sorted(batch.items.items(), key=lambda item: item[0])
        batch.items.clear()
        if batch.timer and batch.timer is not asyncio.current_task() and not batch.timer.done():
            batch.timer.cancel()
        batch.timer = None
        name = batch.name

    archive_files: list[tuple[str, bytes]] = []
    successful_audio: list[bytes] = []
    failed = 0
    await bot.send_message(chat_id, f"Конвертирую {len(items)} голосовых в MP3…")

    for index, (_, (download_task, _duration)) in enumerate(items, start=1):
        filename = f"{name} {index}.mp3" if name else f"{index}.mp3"
        try:
            source = await download_task
            data = await convert_to_mp3(source)
            await bot.send_document(
                chat_id,
                BufferedInputFile(data, filename=filename),
                caption=filename,
            )
            archive_files.append((filename, data))
            successful_audio.append(data)
            await asyncio.sleep(0.15)
        except asyncio.CancelledError:
            raise
        except Exception:
            failed += 1
            log.exception("Audio conversion/delivery failed for chat %s item %s", chat_id, index)

    if successful_audio:
        try:
            merged_data = await merge_mp3_with_crossfade(successful_audio)
            merged_filename = f"{name} итог.mp3" if name else "итог.mp3"
            await bot.send_audio(
                chat_id,
                BufferedInputFile(merged_data, filename=merged_filename),
                title=f"{name} итог" if name else "итог",
                performer="",
                caption="Итоговая запись",
            )
        except Exception:
            log.exception("Could not merge/send final audio for chat %s", chat_id)
            await bot.send_message(
                chat_id,
                "⚠️ Не удалось создать или отправить общий MP3. "
                "Отдельные файлы и ZIP будут отправлены, если они доступны.",
            )

    if archive_files:
        archive_buffer = io.BytesIO()
        with zipfile.ZipFile(
            archive_buffer, mode="w", compression=zipfile.ZIP_DEFLATED
        ) as archive:
            for filename, data in archive_files:
                archive.writestr(filename, data)
        archive_name = f"{name or 'аудиосообщения'}.zip"
        await bot.send_document(
            chat_id,
            BufferedInputFile(archive_buffer.getvalue(), filename=archive_name),
            caption=f"Архив партии: {len(archive_files)} MP3.",
        )

    await bot.send_message(
        chat_id,
        f"Готово: отправлено отдельных MP3: {len(archive_files)}."
        + (f" Ошибок: {failed}." if failed else ""),
    )
