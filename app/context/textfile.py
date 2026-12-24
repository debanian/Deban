"""Reading uploaded text and Markdown files, whatever computer saved them.

UTF-8 (and UTF-16 with a byte order mark) is read as written. Anything else is
tried as Japanese Shift_JIS (cp932) and Chinese GB18030. Both decoders accept
much of each other's bytes without complaint, so a reading is used only when it
looks like that language. When neither does, the file is refused rather than
stored as garbled text.
"""
import codecs

UNREADABLE = "unreadable_encoding"

PLAUSIBLE = 0.7
_PUNCTUATION = set("、。，．：；？！・…‥—―～〜「」『』（）《》〈〉【】〔〕［］“”‘’·々〆　"
                   "○●◎◇◆□■△▲▽▼☆★※→←↑↓×÷±℃№％＋－／＝＆＃＊＠￥¥$€£°§")
# Among the most frequent characters of written Chinese, simplified and traditional.
_FREQUENT = set(
    "的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种"
    "面而方后多定行学法所民得经部开现关本问进度会议资料报销审预项周认这个国为会时来们说产种对过动后发经开"
    "现关问进与业书请应点将还从样实内两体长机当资报销审预项周认")


def _code(char, encoding):
    try:
        raw = char.encode(encoding)
    except UnicodeEncodeError:
        return 0
    return int.from_bytes(raw, "big") if len(raw) == 2 else 0


def _common(char):
    return char in _PUNCTUATION or "０" <= char <= "ｚ" or "①" <= char <= "⑳"


def _japanese(char):
    if _common(char) or "ぁ" <= char <= "ヿ" or char in "㈱㈲ヶ":
        return True
    code = _code(char, "cp932")
    # JIS kanji and the extensions Windows added (names such as 髙 and 﨑).
    return 0x889F <= code <= 0xEAA4 or 0xED40 <= code <= 0xEEEC or code >= 0xFA40


def _chinese(char):
    if _common(char):
        return True
    if 0xB0A1 <= _code(char, "gb2312") <= 0xF7FE:
        return True
    return 0xA440 <= _code(char, "big5") <= 0xC67E  # traditional characters in common use


def _share(text, test):
    others = [c for c in text if ord(c) > 127]
    return sum(map(test, others)) / len(others) if others else 0.0


def _decodes(data, encoding):
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        return None


def _latin(text):
    """A Western European file: single "characters" stuck inside words of ASCII letters."""
    others = lone = 0
    for i, c in enumerate(text):
        if ord(c) <= 127:
            continue
        others += 1
        near = text[max(i - 1, 0):i] + text[i + 1:i + 2]
        lone += all(n.isascii() for n in near) and any(n.isalpha() for n in near)
    return lone > others / 2


def _japanese_score(data):
    text = _decodes(data, "cp932")
    if text is None or _latin(text):
        return 0.0, text
    return _share(text, _japanese), text


def _chinese_score(data):
    text = _decodes(data, "gb18030")
    if text is None or _latin(text):
        return 0.0, text
    others = [c for c in text if ord(c) > 127]
    # Japanese EUC-JP reads as Chinese with kana left standing in it.
    kana = sum("ぁ" <= c <= "ヿ" for c in others)
    if kana > 0.05 * len(others) and _decodes(data, "euc_jp") is not None:
        return 0.0, text
    # Korean reads as rows of ordinary-looking characters, none of them the frequent ones.
    hanzi = [c for c in others if "一" <= c <= "鿿"]
    if len(hanzi) >= 20 and sum(c in _FREQUENT for c in hanzi) < 0.02 * len(hanzi):
        return 0.0, text
    return _share(text, _chinese), text


def _damaged_utf8(data):
    """Mostly valid UTF-8 with a few broken bytes; other decoders would turn it into nonsense."""
    text = data.decode("utf-8", errors="replace")
    broken = text.count("�")
    return sum(ord(c) > 127 for c in text) - broken > 4 * broken


def decode(data: bytes) -> str:
    """The text of an uploaded file, with "\n" line ends.

    ValueError(UNREADABLE) if the encoding cannot be told.
    """
    return _decode(data).replace("\r\n", "\n").replace("\r", "\n")


def _decode(data):
    for bom, encoding in ((codecs.BOM_UTF8, "utf-8-sig"),
                          (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if data.startswith(bom):
            text = _decodes(data, encoding)
            if text is None or "\x00" in text:
                raise ValueError(UNREADABLE)
            return text
    if b"\x00" in data:  # UTF-16 without a mark, or not a text file
        raise ValueError(UNREADABLE)
    text = _decodes(data, "utf-8")
    if text is not None:
        return text
    if _damaged_utf8(data):
        raise ValueError(UNREADABLE)
    (ja, ja_text), (zh, zh_text) = _japanese_score(data), _chinese_score(data)
    if max(ja, zh) < PLAUSIBLE or ja == zh:
        raise ValueError(UNREADABLE)
    return ja_text if ja > zh else zh_text
