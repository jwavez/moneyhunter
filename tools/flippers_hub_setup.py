#!/usr/bin/env python3
"""Idempotent Flippers Hub Discord layout builder (Discord REST, bot token from env DISCORD_BOT_TOKEN).

  python tools/flippers_hub_setup.py            # dry run: print the plan, change nothing
  python tools/flippers_hub_setup.py --apply    # create/move/permission/topic/webhook
  python tools/flippers_hub_setup.py --verify   # read back the layout and check permissions

Never deletes, renames or archives anything; never posts messages; reuses channels by name and the
bot-owned "Flippers Hub" webhook; prints names and actions only (no ids, tokens or webhook URLs)."""
import argparse, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from moneyhunter import config as C, discord_api as A

G = C.HUB_GUILD_ID
BOT_ONLY_ALLOW = A.VIEW | A.READ_HISTORY | A.ADD_REACTIONS
BOT_ONLY_DENY = A.SEND | A.CREATE_PUBLIC_THREADS | A.CREATE_PRIVATE_THREADS | A.SEND_IN_THREADS
BOT_ALLOW = A.VIEW | A.SEND | A.READ_HISTORY | A.MANAGE_WEBHOOKS | A.EMBED_LINKS | A.ATTACH
MEMBER_ALLOW = A.VIEW | A.SEND | A.READ_HISTORY | A.ADD_REACTIONS

T = {
 "daily-briefing": "One summary a day (after 08:00 UK): flips per budget, best flip, scan health.",
 "under-100": "Qualified flips landing under £100 — needs £10+ profit and 20%+ ROI.",
 "under-250": "Qualified flips £100–£250 — needs £20+ profit and 15%+ ROI.",
 "under-500": "Qualified flips £250–£500 — needs £35+ profit and 12%+ ROI.",
 "under-1000": "Qualified flips £500–£1,000 — needs £60+ profit and 10%+ ROI.",
 "near-misses": "Close, but not yet: positive profit below the tier rule. Watch for a price drop. Not a buy.",
 "price-drops": "Qualified or near-miss items whose retail price just fell 10%+.",
 "fast-movers": "Qualified flips with high eBay demand (many sellers / units sold).",
 "lego": "Mirror of qualified LEGO flips.", "games-consoles": "Mirror of qualified games and consoles flips.",
 "trainers": "Mirror of qualified trainer flips.", "tech": "Mirror of qualified tech flips.",
 "tools": "Mirror of qualified power-tool flips.", "pokemon-tcg": "Mirror of qualified sealed Pokémon TCG flips.",
 "fragrance": "Fragrance research (no buy signals — postage rules restrict perfume).",
 "wins": "Post your completed flips: photo, buy price, sell price, profit.",
 "leaderboard": "Weekly leaderboard (posted automatically).", "flip-chat": "General chat.",
 "diagnostics": "Scan health and counts. Admin only.",
}
# (category, [(channel name, mode)]) — mode: bot | community | readonly | admin | keep (exists, untouched)
LAYOUT = [
 ("🏁 START HERE", [("welcome-how-it-works", "keep"), ("daily-briefing", "bot")]),
 ("💷 DEALS BY BUDGET", [(n, "bot") for n in ("under-100", "under-250", "under-500", "under-1000")]),
 ("🎯 SIGNALS", [(n, "bot") for n in ("near-misses", "price-drops", "fast-movers")]),
 ("🗂️ BY CATEGORY", [(n, "bot") for n in ("lego", "games-consoles", "trainers", "tech", "tools", "pokemon-tcg", "fragrance")]),
 ("🏆 COMMUNITY", [("wins", "community"), ("leaderboard", "readonly"), ("flip-chat", "community")]),
 ("🔧 ADMIN", [("diagnostics", "admin")]),
]
WEBHOOK_MODES = {"bot", "admin"}


def bare(name):  # category name without emoji / punctuation, for matching
    return re.sub(r"[^A-Z0-9 ]", "", name.upper()).strip()


def overwrites(mode, existing, bot_id, cat=False):
    keep = [o for o in existing if o["id"] not in (G, bot_id)]
    if mode in ("bot", "readonly"):
        ev = {"allow": BOT_ONLY_ALLOW, "deny": BOT_ONLY_DENY}
    elif mode == "community":
        ev = {"allow": MEMBER_ALLOW, "deny": 0}
    else:   # admin
        ev = {"allow": 0, "deny": A.VIEW}
    return keep + [{"id": G, "type": 0, "allow": str(ev["allow"]), "deny": str(ev["deny"])},
                   {"id": bot_id, "type": 1, "allow": str(BOT_ALLOW), "deny": "0"}]


