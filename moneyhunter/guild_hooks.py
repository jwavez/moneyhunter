"""Runtime webhook resolver for Flippers Hub channels.

For any Flippers Hub channel key missing from MONEYHUNTER_WEBHOOKS, find the channel by name in the
configured guild (bot token) and use its bot-owned "Flippers Hub" webhook. Explicit secret entries
always win. The webhook is created only on send-enabled runs. Results are cached for the process.
Nothing here ever prints a URL or token."""
import os
from . import config as C

_CACHE = None
SOURCES = {}     # key -> 'secret' | 'guild-lookup' | 'guild-created' | 'missing' | 'lookup-failed'
STATUS = {"status": "not_run"}


def enabled():
    return bool(os.getenv("DISCORD_BOT_TOKEN")) and bool(getattr(C, "HUB_GUILD_ID", "")) and os.getenv("MH_GUILD_LOOKUP", "1") != "0"


def channel_name(key):
    return C.HUB_CHANNEL_NAMES.get(key, key)


def resolve(secret_hooks):
    """Dict of key -> url for Flippers Hub keys not in the secret (cached per process)."""
    global _CACHE
    if _CACHE is not None: return _CACHE
    _CACHE = {}
    from .flippers import CHANNELS
    for k in CHANNELS: SOURCES[k] = "secret" if secret_hooks.get(k) else "missing"
    missing = [k for k in CHANNELS if not secret_hooks.get(k)]
    if not missing or not enabled():
        STATUS.update(status="skipped" if missing else "not_needed"); return _CACHE
    from . import discord_api as A
    create = os.getenv("MONEYHUNTER_DISABLE_SEND") != "1"
    try:
        me = A.call("GET", "/users/@me")["id"]
        chans = [c for c in A.call("GET", f"/guilds/{C.HUB_GUILD_ID}/channels") if c.get("type") == 0]
        by_name = {}
        for c in chans: by_name.setdefault(c["name"], c)
        for k in missing:
            c = by_name.get(channel_name(k))
            if not c: continue
            try:
                url, how = A.hub_webhook(c["id"], me, create=create)
            except A.DiscordError:
                SOURCES[k] = "lookup-failed"; continue
            if url:
                _CACHE[k] = url; SOURCES[k] = "guild-created" if how == "created" else "guild-lookup"
        STATUS.update(status="ok", create_allowed=create)
    except Exception as exc:   # keep existing fallbacks
        STATUS.update(status=f"failed ({type(exc).__name__})")
        for k in missing: SOURCES[k] = "lookup-failed"
    return _CACHE


def merged(secret_hooks):
    out = dict(secret_hooks)
    for k, v in resolve(secret_hooks).items(): out.setdefault(k, v)
    return out


def reset():
    global _CACHE
    _CACHE = None; SOURCES.clear(); STATUS.clear(); STATUS["status"] = "not_run"
