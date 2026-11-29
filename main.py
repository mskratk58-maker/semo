
import asyncio
import logging
import os
import re
import wave

import lameenc

from collections import defaultdict
from io import BytesIO

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatType
from aiogram.types import (
    BusinessConnection,
    Message,
    CallbackQuery,
    BufferedInputFile,
)
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from simo.ai import (
    answer_student,
    answer_student_with_media,
    generate_speech,
    make_memory_summary,
)
from simo.database import Database
from simo.knowledge import (
    search_knowledge, format_context, is_plant_overview_query, get_plant_overview,
    detect_subject_overview, get_subject_overview,
)
from simo.keyboards import (
    voice_selection_keyboard, voice_gender_keyboard,
    response_selection_keyboard, settings_keyboard,
    VOICE_OPTIONS, GENDER_OPTIONS, RESPONSE_OPTIONS,
)


LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

log = logging.getLogger("simo.business")

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

if not BOT_TOKEN:
    raise RuntimeError("Missing TELEGRAM_BOT_TOKEN")

if not DATABASE_URL:
    raise RuntimeError("Missing DATABASE_URL")

if not GEMINI_API_KEY:
    raise RuntimeError("Missing GEMINI_API_KEY")


TELEGRAM_TEXT_LIMIT = 3900
MEMORY_CHECKPOINT_MESSAGES = 12
MAX_MEDIA_SIZE = 15 * 1024 * 1024

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
db = Database(DATABASE_URL)

student_locks = defaultdict(asyncio.Lock)

# Keep background voice tasks strongly referenced until they finish.
VOICE_TASKS = set()


def schedule_business_voice(message, reply_text, preferred_voice="calm", voice_gender="male"):
    log.info(
        "Scheduling voice reply for student=%s message_id=%s has_business_connection=%s",
        getattr(getattr(message, "chat", None), "id", "unknown"),
        getattr(message, "message_id", "unknown"),
        bool(getattr(message, "business_connection_id", None)),
    )
    task = asyncio.create_task(
        send_business_voice(message, reply_text, preferred_voice, voice_gender)
    )
    VOICE_TASKS.add(task)

    def _finish(done_task):
        VOICE_TASKS.discard(done_task)
        if done_task.cancelled():
            log.warning("Background voice task was cancelled for student=%s", message.chat.id)
        elif done_task.exception():
            log.error(
                "Background voice task crashed for student=%s",
                message.chat.id,
                exc_info=(type(done_task.exception()), done_task.exception(), done_task.exception().__traceback__),
            )

    task.add_done_callback(_finish)
    return task


def clean_text(value: str | None) -> str:
    return (value or "").strip()


def is_greeting(text: str) -> bool:
    value = re.sub(r"[!.؟?،,]+$", "", text.lower().strip())

    greetings = (
        "السلام عليكم", "سلام عليكم", "السلام",
        "صباح الخير", "مساء الخير",
        "hello", "hi", "hey",
        "good morning", "good evening",
        "عامل ايه", "عامل إيه",
        "ازيك", "إزيك", "أخبارك", "اخبارك",
        "ايه الاخبار", "إيه الأخبار", "الدنيا ايه", "how are you",
    )

    return any(
        value == item or value.startswith(item + " ")
        for item in greetings
    )


def asks_for_quiz(text: str) -> bool:
    value = text.lower()

    phrases = (
        "اعملي اسئلة", "اعمللي اسئلة",
        "عاوز اسئلة", "عايز اسئلة",
        "اختبرني", "quiz me",
        "make me a quiz", "practice questions",
    )

    return any(item in value for item in phrases)


