import asyncio
import logging
import os
import re
from collections import defaultdict

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatType
from aiogram.types import BusinessConnection, Message
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from simo.ai import answer_student, make_memory_summary, expand_search_query
from simo.database import Database
from simo.knowledge import search_knowledge, format_context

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

# Telegram message text limit is 4096 characters. Leave room for safety.
TELEGRAM_TEXT_LIMIT = 3900
MEMORY_CHECKPOINT_MESSAGES = 12

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
db = Database(DATABASE_URL)
student_locks = defaultdict(asyncio.Lock)


def clean_text(value: str | None) -> str:
    return (value or "").strip()


def is_greeting(text: str) -> bool:
    value = re.sub(r"[!.؟?،,]+$", "", text.lower().strip())
    greetings = (
        "السلام عليكم", "سلام عليكم", "السلام", "صباح الخير", "مساء الخير",
        "hello", "hi", "hey", "good morning", "good evening", "عامل ايه", "عامل إيه", "ازيك", "إزيك", "how are you",
    )
    return any(value == item or value.startswith(item + " ") for item in greetings)


def asks_for_question(text: str) -> bool:
    value = text.lower()
    phrases = (
        "عاوز اسأل", "عايز اسأل", "عاوز أسأل", "عايز أسأل", "عندي سؤال",
        "محتاج اسأل", "محتاج أسأل", "عاوز سؤال", "i have a question",
        "i want to ask", "can i ask",
    )
    return any(item in value for item in phrases)


def asks_for_quiz(text: str) -> bool:
    value = text.lower()
    phrases = (
        "اعملي اسئلة", "اعمللي اسئلة", "عاوز اسئلة", "عايز اسئلة",
        "اختبرني", "quiz me", "make me a quiz", "practice questions",
    )
    return any(item in value for item in phrases)


def study_struggle(text: str) -> bool:
    value = text.lower()
    phrases = (
        "مش عارف اذاكر", "مش عارف أذاكر", "مش قادر اذاكر", "مش قادر أذاكر",
        "مش عارف ابدأ", "مش عارف أبدأ", "مش قادر ابدأ", "مش قادر أبدأ",
        "مش متحمس", "زهقان من المذاكرة", "متراكم عليا", "مش عارف أنظم وقتي",
        "i can't study", "i cannot study", "i can't focus", "i cannot focus",
        "i feel unmotivated", "i am behind",
    )
    return any(item in value for item in phrases)


def choose_language(text: str) -> str | None:
    value = text.lower().strip()
    if value in {"عربي", "العربي", "بالعربي", "arabic", "ar", "العربية"}:
        return "ar"
    if value in {"english", "انجليزي", "إنجليزي", "بالانجليزي", "بالإنجليزي", "en"}:
        return "en"
    return None


async def send_business_text(message: Message, text: str) -> None:
    """Send as the connected Telegram Business account, not as a normal bot DM."""
    connection_id = message.business_connection_id
    if not connection_id:
        log.warning("Business message %s arrived without a connection id", message.message_id)
        return

    chunks = [text[i:i + TELEGRAM_TEXT_LIMIT] for i in range(0, len(text), TELEGRAM_TEXT_LIMIT)] or [" "]
    for chunk in chunks:
        await bot.send_message(
            chat_id=message.chat.id,
            text=chunk,
            business_connection_id=connection_id,
            parse_mode=None,
            link_preview_options={"is_disabled": True},
        )


async def send_welcome(message: Message) -> None:
    await send_business_text(
        message,
        "وعليكم السلام ورحمة الله وبركاته ❤️\n\n"
        "أنا سيمو، المساعد الذكي لطلاب الصيدلة 💊\n"
        "أقدر أشرحلك موضوع مش واضح، أجاوب عن أسئلتك بالعربي أو بالإنجليزي، "
        "وأجهزلك أسئلة تدريبية وأساعدك تنظم مذاكرتك.\n\n"
        "قولي بقى يا دكتور، محتاج إيه؟ ولو عندك سؤال تحب تسأله بالعربي ولا بالإنجليزي؟",
    )


