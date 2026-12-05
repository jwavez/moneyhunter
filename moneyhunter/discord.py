"""Discord webhook poster. Reads MONEYHUNTER_DISCORD_WEBHOOK; never prints it.
If unset or dry_run=True, prints the embed JSON instead."""
import json, os, time, urllib.request, urllib.error

ENV = "MONEYHUNTER_DISCORD_WEBHOOK"
COLORS = {"A": 0x2ECC71, "B": 0xF1C40F, "R": 0xE74C3C, "T": 0x3498DB}

def post(embeds: list, content: str = "", dry_run: bool = False, components: list = None, url: str = None) -> int:
    url = url or os.getenv(ENV)
    payload=build_payload(embeds,content,components)
    if payload is None:
        print("[discord] HOLD: supported price or required image missing/invalid; no message sent")
        return 0
    if components:url=url and url+("&" if "?" in url else "?")+"with_components=true"
    if dry_run or os.getenv("MONEYHUNTER_DISABLE_SEND") == "1" or not url:
        print(f"[discord] DRY RUN ({'no webhook set' if not url else 'dry-run flag'}): {len(embeds)} embed(s)")
        print(json.dumps(payload, indent=2, ensure_ascii=False)[:4000])
        return 0
    data = json.dumps(payload).encode()
    for _ in range(3):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "moneyhunter/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status
        except urllib.error.HTTPError as e:
            if e.code == 429:   # Discord rate limit: 30 msgs/min per webhook [S]
                time.sleep(float(json.loads(e.read() or b"{}").get("retry_after", 2)))
                continue
            print(f"[discord] HTTP {e.code}")
            return e.code
        except (urllib.error.URLError, TimeoutError, OSError):
            print("[discord] Delivery failed (network/timeout); will retry on a future scan")
            return 0
    return 429


def build_payload(embeds,content="",components=None):
    """The single final serializer used by real sends AND no-send acceptance exports."""
    from .images import publishable
    from . import publication
    from . import product_format as PF
    for e in embeds:
        product=e.get('_mh_product_card') or e.get('_mh_product_category') or (e.get('url') and e.get('title'))
        if product and (not publication.valid_proof(e.get('_mh_price_proof')) or f"£{e['_mh_price_proof']['listing']:.2f}" not in json.dumps({k:v for k,v in e.items() if not k.startswith('_mh_')},ensure_ascii=False)):return None
        visible=json.dumps({k:v for k,v in e.items() if not k.startswith('_mh_')},ensure_ascii=False)
        for r in e.get('_mh_product_rows',[]):
            p=publication.proof(r)
            if not p['ok'] or r.get('url','') not in visible or f"£{p['listing']:.2f}" not in visible:return None
        if PF.reason({'title':e.get('title','')}):return None
        if e.get('_mh_product_category')=='lego' or __import__('re').search(r'\blego\b[^\n]*\b\d{5,6}\b',str(e.get('title',''))+'\n'+str((e.get('author') or {}).get('name','')),__import__('re').I):
            row={'category':'lego','thumb':(e.get('image') or {}).get('url'),'image_status':e.get('_mh_image_status'),
                 'image_verified_url':e.get('_mh_image_verified_url'),'image_verified_until':e.get('_mh_image_verified_until')}
            if not publishable(row):return None
    clean=[]
    for e in embeds[:10]:
        item={k:v for k,v in e.items() if not k.startswith('_mh_')}
        if (e.get('_mh_image_basis') or '').startswith('Reference') and 'reference' not in item.get('description','').lower():item['description']=item.get('description','')+'\nImage: exact-set reference, not proof of listing condition.'
        clean.append(item)
    payload={'username':'MONEYHUNTER','content':content,'embeds':clean,'allowed_mentions':{'parse':[]}}
    if os.getenv('MONEYHUNTER_AVATAR_URL'):payload['avatar_url']=os.environ['MONEYHUNTER_AVATAR_URL']
    if components:payload['components']=components
    return payload


# Discord embed limits [S] discord.com/developers/docs/resources/message#embed-object-embed-limits:
# title 256, description 4096, fields 25 (name 256 / value 1024), footer 2048, author 256,
# and the SUM of all embed text in one message <= 6000; max 10 embeds per message.
EMBED_TOTAL = 6000
MAX_EMBEDS = 10


def clamp(e):
    """Clamp one embed to Discord's per-field limits (keeps _mh_ metadata untouched)."""
    e = dict(e)
    if 'title' in e: e['title'] = str(e['title'])[:256]
    if 'description' in e: e['description'] = str(e['description'])[:4096]
    if e.get('author'): e['author'] = {**e['author'], 'name': str(e['author'].get('name', ''))[:256]}
    if e.get('footer'): e['footer'] = {**e['footer'], 'text': str(e['footer'].get('text', ''))[:2048]}
    if 'fields' in e:
        e['fields'] = [{**f, 'name': str(f.get('name', ''))[:256] or '\u200b', 'value': str(f.get('value', ''))[:1024] or '\u200b'} for f in e['fields'][:25]]
    return e


def embed_chars(e):
    return (len(str(e.get('title', ''))) + len(str(e.get('description', ''))) + len(str((e.get('footer') or {}).get('text', '')))
            + len(str((e.get('author') or {}).get('name', ''))) + sum(len(str(f.get('name', ''))) + len(str(f.get('value', ''))) for f in e.get('fields', [])))


def split_messages(embeds):
    """Group embeds into messages that each fit Discord's 6000-char / 10-embed limits.

    An over-long single embed is trimmed from the END of its description (fields kept), so the
    message is never rejected with HTTP 400. The price-proof check in build_payload still runs
    on each part and holds anything whose supported price text was cut.
    """
    out, cur, size = [], [], 0
    for e in (clamp(x) for x in embeds):
        n = embed_chars(e)
        if n > EMBED_TOTAL:
            over = n - EMBED_TOTAL + 1
            d = str(e.get('description', ''))
            e['description'] = d[:max(0, len(d) - over - 1)] + '…' if over < len(d) else ''
            while embed_chars(e) > EMBED_TOTAL and e.get('fields'):
                e['fields'] = e['fields'][:-1]
            n = embed_chars(e)
        if cur and (size + n > EMBED_TOTAL or len(cur) >= MAX_EMBEDS):
            out.append(cur); cur, size = [], 0
        cur.append(e); size += n
    if cur: out.append(cur)
    return out