def is_course_question(text: str) -> bool:
    """Return True when a message should be answered only from course sources."""
    value = (text or "").lower().strip()
    if not value:
        return False

    markers = (
        # Arabic study/exam language
        "اشرح", "شرح", "عرف", "عرّف", "ما هو", "ما هي", "ايه هو", "ايه هي",
        "قارن", "قارن بين", "علل", "اذكر", "عدد", "اكتب", "حل", "احسب",
        "اختار", "اختر", "صح ولا غلط", "صح ام خطا", "فسر", "وضح", "ليه",
        "ازاي بيحصل", "ما المقصود", "المقصود ب", "السؤال ده", "المحاضرة",
        "السكشن", "المنهج", "المادة", "الفصل", "الدرس", "الامتحان",
        # Common pharmacy/course vocabulary
        "pharmacy", "pharmacognosy", "pharmacology", "pharmaceutics",
        "microbiology", "physiology", "biochemistry", "organic chemistry",
        "analytical chemistry", "medicinal chemistry", "hematology", "blood",
        "emulsion", "prescription", "dose", "drug", "medicine", "compound",
        "reaction", "equation", "melting point", "solubility", "osmosis",
        "hemoglobin", "haemoglobin", "esr", "blood pressure", "culture media",
        "gram stain", "alkaloid", "glycoside", "volatile oil", "tannins",
        "quiz", "mcq", "true or false", "compare", "define", "explain",
        "calculate", "give reason", "what is", "what are", "how does",
    )
    if any(term in value for term in markers):
        return True

    # Questions containing scientific-looking Latin terms are likely course questions.
    words = re.findall(r"[a-zA-Z]{5,}", value)
    science_suffixes = ("ology", "emia", "osis", "itis", "ase", "ide", "ate", "ine")
    return any(word.endswith(science_suffixes) for word in words)


def study_struggle(text: str) -> bool:
    value = text.lower()

    phrases = (
        "مش عارف اذاكر", "مش عارف أذاكر",
        "مش قادر اذاكر", "مش قادر أذاكر",
        "مش عارف ابدأ", "مش عارف أبدأ",
        "مش قادر ابدأ", "مش قادر أبدأ",
        "مش متحمس", "زهقان من المذاكرة",
        "متراكم عليا", "مش عارف أنظم وقتي",
        "i can't study", "i cannot study",
        "i can't focus", "i cannot focus",
        "i feel unmotivated", "i am behind",
    )

    return any(item in value for item in phrases)


def choose_language(text: str) -> str | None:
    value = text.lower().strip()

    if value in {
        "عربي", "العربي", "بالعربي",
        "arabic", "ar", "العربية",
    }:
        return "ar"

    if value in {
        "english", "انجليزي", "إنجليزي",
        "بالانجليزي", "بالإنجليزي", "en",
    }:
        return "en"

    return None


def wav_to_mp3(wav_bytes: bytes) -> bytes:
    """
    Convert Gemini WAV audio to MP3 for Telegram voice messages.
    """

    with wave.open(BytesIO(wav_bytes), "rb") as wav_file:
        channels = wav_file.getnchannels()
        sample_width = wav_file.getsampwidth()
        sample_rate = wav_file.getframerate()
        pcm_data = wav_file.readframes(wav_file.getnframes())

    if sample_width != 2:
        raise ValueError(
            f"Unsupported WAV sample width: {sample_width}"
        )

    if channels not in (1, 2):
        raise ValueError(
            f"Unsupported WAV channel count: {channels}"
        )

    encoder = lameenc.Encoder()
    encoder.set_bit_rate(128)
    encoder.set_in_sample_rate(sample_rate)
    encoder.set_channels(channels)
    encoder.set_quality(2)

    mp3_data = encoder.encode(pcm_data)
    mp3_data += encoder.flush()

    if not mp3_data:
        raise RuntimeError("MP3 conversion returned empty data")

    return mp3_data


async def send_business_text(
    message: Message,
    text: str,
    reply_markup=None,
):
    connection_id = message.business_connection_id

    if not connection_id:
        log.warning(
            "Business message %s has no connection id",
            message.message_id,
        )
        return

    chunks = [
        text[i:i + TELEGRAM_TEXT_LIMIT]
        for i in range(0, len(text), TELEGRAM_TEXT_LIMIT)
    ] or [" "]

    for index, chunk in enumerate(chunks):
        await bot.send_message(
            chat_id=message.chat.id,
            text=chunk,
            business_connection_id=connection_id,
            parse_mode=None,
            link_preview_options={"is_disabled": True},
            reply_markup=reply_markup if index == 0 else None,
        )