def norm(ows):
    return sorted((o["id"], int(o["type"]), int(o["allow"]), int(o["deny"])) for o in ows)


def cat_mode(chans):
    modes = {m for _, m in chans if m != "keep"}
    return "admin" if modes == {"admin"} else "community" if "community" in modes else "bot"


def run(apply):
    me = A.call("GET", "/users/@me")["id"]
    chans = A.call("GET", f"/guilds/{G}/channels")
    cats = {bare(c["name"]): c for c in chans if c["type"] == 4}
    text = {}
    for c in chans:
        if c["type"] == 0: text.setdefault(c["name"], c)
    log = {"created": [], "reused": [], "moved": [], "perms": [], "topics": [], "webhooks_created": [], "webhooks_reused": []}
    say = lambda s: print(("APPLY " if apply else "PLAN  ") + s)
    cat_order = []
    for ci, (cname, items) in enumerate(LAYOUT):
        cat = cats.get(bare(cname))
        cmode = cat_mode(items)
        if cname.endswith("START HERE"):
            cmode = None   # existing START HERE category also holds control-panel: leave its own perms alone
        if cat is None:
            say(f"create category {cname}"); log["created"].append(f"category {cname}")
            if apply:
                cat = A.call("POST", f"/guilds/{G}/channels", {"name": cname, "type": 4,
                             "permission_overwrites": overwrites(cmode or "bot", [], me, cat=True) if cmode in ("admin",) else []})
                time.sleep(0.6)
        else:
            log["reused"].append(f"category {cat['name']}")
            if cmode == "admin" and norm(cat.get("permission_overwrites", [])) != norm(overwrites("admin", cat.get("permission_overwrites", []), me)):
                say(f"set admin-only permissions on category {cat['name']}"); log["perms"].append(f"category {cat['name']}")
                if apply: A.call("PATCH", f"/channels/{cat['id']}", {"permission_overwrites": overwrites("admin", cat.get("permission_overwrites", []), me)}); time.sleep(0.6)
        cat_id = cat["id"] if cat else None
        if cat_id: cat_order.append(cat_id)
        positions = []
        for pi, (name, mode) in enumerate(items):
            ch = text.get(name)
            if ch is None:
                say(f"create #{name} in {cname} ({mode})"); log["created"].append(f"#{name} → {cname}")
                if apply:
                    ch = A.call("POST", f"/guilds/{G}/channels", {"name": name, "type": 0, "parent_id": cat_id, "topic": T.get(name, ""),
                                 "permission_overwrites": overwrites(mode, [], me)})
                    time.sleep(0.6)
            else:
                log["reused"].append(f"#{name}")
                patch = {}
                if ch.get("parent_id") != cat_id:
                    say(f"move #{name} → {cname}"); log["moved"].append(f"#{name} → {cname}"); patch["parent_id"] = cat_id
                if mode != "keep":
                    want = overwrites(mode, ch.get("permission_overwrites", []), me)
                    if norm(want) != norm(ch.get("permission_overwrites", [])):
                        say(f"set {mode} permissions on #{name}"); log["perms"].append(f"#{name} ({mode})"); patch["permission_overwrites"] = want
                    if T.get(name) and (ch.get("topic") or "") != T[name]:
                        say(f"set topic on #{name}"); log["topics"].append(f"#{name}"); patch["topic"] = T[name]
                if patch and apply:
                    if "parent_id" in patch and "permission_overwrites" not in patch:
                        patch["lock_permissions"] = False
                    A.call("PATCH", f"/channels/{ch['id']}", patch); time.sleep(0.6)
            if ch and ch.get("id"): positions.append({"id": ch["id"], "position": pi})
            if mode in WEBHOOK_MODES:
                if ch is None or not ch.get("id"):
                    say(f"create 'Flippers Hub' webhook in #{name}"); log["webhooks_created"].append(f"#{name}"); continue
                url, how = A.hub_webhook(ch["id"], me, create=apply)
                if how == "reused": log["webhooks_reused"].append(f"#{name}")
                else:
                    say(f"create 'Flippers Hub' webhook in #{name}"); log["webhooks_created"].append(f"#{name}")
                    if apply: time.sleep(0.6)
        if apply and positions:
            A.call("PATCH", f"/guilds/{G}/channels", positions); time.sleep(0.6)
    # Put the Flippers Hub categories first; leave every other category in its existing relative order after them.
    if apply and cat_order:
        others = sorted((c for c in A.call("GET", f"/guilds/{G}/channels") if c["type"] == 4 and c["id"] not in cat_order), key=lambda c: c["position"])
        A.call("PATCH", f"/guilds/{G}/channels", [{"id": cid, "position": i} for i, cid in enumerate(cat_order + [c["id"] for c in others])])
    elif not apply:
        say("order categories: Flippers Hub layout first, other categories after (unchanged relative order)")
    return log


