import json
import logging
import threading
import time

from .. import answers, config, db, explain, localization, native_text
from ..context import profile, glossary, files
from .. import memory
from ..events import bus
from ..llm import LLMUnavailable
from ..logging_setup import describe
from .rules import QUESTION_RE

log = logging.getLogger("engine")

OUT_NAMES = {"zh": "Simplified Chinese", "zh-Hant": "Traditional Chinese", "ja": "Japanese", "en": "English"}


SRC_NAMES = {"ja": "Japanese", "zh": "Chinese", "en": "English"}


ALERT_TYPES = ("respond", "consider", "contribute", "ask")


def alerts_wanted():
    """False when no alert could be shown, so there is nothing to ask a model."""
    return bool(config.get("alerts_enabled")) and any(config.get(f"alert_{t}") for t in ALERT_TYPES)


KNOWN_TYPES = {"RESPOND", "CONSIDER", "CONTRIBUTE", "ASK", "NONE"}
KNOWN_SITUATIONS = {"agenda", "report", "problem", "question", "other", ""}


def _for_log(value, known):
    """A model's field is only logged when it is one of the values we asked for."""
    value = str(value or "")
    return value if value in known else "unexpected"


def src_name():
    code = str(config.get("src_lang") or "ja")
    return SRC_NAMES.get(code, code)


def out_name():
    return src_name()


def tr_name():
    return OUT_NAMES.get(config.get("out_lang"), "Simplified Chinese")


def _system_prompt(src="the meeting language"):
    return (
        f"The meeting language is {src}. Write all output text in {src}. "
        "You are Deban, the user's meeting assistant. Evaluate the utterance using the user's profile, "
        "meeting context and relevant materials. Return only JSON with the following fields: "
        '{"type": "RESPOND|CONSIDER|CONTRIBUTE|ASK|NONE", "confidence": 0.0, '
        '"urgency": "high|normal", "by": "speaker", "question": "one sentence", '
        '"context_points": ["up to three points"], "stance": "positive|neutral|negative", '
        '"situation": "agenda|report|problem|question|other", '
        '"reply_guide": "one or two points describing how to respond", '
        '"reply_src": "a polite spoken example of at most two sentences", '
        '"why": "one sentence explaining the alert", '
        '"sources": {"materials": ["supporting material IDs"], "utterances": [123]}}. '
        "List only sources actually used. RESPOND means the user was named and a response is expected. "
        "CONSIDER means the user may be addressed or a question concerns the user's responsibilities. "
        "CONTRIBUTE means no one asked the user but the user can add specific valuable information. "
        "ASK means questions or opinions are invited and a concrete unresolved point can be raised. "
        "Use NONE when unrelated or no valuable contribution exists. "
        "A matching custom alert condition requires at least CONSIDER, or RESPOND if it requests a response. "
        "Mention the condition at the start of question. Account for possible transcription errors.")


# The suggested reply is something the user says aloud, so a made-up date or
# promise would be made in their name. Written in the interface language like the
# rest of the instructions; the holding reply is in the meeting language.
HOLDING_REPLY = {"ja": "確認して、すぐご連絡します。", "zh": "我确认一下，马上回复您。",
                 "en": "Let me check and get back to you shortly."}
NO_COMMITMENT = {
    "en": "The suggested reply is spoken in the user's name. Never make up, or agree on the user's behalf to, any date, deadline, time, number, price, progress or promise, whatever the attitude. State one only if the user's own words or profile already settle it. When the user's answer is not known, suggest a reply that holds the floor without committing, for example \"{example}\"",
    "zh": "建议回答是以用户本人的名义说出口的。无论哪种态度，都不得编造或代替用户答应任何日期、期限、时间、数字、价格、进展或承诺；只有用户本人的话或个人资料已经明确时才可以写。不知道用户会怎么答时，给一句先稳住、不作承诺的话，例如“{example}”",
    "zh-Hant": "建議回答是以使用者本人的名義說出口的。無論哪種態度，都不得編造或代替使用者答應任何日期、期限、時間、數字、價格、進度或承諾；只有使用者本人的話或個人檔案已經明確時才可以寫。不知道使用者會怎麼回答時，給一句先穩住、不做承諾的話，例如「{example}」",
    "ja": "回答例は利用者本人の発言として口にされます。どの態度でも、日付・期限・時刻・数値・金額・進捗・約束を作り上げたり、本人に代わって引き受けたりしないでください。本人の発言やプロフィールで確定している場合に限り記載します。本人の答えが分からないときは、約束せずにいったん受ける一言にしてください。例：「{example}」",
}


