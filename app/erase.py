"""Removing what is left of something the user erased for good.

A meeting or document also lives on in places of its own: the digest a follow-up
meeting carries, the sources quoted by alerts, the list of documents of a
meeting, and the brief that was saved to the library. These go with it, both in
the live tables and inside items that are still in Recently deleted. What a model
restated in its own words elsewhere cannot be told apart and stays.

The sources quoted by an alert hold ids of documents and meetings. Imports made
by earlier versions kept the other computer's ids there, so an id is trusted only
for alerts raised on this computer and for imports that renumbered it. For the
rest, an entry is dropped when what it quotes is in the erased item and nowhere
else. When in doubt, things are kept.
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


def _raised_here():
    """Meetings whose alerts were raised on this computer: only a meeting recorded
    here has a usage record of an alert request, and imports never bring one."""
    return {r["meeting_id"] for r in db.query("SELECT DISTINCT meeting_id FROM llm_calls WHERE role='opportunity'")}


def _filtered_sources(text, drop_material, drop_quote, local):
    """The sources of an alert without the dropped entries, or None if nothing changes."""
    try:
        sources = json.loads(text or "")
        local = local or bool(sources.get("renumbered"))
        materials = [m for m in sources.get("materials") or [] if not drop_material(m, local)]
        quotes = [u for u in sources.get("utterances") or [] if not drop_quote(u, local)]
    except (ValueError, TypeError, AttributeError):
        return None
    if materials == (sources.get("materials") or []) and quotes == (sources.get("utterances") or []):
        return None
    return json.dumps({**sources, "materials": materials, "utterances": quotes}, ensure_ascii=False)


def _filter_sources(drop_material=lambda m, local: False, drop_quote=lambda u, local: False):
    """`local` tells the callbacks whether the ids in that alert can be trusted."""
    here = _raised_here()
    for row in db.query("SELECT id, meeting_id, sources FROM interventions WHERE sources != ''"):
        text = _filtered_sources(row["sources"], drop_material, drop_quote, row["meeting_id"] in here)
        if text is not None:
            db.execute("UPDATE interventions SET sources=? WHERE id=?", (text, row["id"]))
    for row, payload in _trash():
        changed = False
        for alert in payload.get("interventions", []):
            text = _filtered_sources(alert.get("sources"), drop_material, drop_quote, alert.get("meeting_id") in here)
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


def forget_document(cid, name="", chunks=()):
    """`name` and `chunks` let quotes be recognised where the id cannot be trusted."""
    def quoted(material, local):
        if local and material.get("id") is not None:
            return material["id"] == cid
        snippet = material.get("snippet") or ""
        if material.get("name") != name or not snippet or not any(snippet in chunk for chunk in chunks):
            return False
        return not db.query_one("""SELECT 1 x FROM context_chunks k JOIN contexts c ON c.id = k.context_id
                                   WHERE c.name=? AND c.id != ? AND instr(k.text, ?) > 0""", (name, cid, snippet))

    _unlink_documents(lambda other: other == cid)
    _filter_sources(drop_material=quoted)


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
        chunks = [c["text"] for c in json.loads(db.query_one("SELECT payload FROM trash WHERE id=?", (trashed["id"],))["payload"]).get("context_chunks", [])]
        db.execute("DELETE FROM trash WHERE id=?", (trashed["id"],))
    else:
        chunks = [r["text"] for r in db.query("SELECT text FROM context_chunks WHERE context_id=?", (cid,))]
        db.execute("DELETE FROM contexts WHERE id=?", (cid,))
    forget_document(cid, context["name"], chunks)


def forget_meeting(mid, removed, speakers=None):
    """`removed` is what was held of the meeting: its rows by table name."""
    _forget_followed(lambda other: other == mid)
    said = {(u.get("text") or "")[:80] for u in removed.get("utterances", [])} - {""}

    def quoted(entry, local):
        if local and entry.get("mid") is not None:
            return entry["mid"] == mid
        text = entry.get("text") or ""
        return text in said and not db.query_one("SELECT 1 x FROM utterances WHERE substr(text, 1, 80)=?", (text,))

    _filter_sources(drop_quote=quoted)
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
    """Leftovers of things erased by earlier versions, only where certain."""
    meetings = {r["id"] for r in db.query("SELECT id FROM meetings")}
    documents = {r["id"] for r in db.query("SELECT id FROM contexts")}
    utterances = {r["id"] for r in db.query("SELECT id FROM utterances")}
    for _row, payload in _trash():
        meetings |= {m.get("id") for m in payload.get("meetings", [])}
        documents |= {c.get("id") for c in payload.get("contexts", [])}
        utterances |= {u.get("id") for u in payload.get("utterances", [])}
    # Follow-up links and document links have always been renumbered on import.
    _forget_followed(lambda mid: mid not in meetings)
    _unlink_documents(lambda cid: cid not in documents)
    # An entry without an id points nowhere on purpose and is not a leftover.
    _filter_sources(drop_material=lambda m, local: local and m.get("id") is not None and m["id"] not in documents,
                    drop_quote=lambda u, local: local and (
                        u["mid"] not in meetings if u.get("mid") is not None
                        else u.get("uid") is not None and u["uid"] not in utterances))
    # Saved briefs that no meeting uses stay: an import can bring one without its
    # meeting, and there is no telling those apart.


def _marker():
    return config.DATA_DIR / "erased-data-cleared"


def needs_clean_up():
    return not _marker().exists()


def clean_up_after_earlier_versions():
    """Once: clear old leftovers and rewrite the database without its deleted data.
    Tried again at the next start if it could not finish."""
    marker = _marker()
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
