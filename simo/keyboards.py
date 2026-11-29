
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


VOICE_OPTIONS = {
    "calm": "🎧 صوت هادئ",
    "energetic": "🔥 صوت حماسي وودود",
}


def voice_selection_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text=VOICE_OPTIONS["calm"],
        callback_data="simo_voice:calm",
    )
    builder.button(
        text=VOICE_OPTIONS["energetic"],
        callback_data="simo_voice:energetic",
    )

    builder.adjust(1)
    return builder.as_markup()


def voice_confirmation_keyboard(selected_voice: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    for voice, label in VOICE_OPTIONS.items():
        prefix = "✅ " if voice == selected_voice else ""
        builder.button(
            text=prefix + label,
            callback_data=f"simo_voice:{voice}",
        )

    builder.adjust(1)
    return builder.as_markup()
