"""What the user has been told and has agreed to.

Kept in its own file rather than in config.json: it describes this installation
and this person, so it never travels inside a .deban archive.
"""
import ipaddress
import json
import logging
import os
import tempfile
import threading
from urllib.parse import urlsplit

from . import config

log = logging.getLogger("consent")

_lock = threading.RLock()
_state = None

# Who actually receives the text. Keys are what an acknowledgement is stored under,
# so two endpoints share a key only when the same company receives the data.
_SERVICES = {
    "openai": ("openai", "OpenAI"),
    "anthropic": ("anthropic", "Anthropic"),
    "gemini": ("google", "Google (Gemini)"),
    "grok": ("xai", "xAI (Grok)"),
    "kimi": ("moonshot", "Moonshot AI (Kimi)"),
    "kimi_cn": ("moonshot_cn", "Moonshot AI China (Kimi)"),
    "deepseek": ("deepseek", "DeepSeek"),
    "openrouter": ("openrouter", "OpenRouter"),
    "opencode_chat": ("opencode", "OpenCode Zen"),
    "opencode_responses": ("opencode", "OpenCode Zen"),
    "opencode_messages": ("opencode", "OpenCode Zen"),
}


def _path():
    return config.DATA_DIR / "consent.json"


def _load():
    global _state
    if _state is None:
        try:
            data = json.loads(_path().read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError):
            # Unreadable means unproven, so everything is asked again.
            log.warning("Unable to read consent.json")
            data = {}
        if not isinstance(data, dict):
            data = {}
        notices = data.get("ai_notice")
        _state = {
            "recording_notice_off": data.get("recording_notice_off") is True,
            "voiceprint": data.get("voiceprint") if data.get("voiceprint") in ("granted", "declined") else None,
            "ai_notice": [str(k) for k in notices] if isinstance(notices, list) else [],
        }
    return _state


def _save(patch):
    global _state
    state = {**_load(), **patch}
    config.ensure_dirs()
    fd, temp = tempfile.mkstemp(dir=config.DATA_DIR, prefix="consent-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        os.replace(temp, _path())
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    _state = state


def recording_notice_needed():
    with _lock:
        return not _load()["recording_notice_off"]


def set_recording_notice(on: bool):
    with _lock:
        _save({"recording_notice_off": not on})


def voiceprint_status():
    with _lock:
        return _load()["voiceprint"] or "undecided"


def voiceprint_allowed():
    """Voiceprints may be extracted, stored or compared only after an explicit yes."""
    return voiceprint_status() == "granted"


def set_voiceprint(granted: bool):
    with _lock:
        _save({"voiceprint": "granted" if granted else "declined"})


def is_local_url(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def ai_service(provider: str, base_url: str = ""):
    """The outside party that text would be sent to, or None for a server on this computer."""
    if provider in _SERVICES:
        key, name = _SERVICES[provider]
        return {"key": key, "name": name}
    if is_local_url(base_url):
        return None
    host = (urlsplit(base_url).hostname or "").lower()
    return {"key": f"compatible:{host}", "name": host} if host else None


def ai_allowed(provider: str, base_url: str = ""):
    service = ai_service(provider, base_url)
    if service is None:
        return True
    with _lock:
        return service["key"] in _load()["ai_notice"]


def acknowledge_ai(provider: str, base_url: str = ""):
    service = ai_service(provider, base_url)
    if service is None:
        return
    with _lock:
        seen = _load()["ai_notice"]
        if service["key"] not in seen:
            _save({"ai_notice": [*seen, service["key"]]})