def no_commitment_rule():
    meeting = str(config.get("src_lang") or "ja").split("-")[0]
    text = NO_COMMITMENT.get(localization.language(), NO_COMMITMENT["en"])
    return text.format(example=HOLDING_REPLY.get(meeting, HOLDING_REPLY["en"]))


class ReasoningEngine:
    def __init__(self, llm, speakers):
        self.llm = llm
        self.speakers = speakers
        self.disp = speakers.name
        self.lane_bumps = {}
        self.lane_bias = {}
        self.recent = []
        self.meeting_counts = {}
        self._replies_lock = threading.Lock()

    RELAX_BIAS = 3
    RELAX_CONF = 0.85

    def reset_meeting(self):
        self.recent = []
        self.meeting_counts = {}

    def _dedup(self, question, by, uid=None):
        import difflib
        now = time.time()
        self.recent = [r for r in self.recent if now - r[2] < 90]
        for q, b, t, r_uid, _reply, *rest in self.recent:
            if b != by:
                continue
            if q[:12] == question[:12] or q == question:
                return True
            if difflib.SequenceMatcher(None, q, question).ratio() >= 0.6:
                return True
            if uid is not None and r_uid is not None and abs(uid - r_uid) <= 2 and now - t < 20:
                spk = rest[0] if rest else None
                lo, hi = sorted((uid, r_uid))
                between = db.query("SELECT DISTINCT speaker_id FROM utterances WHERE id > ? AND id < ?", (lo, hi))
                if spk is None or all(r["speaker_id"] == spk for r in between):
                    return True
        return False

    def _recent_alerts_prompt(self):
        now = time.time()
        rows = [r for r in self.recent if now - r[2] < 180][-2:]
        if not rows:
            return ""
        lines = [f"- {int(now - t)} seconds ago · {b}: {q}" + (f" (previous suggested reply: {reply[:60]})" if reply else "")
                 for q, b, t, _u, reply, *_ in rows]
        return ("\n\n=== Recent alerts ===\n" + "\n".join(lines)
                + "\nIf the triggering utterance continues or restates the same request or arrangement, do not alert again: "
                  'return type "NONE" and explain that it was already raised. Alert only for a new request or topic.')

    def build_user_prompt(self, meeting_id, trigger_text, trigger_spk, transcript_tail, topics_tail):
        parts = []
        pp = profile.as_prompt()
        if pp:
            parts.append("=== User profile ===\n" + pp)
        m = db.query_one("SELECT notes, series_digest FROM meetings WHERE id=?", (meeting_id,))
        sh = profile.style_hint()
        if sh:
            parts.append("=== Preferred reply style (apply to reply_src) ===\n" + sh)
        if m and (m.get("notes") or "").strip():
            parts.append("=== Meeting brief (provided by user) ===\n" + m["notes"][:800])
        if m and (m.get("series_digest") or "").strip():
            parts.append("=== Previous meeting summary in this series ===\n" + m["series_digest"][:1000])
        terms = glossary.load()
        if terms:
            parts.append("=== User glossary ===\n" + ", ".join(terms[:40]))
        chunks = files.retrieve(trigger_text, meeting_id=meeting_id)
        if chunks:
            tag = {2: "Critical|", 0: "Reference only|"}
            parts.append("=== Relevant materials (prioritize Critical; cite M IDs) ===\n" + "\n---\n".join(
                f"[M{i}|{tag.get(c.get('priority'), '')}{c['name']}] {c['text'][:400]}"
                for i, c in enumerate(chunks, 1)))
        if topics_tail:
            parts.append("=== Previous topics ===\n" + "\n".join(topics_tail))
        parts.append("=== Recent conversation (each utterance starts with #ID) ===\n" + "\n".join(transcript_tail))
        try:
            facts, myutts = memory.retrieve(trigger_text + " " + " ".join(transcript_tail[-3:]), meeting_id, trigger_spk)
        except Exception:
            facts, myutts = [], []
        self._last_facts = [f["id"] for f in facts]
        self._last_mem = ([{"id": f["id"], "text": f["text"][:60]} for f in facts], [{"id": u["id"], "text": (u["corrected_text"] or u["text"])[:60]} for u in myutts])
        blk = memory.prompt_block(facts, myutts)
        if blk:
            parts.append(blk)
        parts.append(f"=== Triggering utterance ===\n{self.disp(trigger_spk)}: {trigger_text}")
        self._last_chunks = chunks
        return "\n\n".join(parts)

    def _resolve_sources(self, data, meeting_id):
        src = answers.mapping(data.get("sources"), "sources")
        chunks = getattr(self, "_last_chunks", []) or []
        mats, seen = [], set()
        for m in answers.listed(src, "materials"):
            try:
                i = int(str(m).upper().lstrip("M").strip()) - 1
            except Exception:
                continue
            if 0 <= i < len(chunks) and chunks[i]["context_id"] not in seen:
                c = chunks[i]
                seen.add(c["context_id"])
                mats.append({"id": c["context_id"], "name": c["name"],
                             "snippet": (c["text"] or "")[:120]})
        utts = []
        uids = []
        for u in answers.listed(src, "utterances"):
            try:
                uids.append(int(str(u).lstrip("#")))
            except Exception:
                continue
        if uids:
            ph = ",".join("?" * len(uids[:6]))
            rows = db.query(f"SELECT id, speaker_id, text, meeting_id FROM utterances WHERE id IN ({ph})", tuple(uids[:6]))
            by_id = {r["id"]: r for r in rows}
            for uid in uids[:6]:
                r = by_id.get(uid)
                if r:
                    utts.append({"uid": uid, "by": self.disp(r["speaker_id"]),
                                 "text": (r["text"] or "")[:80], "mid": r["meeting_id"]})
        return {"materials": mats, "utterances": utts}

    def _log_near_miss(self, meeting_id, utterance_id, trigger_text, trigger_spk, lane, llm_type, conf, why,
                       reason="", detail=""):
        try:
            db.insert("near_misses", {
                "meeting_id": meeting_id, "utterance_id": utterance_id,
                "by_speaker": self.disp(trigger_spk), "text": (trigger_text or "")[:200],
                "lane": lane, "llm_type": llm_type, "confidence": conf, "why": why,
                "reason": reason, "detail": detail, "created_at": db.now()})
        except Exception:
            log.exception("near-miss log failed")

    def evaluate(self, meeting_id, utterance_id, trigger_text, trigger_spk,
                 transcript_tail, topics_tail, rules=None, lane=""):
        if not alerts_wanted():
            return None
        t0 = time.time()
        prompt = self.build_user_prompt(
            meeting_id, trigger_text, trigger_spk, transcript_tail, topics_tail)
        if rules:
            prompt = ("=== User-defined alert conditions ===\n"
                      + "\n".join(f"- {r['desc']}" for r in rules) + "\n\n" + prompt)
        if lane == "scan":
            prompt += ("\n\nThis periodic scan has no local name or keyword signal. Check whether someone "
                       "awaits the user or the user can contribute specific useful information. Otherwise select NONE.")
        if lane != "name":
            prompt += self._recent_alerts_prompt()
        if lane == "name_fuzzy":
            prompt += ("\n\nA name before an honorific may be a transcription error resembling the user's name. "
                       "Use context to determine whether the user is addressed.")
        src = src_name()
        system = f"{localization.localized_prompt('opportunity', _system_prompt(src), src=src)}\n\n{no_commitment_rule()}"
        native = explain.native_language()
        limits = {"max_tokens": 700, "timeout": 20.0}
        judged = []
        stored, published = [], []  # the alert written for this answer, and whether it went out
        options = {}
        if native:
            system = f"{system}\n\n{explain.instructions('opportunity', native)}"
            limits = {"max_tokens": 1400, "timeout": 30.0}

            tried = []

            def early(head):
                # Show the alert on the original fields; the explanation is still coming.
                if tried or not all(k in head for k in ("type", "confidence", "question", "reply_src", "why")):
                    return False
                tried.append(True)
                try:
                    judged.append(self._judge(head, meeting_id, utterance_id, trigger_text, trigger_spk, lane, t0,
                                              stored, published, explaining=True))
                except Exception:
                    log.exception("engine: early alert failed")
                    if not stored:
                        return False  # nothing was written: judge the whole answer instead
                    if not published:
                        published.append(True)
                        bus.publish(stored[0])
                    judged.append(stored[0])
                return True

            options["early"] = ("ask_native", early)
        try:
            data = self.llm.chat_json(system, prompt, role="opportunity", **limits, **options)
            if not judged and data and ("type" not in data or "confidence" not in data):
                log.warning("engine: reply without verdict (lane=%s, %d fields) — retrying", lane,
                            len(data) if isinstance(data, (dict, list)) else 0)
                data = self.llm.chat_json(system, prompt, role="opportunity", **limits, **options)
        except Exception:
            if not judged:
                raise
            log.warning("engine: explanation did not arrive (lane=%s)", lane, exc_info=True)
            self._complete_explanation(judged[0], {})
            return judged[0]
        if judged:
            if judged[0]:
                self._add_explanation(judged[0], data or {})
            return judged[0]
        if not isinstance(data, dict) or not data:
            # Nothing usable (unreadable, {} or []) is not the same as "no alert needed".
            raise LLMUnavailable("no_usable_answer")
        ev = self._judge(data, meeting_id, utterance_id, trigger_text, trigger_spk, lane, t0)
        if ev and native:
            self._complete_explanation(ev, data)
        return ev

    def _explanation(self, data, reply_src):
        """Checked explanation fields of one answer; empty when not asked for."""
        if not explain.native_language():
            return "", {}
        ask = data.get("ask_native")
        ask = ask.strip()[:300] if isinstance(ask, str) else ""
        names = self._names()
        if not native_text.written_in(ask, explain.native_language(), names):
            ask = ""
        return ask, explain.reply_fields(reply_src, data.get("reply_meaning"), data.get("reply_ruby"), names)

    def _names(self):
        """What may stand in a sentence without saying which language it is in."""
        terms = [t for t in glossary.load() if native_text.is_foreign_term(t)]
        return [*self.speakers.known_names(), *(config.get("my_names") or []), config.get("self_name"), *terms]

    def _store_explanation(self, iv_id, uid, ask="", fields=None, stances=None, **event):
        """Merge into the stored alert and tell the window. Several threads add to
        one alert, so each merges into what is there now. Returns the replies."""
        with self._replies_lock:
            row = db.query_one("SELECT ask_native, replies FROM interventions WHERE id=?", (iv_id,))
            if not row:
                return None
            replies = json.loads(row["replies"] or "{}")
            for stance, reply in (stances or {}).items():
                replies.setdefault(stance, reply)
            for stance, extra in (fields or {}).items():
                replies.setdefault(stance, {}).update(extra)
            ask = ask or row["ask_native"] or ""
            db.execute("UPDATE interventions SET ask_native=?, replies=? WHERE id=?", (ask, db.to_json(replies), iv_id))
            bus.publish({"type": "intervention_update", "iv_id": iv_id, "uid": uid, "ask_native": ask,
                         "replies": replies, **event})
            return replies

    def publish_replies(self, iv_id, uid):
        """The stored replies as they are now, including anything added meanwhile."""
        self._store_explanation(iv_id, uid)

    def _add_explanation(self, ev, data):
        ask, fields = self._explanation(data, ev["reply_src"])
        # The published alert is not edited: another thread may be sending it.
        if ask or fields:
            self._store_explanation(ev["iv_id"], ev["uid"], ask=ask, fields={ev["stance"]: fields})
        self._complete_explanation(ev, data)

    def _complete_explanation(self, ev, data):
        """Ask once more, as a translation, for what the answer lacked or gave in
        another language. The alert is already out and does not wait for this."""
        native = explain.native_language()
        if not ev or not native:
            return
        row = db.query_one("SELECT ask_native, replies FROM interventions WHERE id=?", (ev["iv_id"],))
        if not row:
            return
        reply = json.loads(row["replies"] or "{}").get(ev["stance"]) or {}
        wanted = {}
        if not row["ask_native"]:
            # An explanation given in the meeting language still says what was asked.
            given = data.get("ask_native")
            wanted["ask"] = given if isinstance(given, str) and native_text.written_in(
                given, str(config.get("src_lang") or "ja")) else ev["question"]
        if reply.get("src") and not reply.get("meaning"):
            wanted["meaning"] = reply["src"]
        wanted = {k: v for k, v in wanted.items() if v and v.strip()}
        if wanted:
            threading.Thread(target=self._translate_explanation, args=(ev, native, wanted),
                             daemon=True, name="explain-translate").start()
        elif not row["ask_native"]:
            self._store_explanation(ev["iv_id"], ev["uid"], explaining=False)

    def _translate_explanation(self, ev, native, wanted):
        try:
            got = dict(zip(wanted, native_text.translate(self.llm, list(wanted.values()), native, self._names())))
            fields = {ev["stance"]: {"meaning": got["meaning"]}} if got.get("meaning") else None
            # Whatever is still missing is not coming: the card shows the reason again.
            self._store_explanation(ev["iv_id"], ev["uid"], ask=got.get("ask", ""), fields=fields, explaining=False)
        except Exception as e:
            log.warning("explanation not completed for #%s: %s", ev["iv_id"], describe(e))

    def complete_meanings(self, iv_id, uid):
        """The same for the other attitudes, after they are on screen."""
        native = explain.native_language()
        row = db.query_one("SELECT stance, replies FROM interventions WHERE id=?", (iv_id,))
        if not native or not row:
            return
        replies = json.loads(row["replies"] or "{}")
        wanted = {s: r["src"] for s, r in replies.items() if s != row["stance"] and r.get("src") and not r.get("meaning")}
        if not wanted:
            return
        got = native_text.translate(self.llm, list(wanted.values()), native, self._names())
        fields = {s: {"meaning": text} for s, text in zip(wanted, got) if text}
        if fields:
            self._store_explanation(iv_id, uid, fields=fields)

    def _judge(self, data, meeting_id, utterance_id, trigger_text, trigger_spk, lane, t0,
               stored=None, published=None, explaining=False):
        """Decide whether an answer becomes an alert, and publish it if so.

        `stored` receives the alert as soon as it is written and `published` is
        marked once it has gone out, so a caller can tell how far a failure got."""
        typ = answers.text(data, "type").strip().upper()
        said = answers.number(data, "confidence")
        addressed = lane in self.ADDRESSED_LANES
        typed = typ in KNOWN_TYPES
        if not typed:
            if not any(answers.text(data, f).strip() for f in ("question", "reply_src", "reply_guide")):
                raise LLMUnavailable("no_usable_answer")
            # No verdict: worth a look if the user was spoken to, otherwise nothing to interrupt with.
            typ, said = "CONSIDER" if addressed else "NONE", None
            data = {**data, "question": answers.text(data, "question").strip() or trigger_text}
        if typ == "RESPOND" and lane not in self.DIRECT_LANES:
            typ = "CONSIDER"
        typ0 = typ
        conf = said if said is not None else 1.0 if addressed else 0.0  # none given passes no topic threshold
        why = answers.text(data, "why").strip()
        thr = lambda k: float(config.get(f"{k}_threshold")) + self.lane_bumps.get(lane, 0.0)
        drop = (("llm_none", "") if typed else ("no_verdict", "")) if typ0 == "NONE" else None
        if typ == "RESPOND" and conf < thr("respond"):
            typ = "CONSIDER"
        for k in ("consider", "contribute", "ask"):
            if typ == k.upper() and conf < thr(k):
                drop = ("threshold", f"{conf:.2f} < {thr(k):.2f}")
                typ = "NONE"
        if lane in self.DIRECT_LANES and typ == "CONSIDER":
            typ = "RESPOND"
        if typ == "ASK" and lane not in ("ask_invite", "scan"):
            log.info("engine: lane=%s llm=ASK → ASK only from an invitation, dropped", lane)
            drop = ("ask_no_invite", "")
            typ = "NONE"
        if lane == "name_fuzzy":
            if typ == "RESPOND" and said is not None and said >= 0.9:
                pass
            elif typ in ("RESPOND", "CONSIDER"):
                typ = "CONSIDER"
            elif typ == "NONE" and QUESTION_RE.search(trigger_text or ""):
                typ, conf = "CONSIDER", max(conf, float(config.get("consider_threshold")))
                data.setdefault("question", "")
                if not data.get("question"):
                    data["question"] = trigger_text
                log.info("engine: lane=name_fuzzy llm=NONE but question addressed to a near-homophone → CONSIDER")
        if lane in ("topic_keyword", "problem") and typ == "CONTRIBUTE" and str(data.get("situation", "")).lower() in ("agenda", "report"):
            log.info("engine: lane=%s llm=CONTRIBUTE situation=%s → agenda/report mention, dropped", lane,
                     _for_log(str(data.get("situation", "")).lower(), KNOWN_SITUATIONS))
            drop = ("agenda_report", str(data.get("situation", "")))
            typ = "NONE"
        if lane in ("topic_keyword", "problem") and typ in ("RESPOND", "CONSIDER"):
            if str(data.get("situation", "")).lower() == "problem":
                typ = "CONSIDER"
                log.info("engine: lane=topic_keyword llm=%s situation=problem → CONSIDER", _for_log(typ0, KNOWN_TYPES))
            elif self.lane_bias.get(lane, 0) >= self.RELAX_BIAS and conf >= self.RELAX_CONF:
                typ = "CONSIDER"
                log.info("engine: lane=%s llm=%s situation=%s conf=%.2f → kept by feedback (bias %+d)",
                         lane, _for_log(typ0, KNOWN_TYPES), _for_log(str(data.get("situation", "")).lower(), KNOWN_SITUATIONS),
                         conf, self.lane_bias.get(lane, 0))
            else:
                log.info("engine: lane=topic_keyword llm=%s situation=%s → not about the user, dropped",
                         _for_log(typ, KNOWN_TYPES), _for_log(str(data.get("situation", "")).lower(), KNOWN_SITUATIONS))
                drop = ("not_about_user", str(data.get("situation", "")))
                typ = "NONE"
        by = answers.text(data, "by") or self.disp(trigger_spk)
        if lane == "name":
            now_ = time.time()
            u_now = db.query_one("SELECT start_time FROM utterances WHERE id=?", (utterance_id,))
            t_now = float((u_now or {}).get("start_time") or 0)
            def _gap(r):
                if len(r) > 6 and r[6] is not None:
                    return t_now - r[6]
                return now_ - r[2]
            recent_same = any(len(r) > 5 and r[5] == trigger_spk and 0 <= _gap(r) < self.NAME_REPEAT_SEC for r in self.recent)
            typ = "CONSIDER" if recent_same else "RESPOND"
        _mem = getattr(self, "_last_mem", ([], []))
        def _dbg(shown, reason=""):
            bus.publish({"type": "debug", "kind": "verdict", "at": time.time(), "uid": utterance_id, "lane": lane, "llm": typ0, "conf": round(conf, 2),
                         "situation": str(data.get("situation", "") or ""), "shown": shown, "reason": reason,
                         "ms": int((time.time() - t0) * 1000), "facts": _mem[0], "utts": _mem[1]}, store=False)
        if typ in ("RESPOND", "CONSIDER", "CONTRIBUTE", "ASK") and (
                not config.get("alerts_enabled") or not config.get(f"alert_{typ.lower()}")):
            _dbg("NONE", "disabled in settings")
            log.info("engine: lane=%s llm=%s → %s alerts are turned off in settings", lane, _for_log(typ0, KNOWN_TYPES), typ)
            return None
        if typ not in ("RESPOND", "CONSIDER", "CONTRIBUTE", "ASK"):
            _dbg("NONE", "threshold / lane rule")
            log.info("engine: lane=%s llm=%s conf=%.2f → no alert", lane, _for_log(typ0, KNOWN_TYPES), conf)
            if typ0 in ("RESPOND", "CONSIDER") or lane in ("name", "user_rule") or not typed:
                r, d = drop or ("llm_none", "")
                self._log_near_miss(meeting_id, utterance_id, trigger_text, trigger_spk,
                                    lane, typ0, conf, why, reason=r, detail=d)
            return None
        if isinstance(data.get("reply_guide"), list) and not answers.text(data, "reply_guide") and not answers.text(data, "reply_src"):
            raise LLMUnavailable("no_usable_answer")  # an alert with an empty list and nothing to say
        caps = {"CONTRIBUTE": int(config.get("contribute_max_per_meeting")),
                "ASK": int(config.get("ask_max_per_meeting"))}
        if typ in caps and self.meeting_counts.get(typ, 0) >= caps[typ]:
            log.info("suppressed %s: per-meeting cap %d reached", typ, caps[typ])
            _dbg("NONE", f"cap {caps[typ]}/meeting")
            self._log_near_miss(meeting_id, utterance_id, trigger_text, trigger_spk, lane, typ0, conf, why,
                                reason="cap", detail=f"{caps[typ]}")
            return None
        question = answers.text(data, "question")
        if lane != "name" and self._dedup(question, by, utterance_id):
            log.info("suppressed duplicate intervention for utt #%s", utterance_id)
            _dbg("NONE", "duplicate")
            self._log_near_miss(meeting_id, utterance_id, trigger_text, trigger_spk, lane, typ0, conf, why,
                                reason="duplicate")
            return None
        u_row = db.query_one("SELECT start_time FROM utterances WHERE id=?", (utterance_id,))
        sources = self._resolve_sources(data, meeting_id)
        u = db.query_one("SELECT ts, start_time, end_time FROM utterances WHERE id=?", (utterance_id,))
        tti_ms = 0
        if u:
            spoke_end = u["ts"] + max(0, (u["end_time"] or 0) - (u["start_time"] or 0))
            tti_ms = max(0, int((time.time() - spoke_end) * 1000))
        stance = str(data.get("stance", "neutral")).lower()
        if stance not in self.STYLES:
            stance = "neutral"
        replies = {stance: {"guide": answers.text(data, "reply_guide"), "guide_src": answers.text(data, "reply_guide_src"),
                            "src": answers.text(data, "reply_src"), "out": answers.text(data, "reply_out")}}
        ask_native, explained = self._explanation(data, replies[stance]["src"])
        replies[stance].update(explained)
        context = answers.strings(data, "context_points")
        ctx_src = answers.strings(data, "context_points_src")
        said_conf = 0 if said is None else said  # 0 is not shown
        iv_id = db.insert("interventions", {
            "meeting_id": meeting_id, "utterance_id": utterance_id, "latency_ms": tti_ms,
            "type": typ, "confidence": said_conf, "urgency": answers.text(data, "urgency") or "normal",
            "by_speaker": by, "question": question, "question_src": answers.text(data, "question_src"),
            "context": db.to_json(context),
            "context_src": db.to_json(ctx_src),
            "suggested_answer": answers.text(data, "reply_src"),
            "answer_explain": answers.text(data, "reply_out"),
            "reply_guide": answers.text(data, "reply_guide"),
            "reply_guide_src": answers.text(data, "reply_guide_src"),
            "stance": stance, "replies": db.to_json(replies),
            "sources": db.to_json(sources), "why": why, "why_src": answers.text(data, "why_src"), "lane": lane,
            "facts": db.to_json(getattr(self, "_last_facts", []) or []),
            "ask_native": ask_native,
            "created_at": db.now()})
        self.recent.append((question, by, time.time(), utterance_id, answers.text(data, "reply_src"), trigger_spk,
                            float((u_row or {}).get("start_time") or 0) if u_row else None))
        self.meeting_counts[typ] = self.meeting_counts.get(typ, 0) + 1
        if getattr(self, "_last_facts", None):
            try:
                memory.mark_used(self._last_facts)
            except Exception:
                pass
        ev = {"type": "intervention", "iv_id": iv_id, "uid": utterance_id, "kind": typ,
              "confidence": said_conf, "by": by, "question": question, "question_src": answers.text(data, "question_src"),
              "why": why, "why_src": answers.text(data, "why_src"), "lane": lane,
              "context": context, "context_src": ctx_src,
              "reply_src": answers.text(data, "reply_src"),
              "reply_out": answers.text(data, "reply_out"),
              "reply_guide": answers.text(data, "reply_guide"),
              "reply_guide_src": answers.text(data, "reply_guide_src"),
              "stance": stance, "replies": replies, "ask_native": ask_native,
              "sources": sources,
              "latency_ms": int((time.time() - t0) * 1000)}
        if explaining:
            ev["explaining"] = True
        if stored is not None:
            stored.append(ev)
        bus.publish(ev)
        if published is not None:
            published.append(True)
        _dbg(typ)
        log.info("intervention %s conf=%.2f latency=%dms", typ, conf, ev["latency_ms"])
        return ev

    NAME_REPEAT_SEC = 12.0
    DIRECT_LANES = {"name", "user_rule"}
    ADDRESSED_LANES = {"name", "name_fuzzy", "user_rule"}  # the user was spoken to, or asked to be told

    STYLES = {
        "positive": "Positive and cooperative (agree, offer to help, or report progress)",
        "neutral": "Neutral and factual (explain the situation and points to confirm)",
        "negative": "Polite but clear disagreement (decline, explain difficulties, or request a delay)",
    }

    def expand_stances(self, iv_id):
        iv = db.query_one("SELECT * FROM interventions WHERE id=?", (iv_id,))
        if not iv:
            return None
        try:
            replies = json.loads(iv["replies"] or "{}")
        except Exception:
            replies = {}
        missing = [s for s in self.STYLES if s not in replies]
        if not missing:
            return replies
        have = iv["stance"] or next(iter(replies), "neutral")
        cur = replies.get(have, {})
        spec = "; ".join(f'"{s}": {self.STYLES[s]}' for s in missing)
        src = src_name()
        sys_p = (f"You are a meeting communication assistant. The meeting language is {src}. "
                 f"For each of the {len(missing)} remaining attitudes, provide guidance and a spoken example. "
                 f"Attitudes: {spec}. Return only JSON: {{"
                 + ", ".join(f'"{style}": {{"guide": "one or two points in {out_name()}", '
                             f'"src": "spoken example in {src}, at most two sentences"}}' for style in missing) + "}")
        sys_p = f"{sys_p}\n\n{no_commitment_rule()}"
        user_p = (f"Question: {iv['question_src'] or iv['question']}\n"
                  f"Existing ({have}) guidance: {cur.get('guide', '')}\nExisting example: {cur.get('src', '')}")
        native = explain.native_language()
        max_tokens, timeout = 900, 25.0
        if native:
            sys_p = f"{sys_p}\n\n{explain.instructions('stances', native)}"
            max_tokens, timeout = 1800, 45.0
        data = self.llm.chat_json(sys_p, user_p, max_tokens=max_tokens, timeout=timeout, role="answer")
        data = answers.mapping(data, "attitudes")
        added = {}
        for s in missing:
            d = data.get(s)
            # A bare sentence is shown as guidance: nothing says it is one to speak.
            d = {"guide": d} if isinstance(d, (str, list)) else answers.mapping(d, s)
            if answers.text(d, "src") or answers.text(d, "guide"):
                replies[s] = {"guide": answers.text(d, "guide"), "guide_src": answers.text(d, "guide_src"),
                              "src": answers.text(d, "src"), "out": answers.text(d, "out")}
                if native:
                    names = [*self.speakers.known_names(), *(config.get("my_names") or []), config.get("self_name")]
                    replies[s].update(explain.reply_fields(replies[s]["src"], d.get("meaning"), d.get("ruby"), names))
                added[s] = replies[s]
        # Merged: the explanation of the first reply may have been added meanwhile.
        with self._replies_lock:
            row = db.query_one("SELECT replies FROM interventions WHERE id=?", (iv_id,))
            replies = json.loads((row or {}).get("replies") or "{}")
            for s, reply in added.items():
                replies.setdefault(s, reply)
            db.execute("UPDATE interventions SET replies=? WHERE id=?", (db.to_json(replies), iv_id))
        return replies

    def refine(self, iv_id, style):
        iv = db.query_one("SELECT * FROM interventions WHERE id=?", (iv_id,))
        if not iv or style not in self.STYLES:
            return None
        sys_p = (f"You are a meeting communication assistant. Rewrite the guidance and example "
                 f"using this attitude: {self.STYLES[style]}. Return only JSON: "
                 f'{{"reply_guide": "one or two guidance points in {out_name()}", '
                 '"reply_src": "spoken example in the original language, at most two sentences", '
                 f'"reply_out": "example translated into {out_name()}"}}')
        sys_p = f"{sys_p}\n\n{no_commitment_rule()}"
        user_p = (f"Question: {iv['question']}\nCurrent guidance: {iv['reply_guide'] or ''}\nCurrent example: {iv['suggested_answer']}")
        data = self.llm.chat_json(sys_p, user_p, max_tokens=600, role="answer")
        data = answers.mapping(data, "rewrite")
        if not data:
            return None
        out = {"reply_guide": answers.text(data, "reply_guide"), "reply_src": answers.text(data, "reply_src"),
               "reply_out": answers.text(data, "reply_out")}
        db.execute("UPDATE interventions SET reply_guide=?, suggested_answer=?, answer_explain=?, user_action='refined' WHERE id=?",
                   (out["reply_guide"], out["reply_src"], out["reply_out"], iv_id))
        return out

    @staticmethod
    def user_action(iv_id, action):
        db.execute("UPDATE interventions SET user_action=? WHERE id=?", (action, iv_id))
        try:
            row = db.query_one("SELECT facts FROM interventions WHERE id=?", (iv_id,))
            ids = json.loads((row or {}).get("facts") or "[]")
            if ids:
                memory.feedback(ids, {"dismissed": -0.15, "deferred": 0.0}.get(action, 0.2))
        except Exception:
            pass
