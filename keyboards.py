from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❓ عايز أسأل عن حاجة", callback_data="ask")],
        [InlineKeyboardButton(text="📚 في حاجة مش فاهمها", callback_data="explain")],
        [InlineKeyboardButton(text="📝 اعملي أسئلة", callback_data="quiz")],
        [InlineKeyboardButton(text="💪 جرعة تحفيز", callback_data="motivation")],
    ])


def language_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🇪🇬 عربي", callback_data="lang:ar"),
            InlineKeyboardButton(text="🇬🇧 English", callback_data="lang:en"),
        ],
        [InlineKeyboardButton(text="↩️ القائمة الرئيسية", callback_data="menu")]
    ])


def study_reasons():
    reasons = [
        ("مش عارف أبدأ ومشتت", "مش عارف أبدأ ومشتت"),
        ("المادة صعبة ومش فاهمها", "المادة صعبة ومش فاهمها"),
        ("متراكم عليا محاضرات", "متراكم عليا محاضرات كتير"),
        ("بزهق بسرعة", "بزهق بسرعة ومش بكمل"),
        ("مش عارف أنظم وقتي", "مش عارف أنظم وقتي"),
        ("حاسس بإحباط", "حاسس بإحباط ومش متحمس"),
    ]
    rows = [[InlineKeyboardButton(text=label, callback_data=f"reason:{value}")] for label, value in reasons]
    rows.append([InlineKeyboardButton(text="↩️ القائمة الرئيسية", callback_data="menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_to_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="↩️ القائمة الرئيسية", callback_data="menu")]
    ])
