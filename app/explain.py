"""Explanations in the user's own language, for meetings held in another one.

Active only when the interface language and the meeting language differ. When it
is not, nothing here touches a request. The extra fields are asked for in the
same request and after every original field, so the original answer is complete
before the explanation starts to arrive.
"""
import re

from . import config, localization
from .native_text import written_in

# What can be said in one breath.
REPLY_LIMITS = {"ja": 40, "zh": 35, "en": 20}

_NAMES = {
    "en": {"en": "English", "ja": "Japanese", "zh": "Chinese", "zh-Hant": "Traditional Chinese"},
    "ja": {"en": "英語", "ja": "日本語", "zh": "中国語", "zh-Hant": "繁体字中国語"},
    "zh": {"en": "英语", "ja": "日语", "zh": "简体中文", "zh-Hant": "繁体中文"},
    "zh-Hant": {"en": "英語", "ja": "日語", "zh": "簡體中文", "zh-Hant": "繁體中文（台灣用語）"},
}

_TEXT = {
    "en": {
        "intro": "The user's own language is {native} and they find {meeting} hard. Add the fields below as the LAST ones in the JSON, after every field described above, in this order. They are the exception to writing everything in {meeting}.",
        "ask": '"ask_native": one short sentence in {native} saying what the user is being asked or expected to do.',
        "short": "reply_src must be ONE sentence that can be said in one breath: at most {limit}.",
        "meaning": '"reply_meaning": what reply_src means, in {native}.',
        "ruby": '"reply_ruby": reply_src cut into pieces, as an array. A kanji piece is ["kanji", "reading in hiragana"]; anything else is a plain string. Joined in order the pieces must equal reply_src exactly. Give no reading for names of people, companies or products, or whenever unsure.',
        "stances": 'In every attitude object, after "src", also give "meaning": what src means, in {native}.',
        "stances_short": "Each src must be ONE sentence that can be said in one breath: at most {limit}.",
        "stances_ruby": 'Then "ruby": src cut into pieces, as an array of ["kanji", "hiragana reading"] or plain strings, joining to src exactly. No reading for names or whenever unsure.',
        "final": 'In every summary, decisions and todos item, after its other keys, also give "native": the same content in {native}.',
        "limits": {"ja": "40 Japanese characters", "zh": "35 Chinese characters", "en": "20 words"},
        "neutral": "State only what is asked and what is said. Do not describe or judge anyone's manner or state of mind.",
    },
    "zh": {
        "intro": "用户的母语是{native}，{meeting}对其还比较吃力。请在上面所有字段之后，按下列顺序把这些字段放在 JSON 的最后。它们不受“全部使用{meeting}”的限制。",
        "ask": '"ask_native"：用{native}写一句话，说明对方在问用户什么、希望用户做什么。',
        "short": "reply_src 只能是一口气能念完的一句话：不超过{limit}。",
        "meaning": '"reply_meaning"：reply_src 的意思，用{native}写。',
        "ruby": '"reply_ruby"：把 reply_src 切成片段的数组。汉字片段写成 ["汉字", "平假名读音"]，其余写成普通字符串。按顺序拼接后必须与 reply_src 逐字一致。人名、公司名、产品名或任何没把握的读音都不要给。',
        "stances": '每个态度对象里，在 "src" 之后再给 "meaning"：src 的意思，用{native}写。',
        "stances_short": "每个 src 只能是一口气能念完的一句话：不超过{limit}。",
        "stances_ruby": '然后给 "ruby"：把 src 切成 ["汉字", "平假名读音"] 或普通字符串组成的数组，拼接后必须与 src 逐字一致。人名或没把握时不给读音。',
        "final": 'summary、decisions、todos 的每一项，在其他键之后再给 "native"：同一内容的{native}版本。',
        "limits": {"ja": "40 个日文字符", "zh": "35 个汉字", "en": "20 个英文单词"},
        "neutral": "只说明问了什么、说了什么，不描述、不评价任何人的态度或心理状态。",
    },
    "zh-Hant": {
        "intro": "使用者的母語是{native}，{meeting}對其仍較吃力。請在上述所有欄位之後，依下列順序把這些欄位放在 JSON 的最後。它們不受「全部使用{meeting}」的限制。",
        "ask": '"ask_native"：用{native}寫一句話，說明對方在問使用者什麼、希望使用者做什麼。',
        "short": "reply_src 只能是一口氣能唸完的一句話：不超過{limit}。",
        "meaning": '"reply_meaning"：reply_src 的意思，用{native}寫。',
        "ruby": '"reply_ruby"：把 reply_src 切成片段的陣列。漢字片段寫成 ["漢字", "平假名讀音"]，其餘寫成一般字串。依序串接後必須與 reply_src 逐字一致。人名、公司名、產品名或任何沒把握的讀音都不要給。',
        "stances": '每個態度物件中，在 "src" 之後再給 "meaning"：src 的意思，用{native}寫。',
        "stances_short": "每個 src 只能是一口氣能唸完的一句話：不超過{limit}。",
        "stances_ruby": '接著給 "ruby"：把 src 切成 ["漢字", "平假名讀音"] 或一般字串組成的陣列，串接後必須與 src 逐字一致。人名或沒把握時不給讀音。',
        "final": 'summary、decisions、todos 的每一項，在其他鍵之後再給 "native"：同一內容的{native}版本。',
        "limits": {"ja": "40 個日文字元", "zh": "35 個漢字", "en": "20 個英文單字"},
        "neutral": "只說明問了什麼、說了什麼，不描述、不評價任何人的態度或心理狀態。",
    },
    "ja": {
        "intro": "利用者の母語は{native}で、{meeting}はまだ難しいと感じています。上記のすべての項目の後、JSON の最後に次の項目をこの順で追加してください。これらは「すべて{meeting}で書く」の例外です。",
        "ask": '"ask_native"：何を聞かれているか、何を求められているかを{native}で一文。',
        "short": "reply_src は一息で言える一文にしてください：{limit}以内。",
        "meaning": '"reply_meaning"：reply_src の意味を{native}で。',
        "ruby": '"reply_ruby"：reply_src を区切った配列。漢字の部分は ["漢字", "ひらがなの読み"]、それ以外は文字列。順に連結すると reply_src と一字一句一致すること。人名・会社名・製品名や自信のない読みは付けないでください。',
        "stances": '各態度のオブジェクトには "src" の後に "meaning"（src の意味を{native}で）も付けてください。',
        "stances_short": "各 src は一息で言える一文にしてください：{limit}以内。",
        "stances_ruby": '続けて "ruby"：src を ["漢字", "ひらがなの読み"] または文字列に区切った配列。連結すると src と一致すること。人名や自信がない場合は読みを付けないでください。',
        "final": 'summary、decisions、todos の各項目には、他のキーの後に "native"（同じ内容を{native}で）も付けてください。',
        "limits": {"ja": "日本語40文字", "zh": "中国語35文字", "en": "英単語20語"},
        "neutral": "何を聞かれ、何を言うのかだけを書き、人の様子や心の状態を描写・評価しないでください。",
    },
}


