import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties

from simo.database import Database
from simo.keyboards import main_menu, language_menu, study_reasons, back_to_menu
from simo.ai import answer_student, make_memory_summary

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("simo")

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

if not BOT_TOKEN:
    raise RuntimeError("Missing TELEGRAM_BOT_TOKEN")
if not DATABASE_URL:
    raise RuntimeError("Missing DATABASE_URL")
if not OPENAI_API_KEY:
    raise RuntimeError("Missing OPENAI_API_KEY")

db = Database(DATABASE_URL)
dp = Dispatcher()


def is_greeting(text: str) -> bool:
    t = text.lower().strip()
    greetings = [
        "السلام عليكم", "سلام عليكم", "السلام", "صباح الخير",
        "مساء الخير", "hello", "hi", "hey", "good morning", "good evening"
    ]
    return any(t == g or t.startswith(g + " ") for g in greetings)


def is_study_struggle(text: str) -> bool:
    t = text.lower()
    phrases = [
        "مش عارف اذاكر", "مش عارف أذاكر", "مش قادر اذاكر",
        "مش قادر أذاكر", "مش عارف ابدأ", "مش عارف أبدأ",
        "مش قادر ابدأ", "مش قادر أبدأ", "زهقان من المذاكرة",
        "مش متحمس اذاكر", "مش متحمس أذاكر", "متراكم عليا"
    ]
    return any(p in t for p in phrases)


async def send_welcome(message: Message):
    await message.answer(
        "وعليكم السلام ورحمة الله وبركاته ❤️\n\n"
        "أنا سيمو، المساعد الذكي لأي طالب صيدلة 💊\n"
        "موجود معاك علشان أشرحلك اللي مش واضح، أجاوب عن أسئلتك، "
        "وأعملك أسئلة تراجع بيها.\n\n"
        "قولي بقى يا دكتور، محتاج إيه؟",
        reply_markup=main_menu()
    )


@dp.message(CommandStart())
async def start_handler(message: Message):
    user = message.from_user
    await db.ensure_student(user.id, user.first_name or "", user.username or "")
    await send_welcome(message)


@dp.message(Command("forget_me"))
async def forget_handler(message: Message):
    await db.delete_student(message.from_user.id)
    await message.answer(
        "تم حذف ملف الذاكرة والمحادثات المحفوظة الخاصة بحسابك من قاعدة بيانات البوت. "
        "لو حبيت تبدأ من جديد ابعت /start."
    )


@dp.message(Command("help"))
async def help_handler(message: Message):
    await message.answer(
        "أنا سيمو 💊 أقدر أساعدك في شرح موضوع، الإجابة عن سؤال، "
        "عمل أسئلة تدريبية، أو جرعة تحفيز.\n\n"
        "استخدم /start لعرض القائمة، و /forget_me لحذف ذاكرة حسابك."
    )


@dp.callback_query(F.data == "menu")
async def menu_callback(callback: CallbackQuery):
    await db.set_state(callback.from_user.id, "idle")
    await callback.message.answer("رجعنا للقائمة يا دكتور ❤️", reply_markup=main_menu())
    await callback.answer()


@dp.callback_query(F.data == "ask")
async def ask_callback(callback: CallbackQuery):
    await db.set_state(callback.from_user.id, "choosing_language")
    await callback.message.answer(
        "تمام يا دكتور ❤️ تحب تسأل بالعربي ولا بالإنجليزي؟",
        reply_markup=language_menu()
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("lang:"))
async def language_callback(callback: CallbackQuery):
    lang = callback.data.split(":", 1)[1]
    await db.set_language(callback.from_user.id, lang)
    prompt = "ابعت سؤالك بالعربي يا برشامة 💊" if lang == "ar" else "Send your question in English, doctor 💊"
    await callback.message.answer(prompt, reply_markup=back_to_menu())
    await callback.answer()


@dp.callback_query(F.data == "explain")
async def explain_callback(callback: CallbackQuery):
    await db.set_state(callback.from_user.id, "explaining")
    await callback.message.answer(
        "ولا يهمك يا دكتور ❤️ ابعتلي الجزء أو السؤال اللي واقف معاك، "
        "ونفهمه واحدة واحدة. تقدر تبعت نص دلوقتي؛ دعم الصور والملفات هنضيفه في المرحلة الجاية.",
        reply_markup=back_to_menu()
    )
    await callback.answer()