async def send_business_voice(
    message: Message,
    reply_text: str,
    preferred_voice: str = "calm",
    voice_gender: str = "male",
):
    """
    Generate and send a voice reply.
    Voice errors do not affect the text reply.
    """

    connection_id = message.business_connection_id

    log.info(
        "Voice task started for student=%s message_id=%s connection_present=%s text_chars=%s",
        message.chat.id,
        message.message_id,
        bool(connection_id),
        len(reply_text or ""),
    )
    if not connection_id:
        log.error(
            "Voice task stopped: missing business_connection_id for student=%s message_id=%s",
            message.chat.id,
            message.message_id,
        )
        return

    try:
        log.info("Starting Gemini TTS for student=%s", message.chat.id)
        wav_bytes = await generate_speech(
            reply_text,
            preferred_voice=preferred_voice,
            voice_gender=voice_gender,
        )

        log.info(
            "Gemini TTS succeeded for student=%s wav_bytes=%s",
            message.chat.id,
            len(wav_bytes),
        )
        mp3_bytes = await asyncio.to_thread(
            wav_to_mp3,
            wav_bytes,
        )
        log.info(
            "Voice conversion succeeded for student=%s mp3_bytes=%s",
            message.chat.id,
            len(mp3_bytes),
        )

        voice_file = BufferedInputFile(
            mp3_bytes,
            filename="simo_reply.mp3",
        )

        log.info("Sending Telegram voice for student=%s", message.chat.id)
        await bot.send_voice(
            chat_id=message.chat.id,
            voice=voice_file,
            business_connection_id=connection_id,
        )

        log.info(
            "Voice reply sent successfully to student=%s",
            message.chat.id,
        )

    except Exception:
        log.exception(
            "Voice generation or sending failed for student=%s",
            message.chat.id,
        )


async def maybe_send_voice_for_student(message, reply_text, student, force_voice=False, force_text=False):
    # SIMO now always sends a voice version of every conversational reply,
    # regardless of the old saved text/voice preference.
    schedule_business_voice(
        message,
        reply_text,
        student.get("preferred_voice", "calm"),
        student.get("preferred_voice_gender", "male"),
    )


async def send_welcome(message: Message):
    welcome_text = (
        "وعليكم السلام ورحمة الله وبركاته ❤️\n\n"
        "أنا سيمو، المساعد الذكي لطلاب الصيدلة 💊\n"
        "أقدر أشرحلك المحاضرات، أحلل الصور والأسئلة، "
        "وأساعدك في قراءة ملفات PDF والتسجيلات الصوتية.\n\n"
        "ابعت سؤالك أو الملف اللي محتاج تفهمه."
    )
    await send_business_text(message, welcome_text)
    schedule_business_voice(message, welcome_text)


async def send_voice_menu(message: Message):
    menu_text = "إعدادات سيمو 🎧\nاختار نوع الصوت وأسلوبه.\nاكتب /settings لعرض الإعدادات في أي وقت."
    await send_business_text(message, menu_text, reply_markup=settings_keyboard())
    schedule_business_voice(message, menu_text)


async def send_response_mode_menu(message: Message):
    await send_business_text(
        message,
        "تحب أرد عليك بإيه؟ 📝🎧\nاختار كتابة أو ريكورد. وتقدر تغيّر اختيارك في أي وقت.",
        reply_markup=response_selection_keyboard(),
    )


async def maybe_update_memory(student_id: int, student: dict):
    count = await db.messages_after_memory_checkpoint(student_id)

    if count < MEMORY_CHECKPOINT_MESSAGES:
        return

    recent = await db.get_recent_messages(student_id, 24)

    try:
        summary = await make_memory_summary(
            student.get("memory_summary", ""),
            recent,
        )

        await db.update_memory(student_id, summary)

        log.info(
            "Updated student memory for student_id=%s",
            student_id,
        )

    except Exception:
        log.exception(
            "Memory summary update failed for student_id=%s",
            student_id,
        )


