"""Runtime webhook resolver: secret wins, guild lookup fills gaps, no URLs logged. Offline (API mocked)."""
import contextlib, io, json, os, unittest
from unittest.mock import patch
from moneyhunter import discord_api as A, flippers, guild_hooks, hub

BOT = "999"
CHANS = [{"id": "11", "type": 0, "name": "under-100"}, {"id": "12", "type": 0, "name": "lego"}, {"id": "13", "type": 4, "name": "🗂️ BY CATEGORY"},
         {"id": "14", "type": 0, "name": "near-misses"}]


def fake(created):
    def call(method, path, body=None, **kw):
        if path == "/users/@me": return {"id": BOT}
        if path.endswith("/channels") and path.startswith("/guilds/"): return CHANS
        if path == "/channels/11/webhooks" and method == "GET":
            return [{"id": "w1", "token": "SECRETTOKEN1", "type": 1, "name": "Flippers Hub", "user": {"id": BOT}},
                    {"id": "w0", "token": "OTHER", "type": 1, "name": "Flippers Hub", "user": {"id": "someone-else"}}]
        if path == "/channels/12/webhooks" and method == "GET": return []
        if path == "/channels/12/webhooks" and method == "POST": created.append(path); return {"id": "w2", "token": "SECRETTOKEN2", "type": 1}
        if path == "/channels/14/webhooks": raise A.DiscordError(403, path)
        raise AssertionError((method, path))
    return call


class Resolver(unittest.TestCase):
    def setUp(self):
        guild_hooks.reset(); self.addCleanup(guild_hooks.reset)

    def env(self, **kw):
        base = {"DISCORD_BOT_TOKEN": "x", "MH_GUILD_LOOKUP": "1", "MONEYHUNTER_WEBHOOKS": json.dumps({"lego": "https://discord.invalid/secret-lego", "verify": "https://discord.invalid/v"})}
        base.update(kw); return patch.dict(os.environ, base)

    def test_secret_wins_lookup_fills_and_reuses_bot_owned_only(self):
        created = []
        out = io.StringIO()
        with self.env(MONEYHUNTER_DISABLE_SEND="0"), patch.object(A, "call", side_effect=fake(created)), contextlib.redirect_stdout(out):
            h = hub.hooks(); h2 = hub.hooks()
            fb = flippers.resolve("under-250")
        self.assertEqual(h["lego"], "https://discord.invalid/secret-lego")                 # explicit secret wins
        self.assertEqual(h["under-100"], "https://discord.com/api/webhooks/w1/SECRETTOKEN1")  # bot-owned reused
        self.assertEqual(created, [])                                                       # lego came from the secret
        self.assertEqual(guild_hooks.SOURCES["lego"], "secret"); self.assertEqual(guild_hooks.SOURCES["under-100"], "guild-lookup")
        self.assertEqual(guild_hooks.SOURCES["near-misses"], "lookup-failed"); self.assertEqual(guild_hooks.SOURCES["tools"], "missing")
        self.assertEqual(fb, ("verify", True))                                             # existing fallback kept
        self.assertEqual(h2["under-100"], h["under-100"])
        self.assertNotIn("SECRETTOKEN", out.getvalue())

    def test_creates_only_on_send_enabled_runs(self):
        created = []
        with self.env(MONEYHUNTER_WEBHOOKS="{}", MONEYHUNTER_DISABLE_SEND="1"), patch.object(A, "call", side_effect=fake(created)):
            h = hub.hooks()
        self.assertNotIn("lego", h); self.assertEqual(created, [])
        guild_hooks.reset(); created = []
        with self.env(MONEYHUNTER_WEBHOOKS="{}", MONEYHUNTER_DISABLE_SEND="0"), patch.object(A, "call", side_effect=fake(created)):
            h = hub.hooks()
        self.assertEqual(h["lego"], "https://discord.com/api/webhooks/w2/SECRETTOKEN2"); self.assertEqual(created, ["/channels/12/webhooks"])
        self.assertEqual(guild_hooks.SOURCES["lego"], "guild-created")

    def test_lookup_failure_keeps_fallbacks_and_disabled_without_token(self):
        with self.env(), patch.object(A, "call", side_effect=A.DiscordError(401, "/users/@me")):
            h = hub.hooks(); fb = flippers.resolve("under-100")
        self.assertEqual(set(h), {"lego", "verify"}); self.assertIn("failed", guild_hooks.STATUS["status"])
        self.assertEqual(fb, ("verify", True))
        guild_hooks.reset()
        with self.env(DISCORD_BOT_TOKEN=""), patch.object(A, "call", side_effect=AssertionError("no API")):
            self.assertEqual(set(hub.hooks()), {"lego", "verify"})

    def test_error_text_never_contains_secrets(self):
        e = A.DiscordError(403, "/channels/1/webhooks")
        self.assertNotIn("token", str(e).lower()); self.assertIn("403", str(e))