def effective(ch, cat, role_everyone_perms, me_roles_perms, bot_id):
    """Effective perms for @everyone (no roles) and the bot on a channel (channel overwrites)."""
    def apply_ows(base, ids):
        p = base
        for o in ch.get("permission_overwrites", []):
            if o["id"] == G: p = (p & ~int(o["deny"])) | int(o["allow"])
        for o in ch.get("permission_overwrites", []):
            if o["id"] in ids and o["id"] != G: p = (p & ~int(o["deny"])) | int(o["allow"])
        return p
    return apply_ows(role_everyone_perms, set()), apply_ows(me_roles_perms, {bot_id})


def verify():
    me = A.call("GET", "/users/@me")["id"]
    roles = {r["id"]: r for r in A.call("GET", f"/guilds/{G}/roles")}
    member = A.call("GET", f"/guilds/{G}/members/{me}")
    every = int(roles[G]["permissions"])
    botp = every
    for r in member.get("roles", []): botp |= int(roles[r]["permissions"])
    admin = bool(botp & (1 << 3))
    chans = A.call("GET", f"/guilds/{G}/channels")
    byid = {c["id"]: c for c in chans}
    text = {c["name"]: c for c in chans if c["type"] == 0}
    ok = True
    for cname, items in LAYOUT:
        incat = lambda c: bare((byid.get(c.get("parent_id")) or {}).get("name", "")) == bare(cname)   # emoji may differ on a reused category
        label = next((c["name"] for c in chans if c["type"] == 4 and bare(c["name"]) == bare(cname)), cname)
        names = [c["name"] for c in sorted((c for c in chans if c["type"] == 0 and incat(c)), key=lambda c: c["position"])]
        print(f"{label}: {', '.join('#' + n for n in names) or '(missing)'}")
        for name, mode in items:
            ch = text.get(name)
            if not ch or not incat(ch):
                ok = False; print(f"  FAIL #{name} not in {cname}"); continue
            if mode == "keep": continue
            ev, bot = effective(ch, None, every, botp, me)
            bot_ok = admin or (bot & A.VIEW and bot & A.SEND)
            checks = {"bot": (ev & A.VIEW and ev & A.ADD_REACTIONS and not ev & A.SEND and not ev & A.CREATE_PUBLIC_THREADS and not ev & A.SEND_IN_THREADS),
                      "readonly": (ev & A.VIEW and not ev & A.SEND), "community": (ev & A.VIEW and ev & A.SEND),
                      "admin": not ev & A.VIEW}[mode]
            hook = "-"
            if mode in WEBHOOK_MODES:
                url, how = A.hub_webhook(ch["id"], me, create=False); hook = "webhook ok" if url else "NO WEBHOOK"
                ok &= bool(url)
            good = bool(checks) and bool(bot_ok)
            ok &= good
            print(f"  {'OK  ' if good else 'FAIL'} #{name:15} {mode:9} everyone view={bool(ev & A.VIEW)} send={bool(ev & A.SEND)} react={bool(ev & A.ADD_REACTIONS)} threads={bool(ev & A.CREATE_PUBLIC_THREADS)} | bot view+send={bool(bot_ok)} | {hook}")
    print("VERIFY", "PASS" if ok else "FAIL")
    return ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true"); ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    if not A.token(): sys.exit("DISCORD_BOT_TOKEN is not set")
    if a.verify: sys.exit(0 if verify() else 1)
    log = run(a.apply)
    print("\nSUMMARY (" + ("applied" if a.apply else "dry run") + ")")
    for k, v in log.items(): print(f"  {k}: {len(v)}" + (f" — {', '.join(v)}" if v else ""))