async def download_telegram_file(
    file_id: str,
    file_size: int | None,
):
    if file_size and file_size > MAX_MEDIA_SIZE:
        raise ValueError("MEDIA_TOO_LARGE")

    telegram_file = await bot.get_file(file_id)

    if not telegram_file.file_path:
        raise ValueError("FILE_PATH_MISSING")

    buffer = BytesIO()

    await bot.download_file(
        telegram_file.file_path,
        destination=buffer,
        timeout=60,
    )

    data = buffer.getvalue()

    if not data:
        raise ValueError("EMPTY_FILE")

    if len(data) > MAX_MEDIA_SIZE:
        raise ValueError("MEDIA_TOO_LARGE")

    return data


async def get_message_media(message: Message):
    """
    Supported: photo, image document, voice, audio and PDF.
    """

    if message.photo:
        photo = message.photo[-1]

        data = await download_telegram_file(
            photo.file_id,
            photo.file_size,
        )

        return data, "image/jpeg", "image", "[صورة مرفقة]"

    if message.voice:
        voice = message.voice

        data = await download_telegram_file(
            voice.file_id,
            voice.file_size,
        )

        return data, "audio/ogg", "audio", "[رسالة صوتية]"

    if message.audio:
        audio = message.audio
        mime = audio.mime_type or "audio/mpeg"

        if not mime.startswith("audio/"):
            raise ValueError("UNSUPPORTED_AUDIO")

        data = await download_telegram_file(
            audio.file_id,
            audio.file_size,
        )

        return data, mime, "audio", "[ملف صوتي]"

    if message.document:
        document = message.document
        mime = (document.mime_type or "").lower()

        if mime == "application/pdf":
            data = await download_telegram_file(
                document.file_id,
                document.file_size,
            )

            return data, "application/pdf", "pdf", "[ملف PDF]"

        if mime.startswith("image/"):
            if mime not in {
                "image/jpeg",
                "image/png",
                "image/webp",
            }:
                raise ValueError("UNSUPPORTED_IMAGE")

            data = await download_telegram_file(
                document.file_id,
                document.file_size,
            )

            return data, mime, "image", "[صورة مرفقة]"

        if mime.startswith("audio/"):
            data = await download_telegram_file(
                document.file_id,
                document.file_size,
            )

            return data, mime, "audio", "[ملف صوتي]"

        raise ValueError("UNSUPPORTED_DOCUMENT")

    return None


@dp.business_connection()
async def on_business_connection(
    connection: BusinessConnection,
):
    rights = connection.rights

    can_reply = (
        bool(getattr(rights, "can_reply", False))
        if rights
        else bool(getattr(connection, "can_reply", False))
    )

    await db.save_business_connection(
        connection_id=connection.id,
        owner_user_id=connection.user.id,
        is_enabled=connection.is_enabled,
        can_reply=can_reply,
    )

    log.info(
        "Business connection updated: enabled=%s can_reply=%s",
        connection.is_enabled,
        can_reply,
    )


@dp.callback_query(F.data.startswith("simo_mode:"))
async def on_response_mode_selection(callback: CallbackQuery):
    message = callback.message
    if not isinstance(message, Message) or not message.business_connection_id:
        await callback.answer("الاتصال غير متاح.", show_alert=True)
        return
    if callback.from_user.id != message.chat.id:
        await callback.answer("الاختيار غير متاح لهذا الحساب.", show_alert=True)
        return
    mode = callback.data.split(":", 1)[1]
    if mode not in RESPONSE_OPTIONS:
        await callback.answer("اختيار غير صحيح.", show_alert=True)
        return
    await db.ensure_student(callback.from_user.id, callback.from_user.first_name or "", callback.from_user.username or "")
    await db.set_preferred_response_mode(callback.from_user.id, mode)
    await callback.answer("تم حفظ طريقة الرد ❤️")
    await bot.send_message(
        chat_id=message.chat.id,
        text="تحب صوت سيمو يكون ولد ولا بنت؟",
        business_connection_id=message.business_connection_id,
        reply_markup=voice_gender_keyboard(),
    )