async def maybe_update_memory(student_id: int, student: dict) -> None:
    count = await db.messages_after_memory_checkpoint(student_id)
    if count < MEMORY_CHECKPOINT_MESSAGES:
        return
    recent = await db.get_recent_messages(student_id, 24)
    try:
        summary = await make_memory_summary(student.get("memory_summary", ""), recent)
        await db.update_memory(student_id, summary)
        log.info("Updated student memory for student_id=%s", student_id)
    except Exception:
        log.exception("Memory summary update failed for student_id=%s", student_id)


@dp.business_connection()
async def on_business_connection(connection: BusinessConnection) -> None:
    rights = connection.rights
    can_reply = bool(getattr(rights, "can_reply", False)) if rights else bool(
        getattr(connection, "can_reply", False)
    )
    await db.save_business_connection(
        connection_id=connection.id,
        owner_user_id=connection.user.id,
        is_enabled=connection.is_enabled,
        can_reply=can_reply,
    )
    log.info(
        "Business connection updated: enabled=%s can_reply=%s owner_id=%s",
        connection.is_enabled,
        can_reply,
        connection.user.id,
    )


@dp.business_message(F.chat.type == ChatType.PRIVATE)
async def on_business_message(message: Message) -> None:
    """Handle incoming private messages delivered through a Business connection."""
    sender = message.from_user
    connection_id = message.business_connection_id

    # Ignore messages sent by the account owner, bots, or messages without sender details.
    if not sender or sender.is_bot or not connection_id:
        return
    if sender.id != message.chat.id:
        # In a private chat, incoming student messages have sender.id == chat.id.
        # This prevents responding to outgoing messages written by the account owner.
        return
    if message.sender_business_bot is not None:
        return

    connection_state = await db.get_business_connection(connection_id)
    if connection_state and (not connection_state["is_enabled"] or not connection_state["can_reply"]):
        log.warning("Skipped reply: Business connection is disabled or lacks can_reply")
        return

    student_id = sender.id
    async with student_locks[student_id]:
        try:
            await db.ensure_student(student_id, sender.first_name or "", sender.username or "")

            body = clean_text(message.text or message.caption)
            if not body:
                await send_business_text(
                    message,
                    "وصلتني رسالتك يا دكتور ❤️ حاليًا أقدر أتعامل مع الأسئلة المكتوبة أو نص مرفق بصورة. "
                    "ابعتلي السؤال كنص، ودعم تحليل الصور والملفات هنضيفه في مرحلة لاحقة.",
                )
                return

            # The Telegram command is intentionally supported inside the student's business chat.
            command = body.split(maxsplit=1)[0].lower()
            if command == "/forget_me":
                await db.delete_student(student_id)
                await send_business_text(
                    message,
                    "تم حذف ملف الذاكرة وسجل المحادثات المحفوظ الخاص بيك من قاعدة بيانات سيمو. ❤️",
                )
                return
            if command in {"/help", "/start"}:
                await send_welcome(message)
                return

            inserted = await db.add_message(
                student_id,
                "user",
                body,
                telegram_message_id=message.message_id,
                business_connection_id=connection_id,
            )
            if not inserted:
                log.info("Skipped duplicate business message chat=%s message=%s", student_id, message.message_id)
                return

            student = await db.get_student(student_id)
            state = student["conversation_state"]

            if is_greeting(body):
                await db.set_state(student_id, "idle")
                reply = (
                    "وعليكم السلام ورحمة الله وبركاته ❤️\n\n"
                    "أنا سيمو، المساعد الذكي لطلاب الصيدلة 💊\n"
                    "قولي بقى يا دكتور، في حاجة مش فاهمها، ولا عندك سؤال، "
                    "ولا محتاج أسئلة تدريبية أو مساعدة في المذاكرة؟"
                )
                await send_business_text(message, reply)
                await db.add_message(student_id, "assistant", reply)
                return

            if state == "choosing_language":
                selected = choose_language(body)
                if selected:
                    await db.set_language(student_id, selected)
                    reply = "تمام، ابعت سؤالك وأنا هشرحهولك خطوة بخطوة 💊" if selected == "ar" else "Great. Send your question and I’ll explain it step by step. 💊"
                    await send_business_text(message, reply)
                    await db.add_message(student_id, "assistant", reply)
                    return
                # If the student sent the actual question instead of selecting, auto-detect.
                await db.set_state(student_id, "asking_question")
                state = "asking_question"

            if study_struggle(body):
                await db.set_state(student_id, "study_reason")
                reply = (
                    "إيه يا دكتور، مالك؟ ❤️ خلينا نفهم السبب بدل ما أقولك ذاكر وخلاص.\n"
                    "إيه أكتر حاجة معطلاك: مش فاهم المادة، التراكم، التشتت، ولا تنظيم الوقت؟"
                )
                await send_business_text(message, reply)
                await db.add_message(student_id, "assistant", reply)
                return

            if asks_for_quiz(body):
                await db.set_state(student_id, "quiz_setup")
                reply = "حاضر يا دكتور 📝 ابعت اسم المادة أو الموضوع، وقولي تحب كام سؤال."
                await send_business_text(message, reply)
                await db.add_message(student_id, "assistant", reply)
                return

            if state == "study_reason":
                mode = "study_coaching"
                preferred = student.get("preferred_language") or "auto"
                prompt = (
                    "الطالب شرح سبب صعوبة المذاكرة كالتالي: " + body +
                    ". ساعده بتعاطف ومن غير لوم، واقترح خطوتين صغيرتين واقعيتين، واسأله سؤال متابعة واحدًا فقط."
                )
                await db.set_state(student_id, "idle")
            elif state == "quiz_setup":
                mode = "quiz_setup"
                preferred = student.get("preferred_language") or "auto"
                prompt = (
                    "جهّز للطالب اختبارًا تدريبيًا في الموضوع التالي: " + body +
                    ". إذا لم يحدد عدد الأسئلة فابدأ بخمسة أسئلة اختيار من متعدد. "
                    "اعرض سؤالًا واحدًا في كل مرة، ولا تكشف الإجابة الصحيحة قبل أن يحاول الطالب."
                )
                await db.set_state(student_id, "idle")
            else:
                mode = "explaining" if any(x in body.lower() for x in ("مش فاهم", "مش فاهمة", "explain", "اشرح")) else "normal"
                preferred = student.get("preferred_language") or "auto"
                prompt = body

            history = await db.get_recent_messages(student_id, 16)
            # Exclude the just-saved message; answer_student appends the current prompt itself.
            history_for_ai = history[:-1]

            try:
                # Retrieve lecture snippets for this student's current question.
                # Everyday chat remains unrestricted; if no lecture matches, SIMO answers normally.
                retrieval_query = await expand_search_query(body)
                retrieved = search_knowledge(retrieval_query, limit=7)
                course_context = format_context(retrieved)
                reply = await answer_student(
                    user_text=prompt,
                    memory=student.get("memory_summary", ""),
                    history=history_for_ai,
                    preferred_language=preferred,
                    mode=mode,
                    course_context=course_context,
                )
            except Exception:
                log.exception("Gemini response failed for student_id=%s", student_id)
                reply = "يا دكتور حصلت مشكلة مؤقتة وأنا بجهز الرد 😅 جرّب تبعت سؤالك تاني بعد شوية."

            await send_business_text(message, reply)
            await db.add_message(student_id, "assistant", reply)
            await maybe_update_memory(student_id, student)

        except (TelegramForbiddenError, TelegramBadRequest):
            log.exception(
                "Telegram refused a Business reply. Check that the connection is enabled and can_reply is granted."
            )
        except Exception:
            log.exception("Unhandled error while processing business message")


async def main() -> None:
    await db.connect()
    me = await bot.get_me()
    log.info("Starting SIMO Business AI as @%s", me.username)
    log.info("Polling only Telegram Business updates (business_connection, business_message)")
    try:
        await dp.start_polling(
            bot,
            allowed_updates=["business_connection", "business_message"],
            close_bot_session=False,
        )
    finally:
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
