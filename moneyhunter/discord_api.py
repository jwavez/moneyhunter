"""Minimal Discord REST client (bot token from env DISCORD_BOT_TOKEN). Never logs tokens or webhook URLs."""
import json, os, time, urllib.error, urllib.request

API = "https://discord.com/api/v10"
VIEW, SEND, READ_HISTORY, ADD_REACTIONS = 1 << 10, 1 << 11, 1 << 16, 1 << 6
MANAGE_WEBHOOKS, EMBED_LINKS, ATTACH = 1 << 29, 1 << 14, 1 << 15
CREATE_PUBLIC_THREADS, CREATE_PRIVATE_THREADS, SEND_IN_THREADS = 1 << 35, 1 << 36, 1 << 38
WEBHOOK_NAME = "Flippers Hub"


class DiscordError(Exception):
    def __init__(self, status, path):
        super().__init__(f"Discord API HTTP {status} on {path.split('?')[0]}")   # path never contains secrets
        self.status = status


def token():
    return os.getenv("DISCORD_BOT_TOKEN") or ""


def call(method, path, body=None, timeout=15, tries=5):
    for _ in range(tries):
        req = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": "Bot " + token(), "Content-Type": "application/json",
                                              "User-Agent": "DiscordBot (https://github.com/jwavez/moneyhunter, 1)"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if r.headers.get("X-RateLimit-Remaining") == "0":
                    time.sleep(min(float(r.headers.get("X-RateLimit-Reset-After") or 1), 10))
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            if e.code == 429:
                try: wait = float(json.loads(e.read() or b"{}").get("retry_after", 1))
                except ValueError: wait = 1.0
                time.sleep(min(wait, 30) + 0.25); continue
            if e.code >= 500: time.sleep(1.5); continue
            raise DiscordError(e.code, path) from None
    raise DiscordError(429, path)


def webhook_url(w):
    return f"https://discord.com/api/webhooks/{w['id']}/{w['token']}" if w.get("id") and w.get("token") else None


def hub_webhook(channel_id, bot_id, create=False):
    """(url, 'reused'|'created'|None) for the bot-owned 'Flippers Hub' webhook in a channel."""
    for w in call("GET", f"/channels/{channel_id}/webhooks") or []:
        if w.get("name") == WEBHOOK_NAME and (w.get("user") or {}).get("id") == bot_id and w.get("type") == 1 and webhook_url(w):
            return webhook_url(w), "reused"
    if not create: return None, None
    w = call("POST", f"/channels/{channel_id}/webhooks", {"name": WEBHOOK_NAME})
    return webhook_url(w), "created"