def native_language():
    """The language to explain in, or None when there is nothing to explain."""
    native = localization.language()
    meeting = str(config.get("src_lang") or "ja")
    return None if native.split("-")[0] == meeting.split("-")[0] else native


def instructions(kind, native):
    meeting = str(config.get("src_lang") or "ja")
    text = _TEXT.get(native) or _TEXT["en"]
    names = _NAMES.get(native) or _NAMES["en"]
    values = {"native": names[native if native in names else "en"], "meeting": names.get(meeting, meeting),
              "limit": text["limits"].get(meeting, text["limits"]["en"])}
    keys = {"opportunity": ["intro", "ask", "short", "meaning", "ruby", "neutral"],
            "stances": ["stances", "stances_short", "stances_ruby", "neutral"],
            "final": ["final", "neutral"]}[kind]
    if meeting != "ja":
        keys = [k for k in keys if not k.endswith("ruby")]
    # The ruby text contains literal brackets and quotes, so only the others are formatted.
    return "\n".join(text[k] if k.endswith("ruby") else text[k].format(**values) for k in keys)


KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa\u30fc]+")
_KANJI = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3005\u3006\u30f6"
_HAS_KANJI = re.compile(f"[{_KANJI}]")
_PARTS = re.compile(f"[{_KANJI}]+|[^{_KANJI}]+")


def _hiragana(text):
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f5" else c for c in text)


def _split(text, reading):
    """Readings for the kanji parts of one piece, e.g. 行って/いって -> 行(い) って."""
    parts = _PARTS.findall(text)
    pattern = "".join("(.+?)" if _HAS_KANJI.match(p) else re.escape(_hiragana(p)) for p in parts)
    match = re.fullmatch(pattern, _hiragana(reading))
    if not match or not match.groups():
        return None
    groups = iter(match.groups())
    return [[p, next(groups)] if _HAS_KANJI.match(p) else [p] for p in parts]


def clean_ruby(sentence, pieces, names=()):
    """Furigana as [[text] | [kanji, reading]], or None if any of it looks wrong.

    The pieces must add up to the sentence character for character and every
    reading must be kana. Names are never annotated: their readings are not
    predictable. The interface additionally checks against a dictionary.
    """
    if not sentence or not isinstance(pieces, list) or len(pieces) > 200:
        return None
    out = []
    for piece in pieces:
        if isinstance(piece, str):
            piece = [piece]
        if not (isinstance(piece, list) and len(piece) in (1, 2) and all(isinstance(x, str) for x in piece) and piece[0]):
            return None
        text, reading = piece[0], piece[1] if len(piece) == 2 else ""
        if not reading:
            out.append([text])
            continue
        if not KANA.fullmatch(reading) or len(reading) > 6 * len(text):
            return None
        split = _split(text, reading)
        if split is None:
            return None
        out.extend(split)
    if "".join(p[0] for p in out) != sentence:
        return None
    hidden = [(m.start(), m.end()) for name in names if name for m in re.finditer(re.escape(name), sentence)]
    position, result = 0, []
    for piece in out:
        end = position + len(piece[0])
        if len(piece) == 2 and any(position < stop and start < end for start, stop in hidden):
            piece = [piece[0]]
        result.append(piece)
        position = end
    return result if any(len(p) == 2 for p in result) else None


def reply_fields(sentence, meaning, ruby, names=()):
    """Meaning and furigana to store beside one suggested reply."""
    out = {}
    native = native_language()
    if isinstance(meaning, str) and meaning.strip() and (not native or written_in(meaning, native, names)):
        out["meaning"] = meaning.strip()[:300]
    if str(config.get("src_lang")) == "ja":
        checked = clean_ruby(sentence, ruby, names)
        if checked:
            out["ruby"] = checked
    return out
