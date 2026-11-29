from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

RESPONSE_OPTIONS = {"text": "📝 كتابة", "voice": "🎧 ريكورد"}
GENDER_OPTIONS = {"male": "👨 صوت ولد", "female": "👩 صوت بنت"}
VOICE_OPTIONS = {"calm": "🌿 هادئ", "energetic": "🔥 حماسي"}


def response_selection_keyboard():
    builder = InlineKeyboardBuilder()
    for key, label in RESPONSE_OPTIONS.items():
        builder.button(text=label, callback_data=f"simo_mode:{key}")
    builder.adjust(2)
    return builder.as_markup()


def voice_gender_keyboard():
    builder = InlineKeyboardBuilder()
    for key, label in GENDER_OPTIONS.items():
        builder.button(text=label, callback_data=f"simo_gender:{key}")
    builder.adjust(2)
    return builder.as_markup()


def voice_selection_keyboard():
    builder = InlineKeyboardBuilder()
    for key, label in VOICE_OPTIONS.items():
        builder.button(text=label, callback_data=f"simo_voice:{key}")
    builder.adjust(2)
    return builder.as_markup()


def settings_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="📝 طريقة الرد", callback_data="simo_settings:mode")
    builder.button(text="👩‍🎤 نوع الصوت", callback_data="simo_settings:gender")
    builder.button(text="🎚️ أسلوب الصوت", callback_data="simo_settings:voice")
    builder.adjust(1)
    return builder.as_markup()