@dp.callback_query(F.data.startswith("simo_gender:"))
async def on_gender_selection(callback: CallbackQuery):
    message = callback.message
    if not isinstance(message, Message) or not message.business_connection_id or callback.from_user.id != message.chat.id:
        await callback.answer("الاختيار غير متاح.", show_alert=True)
        return
    gender = callback.data.split(":", 1)[1]
    if gender not in GENDER_OPTIONS:
        await callback.answer("اختيار غير صحيح.", show_alert=True)
        return
    await db.ensure_student(callback.from_user.id, callback.from_user.first_name or "", callback.from_user.username or "")
    await db.set_preferred_voice_gender(callback.from_user.id, gender)
    await callback.answer("تم حفظ نوع الصوت ❤️")
    await bot.send_message(
        chat_id=message.chat.id,
        text="تحب أسلوب الصوت يكون هادئ ولا حماسي؟",
        business_connection_id=message.business_connection_id,
        reply_markup=voice_selection_keyboard(),
    )


@dp.callback_query(F.data.startswith("simo_settings:"))
async def on_settings_menu(callback: CallbackQuery):
    message = callback.message
    if not isinstance(message, Message) or not message.business_connection_id or callback.from_user.id != message.chat.id:
        await callback.answer("الاختيار غير متاح.", show_alert=True)
        return
    setting = callback.data.split(":", 1)[1]
    await callback.answer()
    if setting == "mode":
        text, markup = "اختار طريقة الرد:", response_selection_keyboard()
    elif setting == "gender":
        text, markup = "اختار صوت ولد أو بنت:", voice_gender_keyboard()
    elif setting == "voice":
        text, markup = "اختار أسلوب الصوت:", voice_selection_keyboard()
    else:
        return
    await bot.send_message(chat_id=message.chat.id, text=text,
                           business_connection_id=message.business_connection_id,
                           reply_markup=markup)


@dp.callback_query(F.data.startswith("simo_voice:"))
async def on_voice_selection(callback: CallbackQuery):
    message = callback.message

    if not isinstance(message, Message):
        await callback.answer(
            "تعذر تنفيذ الاختيار.",
            show_alert=True,
        )
        return

    connection_id = message.business_connection_id

    if not connection_id:
        await callback.answer(
            "الاتصال غير متاح.",
            show_alert=True,
        )
        return

    if callback.from_user.id != message.chat.id:
        await callback.answer(
            "الاختيار غير متاح لهذا الحساب.",
            show_alert=True,
        )
        return

    connection = await db.get_business_connection(connection_id)

    if connection and (
        not connection["is_enabled"]
        or not connection["can_reply"]
    ):
        await callback.answer(
            "اتصال البزنس غير مفعّل.",
            show_alert=True,
        )
        return

    voice = callback.data.split(":", 1)[1]

    if voice not in VOICE_OPTIONS:
        await callback.answer(
            "اختيار غير صحيح.",
            show_alert=True,
        )
        return

    await db.ensure_student(
        callback.from_user.id,
        callback.from_user.first_name or "",
        callback.from_user.username or "",
    )

    await db.set_preferred_voice(
        callback.from_user.id,
        voice,
    )

    await callback.answer("تم حفظ اختيارك ❤️")

    try:
        await bot.send_message(
            chat_id=message.chat.id,
            text="تم حفظ اختيارك بنجاح ❤️\nاختيارك محفوظ لحسابك.",
            business_connection_id=connection_id,
        )

    except Exception:
        log.exception(
            "Could not send voice selection confirmation"
        )