@dp.callback_query(F.data == "quiz")
async def quiz_callback(callback: CallbackQuery):
    await db.set_state(callback.from_user.id, "quiz_setup")
    await callback.message.answer(
        "حاضر يا دكتور! 📝 ابعت اسم الموضوع وعدد الأسئلة اللي تحبها، "
        "وسيمو يساعدك تجهز اختبارًا تدريبيًا. إنشاء الاختبارات التفاعلية الكاملة هنضيفه في تحديث لاحق.",
        reply_markup=back_to_menu()
    )
    await callback.answer()


@dp.callback_query(F.data == "motivation")
async def motivation_callback(callback: CallbackQuery):
    await db.set_state(callback.from_user.id, "motivation")
    text = (
        "جرعة تحفيز مخصوصة ليك يا دكتور ❤️\n\n"
        "مش مطلوب تخلص كل حاجة النهارده؛ المطلوب تبدأ بخطوة صغيرة وتكملها. "
        "اختار جزء بسيط، قلل المشتتات شوية، وبعدها خد راحة قصيرة. "
        "التقدم الهادئ أحسن من انتظار الحماس المثالي. يلا نبدأ؟ 💊"
    )
    await callback.message.answer(text, reply_markup=main_menu())
    await callback.answer()


@dp.callback_query(F.data.startswith("reason:"))
async def reason_callback(callback: CallbackQuery):
    reason = callback.data.split(":", 1)[1]
    await db.set_state(callback.from_user.id, "study_coaching")
    await db.add_message(callback.from_user.id, "user", f"سبب صعوبة المذاكرة: {reason}")
    student = await db.get_student(callback.from_user.id)
    history = await db.get_recent_messages(callback.from_user.id, 8)
    response = await answer_student(
        user_text=f"أنا مش عارف أذاكر، والسبب: {reason}. ساعدني بخطوات عملية صغيرة ومشجعة.",
        memory=student["memory_summary"],
        history=history[:-1],
        preferred_language=student["preferred_language"] or "ar",
        mode="study_coaching"
    )
    await db.add_message(callback.from_user.id, "assistant", response)
    await callback.message.answer(response, reply_markup=main_menu())
    await callback.answer()


@dp.message(F.text)
async def text_handler(message: Message):
    user = message.from_user
    await db.ensure_student(user.id, user.first_name or "", user.username or "")
    text = message.text.strip()
    student = await db.get_student(user.id)
    state = student["conversation_state"]

    if is_greeting(text):
        await send_welcome(message)
        return

    if is_study_struggle(text):
        await db.set_state(user.id, "study_reason")
        await message.answer(
            "إيه يا قلبي، مالك؟ ❤️ خلينا نعرف إيه اللي معطلك بدل ما أقولك ذاكر وخلاص.\n"
            "اختار أقرب سبب ليك:",
            reply_markup=study_reasons()
        )
        return

    if state == "choosing_language":
        await message.answer("اختار اللغة من الأزرار يا دكتور ❤️", reply_markup=language_menu())
        return

    await db.add_message(user.id, "user", text)
    student = await db.get_student(user.id)
    history = await db.get_recent_messages(user.id, 14)

    await message.bot.send_chat_action(message.chat.id, "typing")
    try:
        response = await answer_student(
            user_text=text,
            memory=student["memory_summary"],
            history=history[:-1],
            preferred_language=student["preferred_language"] or "auto",
            mode=state
        )
    except Exception:
        log.exception("AI response failed")
        await message.answer(
            "يا دكتور حصلت مشكلة مؤقتة وأنا بجهز الرد 😅 جرب تبعت سؤالك تاني بعد شوية.",
            reply_markup=main_menu()
        )
        return

    await db.add_message(user.id, "assistant", response)
    await message.answer(response, reply_markup=main_menu())

    count = await db.messages_after_memory_checkpoint(user.id)
    if count >= 12:
        try:
            new_summary = await make_memory_summary(
                student["memory_summary"],
                history + [{"role": "assistant", "content": response}]
            )
            await db.update_memory(user.id, new_summary)
        except Exception:
            log.exception("Memory summary update failed")


async def main():
    await db.connect()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        await dp.start_polling(bot)
    finally:
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
