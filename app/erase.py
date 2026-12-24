"""Removing what is left of something the user erased for good.

A meeting or document also lives on in places of its own: the digest a follow-up
meeting carries, the sources quoted by alerts, the list of documents of a
meeting, and the brief that was saved to the library. These go with it, both in
the live tables and inside items that are still in Recently deleted. What a model
restated in its own words elsewhere cannot be told apart and stays.
"""
import json
import logging
import re

from . import config, db

log = logging.getLogger("erase")

# The library entry made from the brief typed when a meeting starts.
BRIEF_NAME = re.compile(r"会议简介 \d\d-\d\d \d\d:\d\d")


def _trash():
    for row in db.query("SELECT id, kind, ref_id, payload FROM trash"):
        yield row, json.loads(row["payload"])


def _save(row, payload):
    db.execute("UPDATE trash SET payload=? WHERE id=?", (json.dumps(payload, ensure_ascii=False), row["id"]))


def _filtered_sources(text, keep_material, keep_utterance):
    """The sources of an alert without the rejected entries, or None if nothing changes."""
    try:
        sources = json.loads(text or "")
        materials = [m for m in sources.get("materials") or [] if keep_material(m)]
        utterances = [u for u in sources.get("utterances") or [] if keep_utterance(u)]
    except (ValueError, TypeError, AttributeError):
        return None
    if materials == (sources.get("materials") or []) and utterances == (sources.get("utterances") or []):
        return None
    return json.dumps({"materials": materials, "utterances": utterances}, ensure_ascii=False)


def _filter_sources(keep_material=lambda m: True, keep_utterance=lambda u: True):
    for row in db.query("SELECT id, sources FROM interventions WHERE sources != ''"):
        text = _filtered_sources(row["sources"], keep_material, keep_utterance)
        if text is not None:
            db.execute("UPDATE interventions SET sources=? WHERE id=?", (text, row["id"]))
    for row, payload in _trash():
        changed = False
        for alert in payload.get("interventions", []):
            text = _filtered_sources(alert.get("sources"), keep_material, keep_utterance)
            if text is not None:
                alert["sources"], changed = text, True
        if changed:
            _save(row, payload)


def _unlink_documents(rejected):
    """Drop meetings' references to documents for which rejected(id) is true."""
    for row in db.query("SELECT DISTINCT context_id FROM meeting_contexts"):
        if rejected(row["context_id"]):
            db.execute("DELETE FROM meeting_contexts WHERE context_id=?", (row["context_id"],))
    for row, payload in _trash():
        links = payload.get("meeting_contexts", [])
        kept = [link for link in links if not rejected(link.get("context_id"))]
        if kept != links:
            payload["meeting_contexts"] = kept
            _save(row, payload)


def _forget_followed(rejected):
    """Clear what follow-up meetings carry over from meetings for which rejected(id) is true."""
    for row in db.query("SELECT id, prev_meeting_id FROM meetings WHERE prev_meeting_id IS NOT NULL"):
        if rejected(row["prev_meeting_id"]):
            db.execute("UPDATE meetings SET series_digest='', prev_meeting_id=NULL WHERE id=?", (row["id"],))
    for row, payload in _trash():
        changed = False
        for meeting in payload.get("meetings", []):
            if meeting.get("prev_meeting_id") is not None and rejected(meeting["prev_meeting_id"]):
                meeting["series_digest"], meeting["prev_meeting_id"], changed = "", None, True
        if changed:
            _save(row, payload)


def _document_in_use(cid):
    if db.query_one("SELECT 1 x FROM meeting_contexts WHERE context_id=?", (cid,)):
        return True
    return any(link.get("context_id") == cid
               for _row, payload in _trash() for link in payload.get("meeting_contexts", []))


def forget_document(cid):
    _unlink_documents(lambda other: other == cid)
    _filter_sources(keep_material=lambda m: m.get("id") != cid)


def _erase_brief(cid):
    """Delete the saved brief of an erased meeting, unless another meeting uses it."""
    context = db.query_one("SELECT name, type FROM contexts WHERE id=?", (cid,))
    trashed = None
    if context is None:  # the user may have moved it to Recently deleted already
        for row, payload in _trash():
            if row["kind"] == "context" and row["ref_id"] == cid:
                trashed, context = row, (payload.get("contexts") or [None])[0]
    if not context or context["type"] != "text" or not BRIEF_NAME.fullmatch(context["name"]) or _document_in_use(cid):
        return
    if trashed:
        db.execute("DELETE FROM trash WHERE id=?", (trashed["id"],))
    else:
        db.execute("DELETE FROM contexts WHERE id=?", (cid,))
    forget_document(cid)


def forget_meeting(mid, removed, speakers=None):
    """`removed` is what was held of the meeting: its rows by table name."""
    _forget_followed(lambda other: other == mid)
    _filter_sources(keep_utterance=lambda u: u.get("mid") != mid)
    for link in removed.get("meeting_contexts", []):
        _erase_brief(link.get("context_id"))
    # Voices that were never named and appear nowhere else.
    theirs = {u.get("speaker_id") for u in removed.get("utterances", [])}
    elsewhere = {u.get("speaker_id") for _row, payload in _trash() for u in payload.get("utterances", [])}
    for sid in theirs - elsewhere:
        if db.query_one("""SELECT 1 x FROM speakers WHERE id=? AND COALESCE(name, '')=''
                           AND id NOT IN (SELECT speaker_id FROM utterances)""", (sid,)):
            if speakers is not None:
                speakers.remove(sid)
            else:
                db.execute("DELETE FROM speakers WHERE id=?", (sid,))


def _sweep():
    """Leftovers of things erased by earlier versions."""
    meetings = {r["id"] for r in db.query("SELECT id FROM meetings")}
    documents = {r["id"] for r in db.query("SELECT id FROM contexts")}
    utterances = {r["id"] for r in db.query("SELECT id FROM utterances")}
    for row, payload in _trash():
        meetings |= {m.get("id") for m in payload.get("meetings", [])}
        documents |= {c.get("id") for c in payload.get("contexts", [])}
        utterances |= {u.get("id") for u in payload.get("utterances", [])}
    _forget_followed(lambda mid: mid not in meetings)
    _unlink_documents(lambda cid: cid not in documents)
    _filter_sources(keep_material=lambda m: m.get("id") in documents,
                    keep_utterance=lambda u: u.get("mid") in meetings if u.get("mid") is not None
                    else u.get("uid") in utterances)
    # Briefs saved for meetings that are gone. They go to Recently deleted, not
    # away: this runs without the user asking.
    from . import trash
    for row in db.query("SELECT id, name FROM contexts WHERE type='text'"):
        if BRIEF_NAME.fullmatch(row["name"]) and not _document_in_use(row["id"]):
            trash.trash_context(row["id"])


def clean_up_after_earlier_versions():
    """Once: clear old leftovers and rewrite the database without its deleted data.
    Tried again at the next start if it could not finish."""
    marker = config.DATA_DIR / "erased-data-cleared"
    if marker.exists():
        return True
    try:
        _sweep()
        if not db.compact():
            return False
        marker.write_text("1")
    except Exception:
        log.exception("could not clear deleted data")
        return False
    return True
