import json
from pathlib import Path

import discord
from discord import app_commands

DEFAULT_LOCALE = discord.Locale.american_english
LOCALES_DIR = Path(__file__).parent.parent / "locales"

STRINGS: dict[str, dict[str, str]] = {
    path.stem: json.loads(path.read_text(encoding="utf-8")) for path in LOCALES_DIR.glob("*.json")
}


def translate(key: str, locale: discord.Locale | None, **kwargs: object) -> str:
    localized = STRINGS.get(locale.value, {}) if locale else {}
    text = localized.get(key) or STRINGS[DEFAULT_LOCALE.value][key]
    return text.format(**kwargs)


class Translator(app_commands.Translator):
    """Localizes only strings given a key, so command names stay untranslated."""

    async def translate(
        self,
        string: app_commands.locale_str,
        locale: discord.Locale,
        _context: app_commands.TranslationContextTypes,
    ) -> str | None:
        key = string.extras.get("key")
        return STRINGS.get(locale.value, {}).get(key) if key else None