@dp.business_message(F.chat.type == ChatType.PRIVATE)
async def on_business_message(message: Message):
    sender = message.from_user
    connection_id = message.business_connection_id

    if not sender or sender.is_bot or not connection_id:
        return

    if sender.id != message.chat.id:
        return

    if message.sender_business_bot is not None:
        return

    connection_state = await db.get_business_connection(
        connection_id
    )

    if connection_state and (
        not connection_state["is_enabled"]
        or not connection_state["can_reply"]
    ):
        log.warning(
            "Business connection is disabled or lacks can_reply"
        )
        return

    student_id = sender.id

    async with student_locks[student_id]:
        try:
            await db.ensure_student(
                student_id,
                sender.first_name or "",
                sender.username or "",
            )

            body = clean_text(
                message.text or message.caption
            )

            # Commands
            if body:
                command = body.split(maxsplit=1)[0].lower()

                if command == "/forget_me":
                    await db.delete_student(student_id)

                    forget_reply = "تم حذف ملف الذاكرة وسجل المحادثات المحفوظ الخاص بيك من قاعدة بيانات سيمو. ❤️"
                    await send_business_text(message, forget_reply)
                    schedule_business_voice(message, forget_reply)
                    return

                if command in {"/help", "/start"}:
                    await send_welcome(message)
                    return

                if command in {"/voice", "/settings"}:
                    await send_voice_menu(message)
                    return

                if body.startswith("/voice "):
                    await send_voice_menu(message)
                    return

            # Detect and download media
            try:
                media = await get_message_media(message)

            except ValueError as error:
                reason = str(error)

                messages = {
                    "MEDIA_TOO_LARGE": "حجم الملف كبير. الحد الأقصى حاليًا 15 ميجابايت.",
                    "UNSUPPORTED_DOCUMENT": "نوع الملف ده غير مدعوم حاليًا. ابعت صورة أو ملف PDF أو صوت.",
                    "UNSUPPORTED_IMAGE": "صيغة الصورة دي غير مدعومة. استخدم JPG أو PNG أو WEBP.",
                    "UNSUPPORTED_AUDIO": "صيغة الملف الصوتي غير مدعومة.",
                    "EMPTY_FILE": "الملف وصل فارغًا. ابعته مرة تانية.",
                    "FILE_PATH_MISSING": "تعذر الوصول إلى الملف. حاول إرساله مرة أخرى.",
                }

                error_reply = messages.get(
                    reason,
                    "حصلت مشكلة أثناء قراءة الملف.",
                )
                await send_business_text(message, error_reply)
                schedule_business_voice(message, error_reply)
                return

            if not body and not media:
                await send_business_text(
                    message,
                    "وصلتني رسالتك يا دكتور ❤️\n"
                    "ابعتلي سؤال مكتوب أو صورة أو تسجيل صوتي أو ملف PDF.",
                )
                return

            history_label = body

            if media:
                _, _, _, media_label = media

                history_label = (
                    (body + "\n" if body else "")
                    + media_label
                )

            inserted = await db.add_message(
                student_id,
                "user",
                history_label,
                telegram_message_id=message.message_id,
                business_connection_id=connection_id,
            )

            if not inserted:
                log.info(
                    "Skipped duplicate message chat=%s message=%s",
                    student_id,
                    message.message_id,
                )
                return

            student = await db.get_student(student_id)

            if not student:
                return

            # Voice is the default delivery for every student; do not ask for text/voice mode.

            state = student["conversation_state"]

            # A one-message request overrides the saved reply mode only for this reply.
            lower_body = (body or "").lower()
            force_voice = any(term in lower_body for term in (
                "اشرحلي ريكورد", "اشرح ريكورد", "اشرح في ريكورد", "اشرح ف ريك",
                "عاوز ريكورد", "عايز ريكورد", "ابعت ريكورد", "رد بصوت",
                "بالصوت", "voice reply", "send voice",
            ))
            force_text = any(term in lower_body for term in (
                "اشرح كتابة", "عاوز كتابة", "عايز كتابة", "رد كتابة",
                "من غير صوت", "بدون صوت", "text reply", "no voice",
            ))

            if body and is_greeting(body) and not media:
                await db.set_state(student_id, "idle")

                greeting_text = body.lower().strip()
                if any(term in greeting_text for term in (
                    "عامل ايه", "عامل إيه", "ازيك", "إزيك",
                    "أخبارك", "اخبارك", "ايه الاخبار", "إيه الأخبار",
                    "الدنيا ايه", "how are you",
                )):
                    reply = "الحمد لله تمام يا دكتور ❤️ إنت عامل إيه؟"
                elif greeting_text.startswith(("hello", "hi", "hey")):
                    reply = "Hey! I'm doing well 😊 How can I help you today?"
                elif "صباح الخير" in greeting_text:
                    reply = "صباح النور يا دكتور ❤️"
                elif "مساء الخير" in greeting_text:
                    reply = "مساء النور يا دكتور ❤️"
                else:
                    reply = "وعليكم السلام ورحمة الله وبركاته ❤️"

                await send_business_text(message, reply)

                await db.add_message(
                    student_id,
                    "assistant",
                    reply,
                )

                await maybe_send_voice_for_student(message, reply, student, force_voice, force_text)
                return

            if body and state == "choosing_language":
                selected = choose_language(body)

                if selected:
                    await db.set_language(
                        student_id,
                        selected,
                    )

                    reply = (
                        "تمام، ابعت سؤالك وأنا هشرحهولك خطوة بخطوة 💊"
                        if selected == "ar"
                        else "Great. Send your question and I’ll explain it step by step. 💊"
                    )

                    await send_business_text(message, reply)

                    await db.add_message(
                        student_id,
                        "assistant",
                        reply,
                    )

                    await maybe_send_voice_for_student(message, reply, student, force_voice, force_text)
                    return

                await db.set_state(
                    student_id,
                    "asking_question",
                )

                state = "asking_question"

            if body and study_struggle(body) and not media:
                await db.set_state(
                    student_id,
                    "study_reason",
                )

                reply = (
                    "إيه يا دكتور، مالك؟ ❤️ خلينا نفهم السبب.\n"
                    "إيه أكتر حاجة معطلاك: مش فاهم المادة، "
                    "التراكم، التشتت، ولا تنظيم الوقت؟"
                )

                await send_business_text(message, reply)

                await db.add_message(
                    student_id,
                    "assistant",
                    reply,
                )

                await maybe_send_voice_for_student(message, reply, student, force_voice, force_text)
                return

            if body and asks_for_quiz(body) and not media:
                await db.set_state(
                    student_id,
                    "quiz_setup",
                )

                reply = (
                    "حاضر يا دكتور 📝 ابعت اسم المادة أو الموضوع، "
                    "وقولي تحب كام سؤال."
                )

                await send_business_text(message, reply)

                await db.add_message(
                    student_id,
                    "assistant",
                    reply,
                )

                await maybe_send_voice_for_student(message, reply, student, force_voice, force_text)
                return

            preferred = student.get(
                "preferred_language"
            ) or "auto"

            preferred_voice = student.get("preferred_voice", "calm")
            preferred_voice_gender = student.get("preferred_voice_gender", "male")
            mode = "normal"
            prompt = body

            # Remove delivery instructions from the actual question sent to Gemini.
            lower_body = (body or "").lower()
            if force_voice:
                prompt = re.sub(r"(?i)اشرحلي ريكورد|اشرح ريكورد|اشرح في ريكورد|اشرح ف ريك|عاوز ريكورد|عايز ريكورد|ابعت ريكورد|رد بصوت|بالصوت|voice reply|send voice", "", prompt).strip()
            elif force_text:
                prompt = re.sub(r"(?i)اشرح كتابة|عاوز كتابة|عايز كتابة|رد كتابة|من غير صوت|بدون صوت|text reply|no voice", "", prompt).strip()

            if state == "study_reason" and body and not media:
                mode = "study_coaching"

                prompt = (
                    "الطالب شرح سبب صعوبة المذاكرة كالتالي: "
                    + body
                    + ". ساعده بتعاطف ومن غير لوم، "
                    "واقترح خطوتين صغيرتين واقعيتين، "
                    "واسأله سؤال متابعة واحدًا فقط."
                )

                await db.set_state(student_id, "idle")

            elif state == "quiz_setup" and body and not media:
                mode = "quiz_setup"

                prompt = (
                    "جهّز للطالب اختبارًا تدريبيًا في الموضوع التالي: "
                    + body
                    + ". إذا لم يحدد عدد الأسئلة فابدأ بخمسة أسئلة اختيار من متعدد. "
                    "اعرض سؤالًا واحدًا في كل مرة."
                )

                await db.set_state(student_id, "idle")

            elif body and any(
                x in body.lower()
                for x in (
                    "مش فاهم",
                    "مش فاهمة",
                    "explain",
                    "اشرح",
                )
            ):
                mode = "explaining"

            history = await db.get_recent_messages(
                student_id,
                16,
            )

            history_for_ai = history[:-1]

            course_context = ""
            retrieved = []
            retrieval_failed = False
            course_question = bool(body and is_course_question(body) and mode not in {"study_coaching", "quiz_setup"})

            if body:
                try:
                    # Broad Arabic inventory questions need a corpus overview rather than
                    # exact English keyword matching against individual lecture chunks.
                    subject_overview = detect_subject_overview(body)
                    if subject_overview:
                        course_context = get_subject_overview(subject_overview)
                        log.info(
                            "Subject inventory intent detected subject=%s context_chars=%s",
                            subject_overview, len(course_context),
                        )
                    elif is_plant_overview_query(body):
                        course_context = get_plant_overview()
                        log.info("Plant overview intent detected; context_chars=%s", len(course_context))
                    else:
                        retrieved = search_knowledge(body, limit=7)
                        course_context = format_context(retrieved)
                    log.info(
                        "Lecture retrieval student=%s results=%s context_chars=%s course_question=%s",
                        student_id, len(retrieved), len(course_context), course_question,
                    )
                except Exception:
                    retrieval_failed = True
                    log.exception("Lecture retrieval failed")

            # A lexical retrieval miss is not proof that the lecture corpus lacks the answer.
            # Let SIMO answer carefully and distinguish lecture-backed facts from general knowledge.
            try:
                if media:
                    (
                        media_bytes,
                        mime_type,
                        media_kind,
                        _,
                    ) = media

                    reply = await answer_student_with_media(
                        user_text=prompt,
                        media_bytes=media_bytes,
                        mime_type=mime_type,
                        media_kind=media_kind,
                        memory=student.get(
                            "memory_summary",
                            "",
                        ),
                        history=history_for_ai,
                        preferred_language=preferred,
                        mode=mode,
                        course_context=course_context,
                    )

                else:
                    reply = await answer_student(
                        user_text=prompt,
                        memory=student.get(
                            "memory_summary",
                            "",
                        ),
                        history=history_for_ai,
                        preferred_language=preferred,
                        mode=mode,
                        course_context=course_context,
                    )

            except Exception:
                log.exception(
                    "AI response failed for student_id=%s",
                    student_id,
                )

                reply = (
                    "يا دكتور حصلت مشكلة مؤقتة وأنا بجهز الرد 😅 "
                    "جرّب تبعت سؤالك تاني بعد شوية."
                )

            # Send text first. Never lose the text if voice fails.
            await send_business_text(
                message,
                reply,
            )

            await db.add_message(
                student_id,
                "assistant",
                reply,
                business_connection_id=connection_id,
            )

            # Always send a voice version, while keeping the text reply available.
            # Voice generation runs in the background so it cannot delay the text.
            schedule_business_voice(
                message,
                reply,
                preferred_voice,
                preferred_voice_gender,
            )

            await maybe_update_memory(
                student_id,
                student,
            )

        except (
            TelegramForbiddenError,
            TelegramBadRequest,
        ):
            log.exception(
                "Telegram refused a Business reply. "
                "Check the connection and can_reply permission."
            )

        except Exception:
            log.exception(
                "Unhandled error while processing business message"
            )


async def main():
    await db.connect()

    me = await bot.get_me()

    log.info(
        "Starting SIMO Business AI as @%s",
        me.username,
    )

    log.info(
        "Polling Telegram Business updates and callback queries"
    )

    try:
        await dp.start_polling(
            bot,
            allowed_updates=[
                "business_connection",
                "business_message",
                "callback_query",
            ],
            close_bot_session=False,
        )

    finally:
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())