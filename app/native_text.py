"""Whether a text really is in the user's own language, and a translation when not.

A model asked to explain in the interface language often answers in the meeting
language instead, or leaves the field out. Nothing is shown as the user's own
language unless it passes `written_in`, and what is missing is asked for once
more as a plain translation. When in doubt the answer is no: an empty line is
better than Japanese presented as Chinese.
"""
import json
import logging
import re

from . import answers
from .logging_setup import describe

log = logging.getLogger("native")

_HIRAGANA = re.compile("[\u3041-\u3096\u309d\u309e]")
_KATAKANA = re.compile("[\u30a1-\u30fa\u30fd-\u30ff\u31f0-\u31ff\uff66-\uff9f]")
_HAN = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_LATIN = re.compile("[A-Za-z\u00c0-\u024f]")
# Words quoted from the meeting do not say which language the sentence is in.
_QUOTED = re.compile("「[^「」]*」|『[^『』]*』|“[^“”]*”|‘[^‘’]*’|\"[^\"]*\"")
# "田中さん" inside a Chinese sentence. Followed by hiragana it is Japanese and stays.
_HONORIFIC = re.compile("(?<=[\u4e00-\u9fff\u30a1-\u30fa\u30fcA-Za-z])(?:さん|くん|ちゃん|さま)(?![\u3041-\u3096])")

# Japanese written entirely in characters that Chinese also has.
_JAPANESE_WORDS = ("曜日", "月曜", "火曜", "水曜", "木曜", "金曜", "土曜", "日曜", "予定", "打合", "手配", "御社", "弊社",
                   "貴社", "残業", "納期", "納品", "大丈夫", "取引", "引継", "切替", "出荷")
# Something Chinese writes and a Japanese sentence without kana does not.
_CHINESE_MARKS = ("的", "吗", "嗎", "呢", "吧", "你", "您", "我", "她", "请", "請", "这", "這", "哪", "什么", "什麼",
                  "明白了", "知道了", "收到", "可以", "好的",
                  *(week + day for week in "周週" for day in "一二三四五六日"),
                  # Traditional forms that Japanese has since replaced with 対, 発, 会 and so on.
                  *"對發會變應當學體國關實經點總聲兩來數與區處寫圖團轉傳證廣價樂氣權觀讀續聽驗檢獨產畫盡擔據擇擴歷營單嚴")
# Simplified characters in ordinary use that GB 2312 lacks.
_EXTRA_SIMPLIFIED = "啰镕喆堃"


def _encodes(char, codec):
    try:
        char.encode(codec)
        return True
    except UnicodeEncodeError:
        return False


def is_foreign_term(term):
    """A glossary word that can be set aside before judging a sentence: katakana
    or Latin only. Japanese words from the glossary would take with them what
    shows a sentence to be Japanese."""
    return not (_HIRAGANA.search(term) or _HAN.search(term))


def _without_names(text, names):
    # A single hiragana is a particle far more often than it is a name.
    wanted = {n.strip() for n in names if n and n.strip()}
    for name in sorted((n for n in wanted if not (len(n) == 1 and _HIRAGANA.match(n))), key=len, reverse=True):
        text = re.sub(re.escape(name) + "(?:さん|くん|ちゃん|さま|様|君|氏)?(?![\u3041-\u3096])", " ", text, flags=re.IGNORECASE)
    return _HONORIFIC.sub("", text)


def written_in(text, target, names=()):
    """True only when `text` can safely be shown as written in `target`."""
    if not isinstance(text, str) or not text.strip():
        return False
    rest = _QUOTED.sub(" ", _without_names(text, names))
    kana_free = not _HIRAGANA.search(rest)
    han, katakana = _HAN.findall(rest), _KATAKANA.findall(rest)
    if target == "ja":
        return not kana_free
    if target == "en":
        letters = len(_LATIN.findall(rest))
        return kana_free and letters >= 2 and (len(han) + len(katakana)) * 4 <= letters
    if target not in ("zh", "zh-Hant"):
        return False
    # Katakana names that are not on the list are fine inside a Chinese sentence.
    if not kana_free or len(han) < 2 or len(katakana) > len(han):
        return False
    if any(word in rest for word in _JAPANESE_WORDS):
        return False
    # Characters of the other script, and Japanese forms such as 発 or 対, are not in these sets.
    codec = "cp950" if target == "zh-Hant" else "gb2312"
    if any(not _encodes(c, codec) and not (target == "zh" and c in _EXTRA_SIMPLIFIED) for c in han):
        return False
    # Many sentences could be either; without a sign of Chinese they are not trusted.
    marked = rest.replace("目的", "")
    return ("，" in text or any(mark in marked for mark in _CHINESE_MARKS)
            or any(not _encodes(c, "cp932") for c in han))


_LANGUAGE = {"zh": "简体中文", "zh-Hant": "繁體中文（台灣用語）", "ja": "日本語", "en": "English"}
_PROMPTS = {
    "zh": "把 items 里每一条会议内容翻译成{language}。译文必须是{language}，不要照抄原文，不要补充或省略信息；人名可以保留。"
          '只输出 JSON：{{"items": [{{"n": 原编号, "text": "译文"}}]}}。',
    "zh-Hant": "把 items 裡每一條會議內容翻譯成{language}。譯文必須是{language}，不要照抄原文，不要補充或省略資訊；人名可以保留。"
               '只輸出 JSON：{{"items": [{{"n": 原編號, "text": "譯文"}}]}}。',
    "ja": "items の各会議内容を{language}に翻訳してください。原文をそのまま写さず、情報を足したり省いたりしないでください。人名はそのままで構いません。"
          'JSON のみを返してください：{{"items": [{{"n": 番号, "text": "訳文"}}]}}。',
    "en": "Translate each entry of items, taken from a meeting, into {language}. The translation must be {language}, "
          "not a copy of the original; add nothing and leave nothing out. Names may stay as they are. "
          'Return only JSON: {{"items": [{{"n": number, "text": "translation"}}]}}.',
}


def translate(llm, texts, target, names=(), timeout=45.0):
    """One translation request for all `texts`; "" where no usable translation came back."""
    out = [""] * len(texts)
    if not texts:
        return out
    system = _PROMPTS.get(target, _PROMPTS["en"]).format(language=_LANGUAGE.get(target, "English"))
    user = json.dumps({"items": [{"n": n, "text": t} for n, t in enumerate(texts, 1)]}, ensure_ascii=False)
    try:
        # Room to spare: a model that reasons first spends the limit on that and returns nothing.
        data = llm.chat_json(system, user, max_tokens=min(6000, 2000 + 300 * len(texts)), timeout=timeout,
                             role="translation")
        items = answers.entries(answers.mapping(data, "translations"), "items")
        # Bare sentences say which entry they are only by their place, so they
        # are used only when there is exactly one for each.
        in_order = len(items) == len(texts) and all(isinstance(item, str) for item in items)
        for place, item in enumerate(items, 1):
            item = {"n": place, "text": item} if in_order else answers.mapping(item, "items[]")
            n = (answers.number(item, "n") or 0) - 1
            text = answers.text(item, "text").strip()
            if n in range(len(texts)) and written_in(text, target, names):
                n = int(n)
                out[n] = text[:600]
    except Exception as error:
        log.warning("explanation translation failed: %s", describe(error))
    if not all(out):
        log.info("explanation translation: %d of %d not usable in %s", out.count(""), len(out), target)
    return out
