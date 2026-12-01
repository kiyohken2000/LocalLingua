"""Language codes (BCP 47) and per-engine language tables."""

from __future__ import annotations

# PLaMo 3 Translate: 53 languages. Key = normalized BCP 47, value = code used in the PFML3 prompt.
PLAMO_CODES: dict[str, str] = {
    "ja": "ja", "en": "en", "zh-Hans": "zh-hans", "zh-Hant": "zh-hant", "ko": "ko",
    "ar": "ar", "az": "az", "be": "be", "bg": "bg", "bn": "bn", "ca": "ca", "ceb": "ceb",
    "de": "de", "es": "es", "et": "et", "eu": "eu", "fa": "fa", "fr": "fr", "gu": "gu",
    "he": "he", "hi": "hi", "hr": "hr", "hu": "hu", "hy": "hy", "id": "id", "it": "it",
    "jv": "jv", "ka": "ka", "kk": "kk", "km": "km", "lt": "lt", "lv": "lv", "ml": "ml",
    "mr": "mr", "ms": "ms", "my": "my", "ne": "ne", "nl": "nl", "pa": "pa", "pl": "pl",
    "ru": "ru", "si": "si", "sk": "sk", "sl": "sl", "sr": "sr", "sw": "sw", "ta": "ta",
    "te": "te", "th": "th", "tl": "tl", "ur": "ur", "uz": "uz", "vi": "vi",
}

# Hy-MT3: 102 languages. Key = normalized BCP 47, value = English name used in the prompt.
HYMT_NAMES: dict[str, str] = {
    "zh-Hans": "Chinese", "en": "English", "fr": "French", "pt": "Portuguese", "es": "Spanish",
    "ja": "Japanese", "tr": "Turkish", "ru": "Russian", "ar": "Arabic", "ko": "Korean",
    "th": "Thai", "it": "Italian", "de": "German", "vi": "Vietnamese", "ms": "Malay",
    "id": "Indonesian", "tl": "Filipino", "hi": "Hindi", "zh-Hant": "Traditional Chinese",
    "pl": "Polish", "cs": "Czech", "nl": "Dutch", "km": "Khmer", "my": "Burmese",
    "fa": "Persian", "gu": "Gujarati", "ur": "Urdu", "te": "Telugu", "mr": "Marathi",
    "he": "Hebrew", "bn": "Bengali", "ta": "Tamil", "uk": "Ukrainian",
    "bo": "Tibetan", "mn": "Traditional Mongolian", "yue": "Cantonese", "kk": "Arabic Kazakh",
    "ug": "Uyghur",
    "el": "Greek", "cy": "Welsh", "si": "Sinhala", "ro": "Romanian", "ca": "Catalan",
    "pa": "Punjabi", "hu": "Hungarian", "gl": "Galician", "sd": "Sindhi", "bg": "Bulgarian",
    "eu": "Basque", "as": "Assamese", "sr": "Serbian", "af": "Afrikaans", "or": "Odia",
    "hr": "Croatian", "lb": "Luxembourgish", "kn": "Kannada", "sk": "Slovak", "mt": "Maltese",
    "ml": "Malayalam", "sl": "Slovenian", "eo": "Esperanto", "sa": "Sanskrit", "sq": "Albanian",
    "yi": "Yiddish", "lo": "Lao", "mk": "Macedonian", "hy": "Armenian", "jv": "Javanese",
    "be": "Belarusian", "ka": "Georgian", "su": "Sundanese", "lt": "Lithuanian",
    "az": "Azerbaijani", "ceb": "Cebuano", "lv": "Latvian", "uz": "Uzbek", "war": "Waray",
    "et": "Estonian", "ky": "Kyrgyz", "sw": "Swahili", "fi": "Finnish", "tk": "Turkmen",
    "am": "Amharic", "sv": "Swedish", "tg": "Tajik", "so": "Somali", "da": "Danish",
    "tt": "Tatar", "mg": "Malagasy", "nb": "Norwegian", "ba": "Bashkir", "ht": "Haitian Creole",
    "nn": "Norwegian Nynorsk", "ku": "Kurdish", "kk-Cyrl": "Cyrillic Kazakh", "is": "Icelandic",
    "ckb": "Central Kurdish", "mn-Cyrl": "Cyrillic Mongolian", "ga": "Irish", "ps": "Pashto",
    "gd": "Scottish Gaelic", "ne": "Nepali",
}

_ALIASES = {
    "zh": "zh-Hans", "zh-cn": "zh-Hans", "zh-hans": "zh-Hans", "zh-sg": "zh-Hans",
    "zh-tw": "zh-Hant", "zh-hk": "zh-Hant", "zh-hant": "zh-Hant", "zh-tr": "zh-Hant",
    "pt-br": "pt", "pt-pt": "pt", "fil": "tl", "no": "nb", "iw": "he", "in": "id",
    "kk-cyrl": "kk-Cyrl", "mn-cyrl": "mn-Cyrl",
}


def normalize(code: str) -> str:
    """Normalize a user-supplied language code to the BCP 47 key used in the tables."""
    c = code.strip().replace("_", "-")
    low = c.lower()
    if low in _ALIASES:
        return _ALIASES[low]
    return low


def output_tag(code: str) -> str:
    """BCP 47 tag used in file names and manifests (keeps regional tags like pt-BR)."""
    c = code.strip().replace("_", "-")
    parts = c.split("-")
    out = [parts[0].lower()]
    for p in parts[1:]:
        if len(p) == 4:
            out.append(p.title())
        elif len(p) in (2, 3):
            out.append(p.upper())
        else:
            out.append(p)
    tag = "-".join(out)
    return {"zh": "zh-Hans"}.get(tag, tag)


def plamo_supports(code: str) -> bool:
    return normalize(code) in PLAMO_CODES


def hymt_supports(code: str) -> bool:
    return normalize(code) in HYMT_NAMES
