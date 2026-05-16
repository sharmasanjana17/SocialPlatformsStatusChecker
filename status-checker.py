#!/usr/bin/env python3
# ═══════════════════════════════════════════════════════════════════
# Multi-Platform URL Status Checker  —  EXE PORTABLE · TOR · GUI
# Platforms: Instagram · Threads · Facebook · Twitter/X · TikTok
#            Telegram · ShareChat · YouTube (videos + Shorts)
#
# Logic: title/media found = ACTIVE  |  nothing = DOWN
# Tokens stored in config.json (next to .exe) — never touch source code
# Resume: checkpoint.json lets you continue interrupted batches
# ═══════════════════════════════════════════════════════════════════

import asyncio, csv, json, os, re, sys, subprocess, shutil, tarfile
import threading, time, uuid, random, urllib.request
from pathlib import Path
from html import unescape
from typing import Optional
from urllib.parse import urlparse, quote as url_quote

import aiohttp
import pandas as pd
from aiohttp_socks import ProxyConnector

try:
    from stem.control import Controller
    import stem.process
    STEM_OK = True
except ImportError:
    STEM_OK = False

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

if sys.platform == "win32":
    from asyncio import windows_utils
    from functools import wraps
    def _patch():
        orig = windows_utils.PipeHandle.fileno
        @wraps(orig)
        def safe(self):
            try: return orig(self)
            except ValueError: return -1
        windows_utils.PipeHandle.fileno = safe
    _patch()


# ─── PATHS ────────────────────────────────────────────────────────
def _base() -> Path:
    return Path(sys.executable).parent.absolute() if getattr(sys, "frozen", False) \
           else Path(__file__).parent.absolute()

BASE_DIR        = _base()
OUTPUT_FILE     = BASE_DIR / "results.csv"
LOG_FILE        = BASE_DIR / "failed.log"
CONFIG_FILE     = BASE_DIR / "config.json"
CHECKPOINT_FILE = BASE_DIR / "checkpoint.json"
TOR_DIR         = BASE_DIR / "tor_bundle"
TOR_DATA_DIR    = TOR_DIR / "data"
TOR_EXE         = TOR_DIR / "tor" / "tor.exe"
TOR_SOCKS_PORT  = 9050
TOR_CTRL_PORT   = 9051


# ─── CONFIG ───────────────────────────────────────────────────────
_CFG_DEFAULTS = {
    "meta_app_token":     "",
    "telegram_bot_token": "",
    "concurrency":        10,
    "timeout_sec":        30,
    "delay_min":          0.5,
    "delay_max":          1.5,
}

def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return {**_CFG_DEFAULTS, **json.loads(CONFIG_FILE.read_text(encoding="utf-8"))}
        except Exception:
            pass
    return dict(_CFG_DEFAULTS)

def save_config(cfg: dict):
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")

CFG = load_config()

def _meta_token()   -> str:   return CFG.get("meta_app_token", "")
def _tg_token()     -> str:   return CFG.get("telegram_bot_token", "")
def _concurrency()  -> int:   return int(CFG.get("concurrency", 10))
def _timeout_sec()  -> int:   return int(CFG.get("timeout_sec", 30))
def _delay()        -> tuple: return (CFG.get("delay_min", 0.5), CFG.get("delay_max", 1.5))


# ─── CHECKPOINT ───────────────────────────────────────────────────
def load_checkpoint() -> dict:
    if CHECKPOINT_FILE.exists():
        try: return json.loads(CHECKPOINT_FILE.read_text(encoding="utf-8"))
        except Exception: pass
    return {}

def save_checkpoint(done: dict):
    try: CHECKPOINT_FILE.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
    except Exception: pass

def clear_checkpoint():
    try: CHECKPOINT_FILE.unlink(missing_ok=True)
    except Exception: pass


# ─── TOR ──────────────────────────────────────────────────────────
class TorManager:
    def __init__(self):
        self.process = None
        self.ready   = False
        self._log_cb = None

    def set_log(self, fn): self._log_cb = fn
    def _info(self, m):
        if self._log_cb: self._log_cb(m)
        else: print(m)

    def _find_tor(self) -> Optional[Path]:
        if TOR_EXE.exists(): return TOR_EXE
        w = shutil.which("tor")
        return Path(w) if w else None

    def _download_tor(self):
        self._info("⬇️  Downloading Tor (one-time setup)…")
        TOR_DIR.mkdir(parents=True, exist_ok=True)
        try:
            html = urllib.request.urlopen("https://dist.torproject.org/torbrowser/", timeout=10).read().decode()
            versions = re.findall(r'href="(\d+\.\d+\.\d+)/"', html)
            ver = sorted(versions)[-1] if versions else "15.0.1"
        except Exception:
            ver = "15.0.1"
        url = f"https://dist.torproject.org/torbrowser/{ver}/tor-expert-bundle-windows-x86_64-{ver}.tar.gz"
        tgz = TOR_DIR / "tor.tar.gz"
        urllib.request.urlretrieve(url, tgz)
        self._info("📦 Extracting…")
        with tarfile.open(tgz, "r:gz") as tf:
            tf.extractall(TOR_DIR)
        tgz.unlink(missing_ok=True)

    def start(self):
        self._info("🧅 Starting Tor…")
        _no_win = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        try:
            subprocess.run(["taskkill", "/F", "/IM", "tor.exe", "/T"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_no_win)
            time.sleep(1)
        except Exception: pass

        tor_exe = self._find_tor()
        if not tor_exe:
            try: self._download_tor(); tor_exe = self._find_tor()
            except Exception as e: self._info(f"❌ Download failed: {e}"); return
        if not tor_exe: self._info("❌ Tor not found."); return

        self._info(f"✓ Found: {tor_exe}")
        TOR_DATA_DIR.mkdir(parents=True, exist_ok=True)

        g4, g6 = TOR_DIR / "tor" / "geoip", TOR_DIR / "tor" / "geoip6"
        cfg = {
            "SocksPort":            f"{TOR_SOCKS_PORT} IsolateSOCKSAuth",
            "ControlPort":          str(TOR_CTRL_PORT),
            "CookieAuthentication": "1",
            "DataDirectory":        str(TOR_DATA_DIR.resolve()),
            "MaxCircuitDirtiness":  "60",
            "NewCircuitPeriod":     "30",
            "CircuitBuildTimeout":  "10",
            "AvoidDiskWrites":      "1",
            "GeoIPFile":            str(g4.resolve()) if g4.exists() else "0",
            "GeoIPv6File":          str(g6.resolve()) if g6.exists() else "0",
        }

        if STEM_OK:
            try:
                def _msg(line):
                    if "Bootstrapped 100%" in line: self._info("✅ Tor ready — stream isolation ON")
                    elif "Bootstrapped" in line:
                        m = re.search(r"Bootstrapped (\d+)%", line)
                        if m: self._info(f"🔄 Bootstrapping {m.group(1)}%")
                self.process = stem.process.launch_tor_with_config(
                    tor_cmd=str(tor_exe), config=cfg,
                    take_ownership=True, init_msg_handler=_msg)
                self.ready = True; return
            except Exception as e:
                self._info(f"⚠️  stem error: {e} — subprocess fallback")

        torrc = TOR_DIR / "torrc"
        torrc.write_text("\n".join(f"{k} {v}" for k, v in cfg.items()))
        self.process = subprocess.Popen([str(tor_exe), "-f", str(torrc)],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        **_no_win)
        self._info("🔄 Bootstrapping (20 s)…")
        time.sleep(20)
        self.ready = True
        self._info("✅ Tor ready")

    def get_connector(self):
        if not self.ready: return aiohttp.TCPConnector(ssl=False)
        uid = uuid.uuid4().hex[:10]
        return ProxyConnector.from_url(f"socks5://{uid}:x@127.0.0.1:{TOR_SOCKS_PORT}", ssl=False)

    def rotate_ip(self):
        if not self.ready: return
        try:
            if STEM_OK:
                with Controller.from_port(port=TOR_CTRL_PORT) as c:
                    c.authenticate(); c.signal("NEWNYM")
        except Exception: pass

    def stop(self):
        if self.process:
            try: self.process.kill()
            except Exception: pass


# ─── PLATFORM DETECTION ───────────────────────────────────────────
def detect_platform(url: str) -> str:
    d = urlparse(url).netloc.lower()
    if "instagram.com" in d:                                    return "instagram"
    if "threads.net" in d:                                      return "threads"
    if "facebook.com" in d or "fb.com" in d or "fb.watch" in d: return "facebook"
    if "twitter.com" in d or "x.com" in d:                     return "twitter"
    if "tiktok.com" in d:                                       return "tiktok"
    if "t.me" in d or "telegram.me" in d or "telegram.org" in d: return "telegram"
    if "sharechat.com" in d or "moj.app" in d:                 return "sharechat"
    if "youtube.com" in d or "youtu.be" in d:                  return "youtube"
    return "unknown"

PLATFORM_ICON = {
    "instagram": "📷", "threads": "🧵", "facebook": "👥", "twitter": "🐦",
    "tiktok": "🎵", "telegram": "✈️", "sharechat": "🟠", "youtube": "▶️", "unknown": "❓",
}
STATUS_EMOJI = {"ACTIVE": "✅", "DOWN": "❌", "ERROR": "⚠️"}

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
]

_FBBOT_UA = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"
_GBOT_UA  = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"

_CDN_ACTIVE = (
    "scontent", "cdninstagram", "fbcdn.net", "twimg.com", "pbs.twimg",
    "tiktokcdn", "muscdn", "cdn.telegram", "cdn1.telegram",
    "sharechat-prod", "moj-p-prod", "ggpht.com", "ytimg.com",
)


# ─── HTTP HELPERS ─────────────────────────────────────────────────
def _ua() -> str: return random.choice(USER_AGENTS)
def _to() -> aiohttp.ClientTimeout: return aiohttp.ClientTimeout(total=_timeout_sec())

def _hdrs(ref="https://www.google.com/") -> dict:
    return {
        "User-Agent": _ua(),
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate",
        "Referer": ref, "Cache-Control": "max-age=0",
        "Upgrade-Insecure-Requests": "1",
    }

def _embed_hdrs(ref="https://www.google.com/") -> dict:
    return {
        "User-Agent": _ua(),
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate",
        "Referer": ref, "Cache-Control": "max-age=0",
        "Sec-Fetch-Dest": "iframe", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "cross-site",
    }

async def _fetch_direct(url: str, headers: dict) -> tuple[str, int, str]:
    try:
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=False)) as s:
            async with s.get(url, headers=headers, timeout=_to(), allow_redirects=True) as r:
                return await r.text(errors="replace"), r.status, str(r.url)
    except Exception:
        return "", 0, url

async def _fetch_tor(url: str, tor: TorManager, headers: dict) -> tuple[str, int, str]:
    try:
        async with aiohttp.ClientSession(connector=tor.get_connector()) as s:
            async with s.get(url, headers=headers, timeout=_to(), allow_redirects=True) as r:
                return await r.text(errors="replace"), r.status, str(r.url)
    except Exception:
        return "", 0, url

def _cdn(u: str) -> bool: return any(p in u for p in _CDN_ACTIVE)

def _root_redirect(orig: str, final: str) -> bool:
    try:
        o, f = urlparse(orig), urlparse(final)
        if o.netloc != f.netloc: return False
        return f.path.rstrip("/") in ("", "/home", "/explore")
    except Exception: return False

_DOWN_SIGS = [
    "sorry, this page isn't available", "this page isn't available",
    "the link you followed may be broken", "the post may have been removed",
    "content is no longer available", "this content isn't available",
    "page not found", "post not found", "video not found", "doesn't exist",
    "has been removed", "was deleted", "account suspended",
    "this video has been removed", "no longer available", "content removed",
]
def _is_down_html(html: str) -> bool:
    hl = html.lower()
    return any(s in hl for s in _DOWN_SIGS)


# ─── OG / META TAG PARSER ─────────────────────────────────────────
def get_og(html: str, prop: str) -> str:
    patterns = [
        rf'<meta\s[^>]*property=["\']og:{prop}["\']\s[^>]*content=["\']([^"\']*)["\']',
        rf'<meta\s[^>]*content=["\']([^"\']*)["\'][^>]*property=["\']og:{prop}["\']',
        rf'<meta\s[^>]*name=["\']twitter:{prop}["\']\s[^>]*content=["\']([^"\']*)["\']',
        rf'<meta\s[^>]*content=["\']([^"\']*)["\'][^>]*name=["\']twitter:{prop}["\']',
        rf'property="og:{prop}"[^>]*content="([^"]*)"',
        rf'content="([^"]*)"[^>]*property="og:{prop}"',
    ]
    for pat in patterns:
        m = re.search(pat, html, re.IGNORECASE | re.DOTALL)
        if m:
            v = unescape(m.group(1).strip())
            if v: return v
    if prop == "title":
        m = re.search(r"<title[^>]*>([^<]+)</title>", html, re.IGNORECASE)
        if m: return unescape(m.group(1).strip())
    return ""

def _sanitize_url(url: str) -> str:
    for ch in ('﻿','​','‌','‍','‎','‏','­','⁠'):
        url = url.replace(ch, '')
    return ''.join(c for c in url if c.isprintable() or c == '\t').strip()

def _ig_code(url: str) -> Optional[str]:
    m = re.search(r"/(?:p|reel|tv|reels)/([A-Za-z0-9_\-]+)", url)
    return m.group(1) if m else None

def _strip_tags(html: str) -> str:
    c = re.sub(r'<script[^>]*>[\s\S]*?</script>', '', html, flags=re.IGNORECASE)
    c = re.sub(r'<style[^>]*>[\s\S]*?</style>', '', c, flags=re.IGNORECASE)
    c = re.sub(r'<[^>]+>', ' ', c)
    return re.sub(r'\s+', ' ', c).strip()

def _has_media(html: str) -> bool:
    pats = [
        r'<video[^>]+src=["\']https?://',
        r'<video[^>]+poster=["\']https?://',
        r'property=["\']og:video["\'][^>]*content=["\']https?://',
        r'content=["\']https?://[^"\']+["\'][^>]*property=["\']og:video["\']',
        r'name=["\']twitter:player["\'][^>]*content=["\']https?://',
        r'class="[^"]*EmbedMedia[^"]*"',
        r'<img[^>]+src=["\']https?://(?:scontent|cdninstagram)',
        r'"video_url"\s*:\s*"https?://',
        r'"video_versions"\s*:',
        r'https?://scontent[a-z0-9\-]+\.[a-z]+\.(?:fbcdn|cdninstagram)\.net[^"\'>\s]*\.(?:mp4|jpg)',
    ]
    return any(re.search(p, html, re.IGNORECASE) for p in pats)

def _has_likes(html: str) -> bool:
    return bool(re.search(r'\d[\d,.]*\s*(?:likes?)', _strip_tags(html), re.IGNORECASE))

def _embed_down(html: str) -> bool:
    hl = html.lower()
    for s in ["the link to this photo or video may be broken",
              "the post may have been removed", "sorry, this page isn't available",
              "page not found", "this content isn't available"]:
        if s in hl: return True
    return False

def _ig_title(text: str) -> str:
    m = re.search(r'"([^"]{3,60})"', text)
    if m:
        c = m.group(1).strip()
        if c.lower() not in ("instagram","view profile","visit instagram","like","comment","share","save"):
            return c
    m = re.search(r'([a-zA-Z0-9_.]+)\s*·\s*\d+\s*posts', text)
    if m: return f"@{m.group(1)}"
    m = re.search(r'(\d[\d,.]*\s*(?:likes?))', text, re.IGNORECASE)
    if m: return m.group(1).strip()
    return "Instagram Post"

async def _og_title(url: str, tor: TorManager, generic: set) -> str:
    """Generic OG-tag title fetch via Tor. Never calls _is_down_html (JS bundles cause false DOWN)."""
    html, code, final = await _fetch_tor(url, tor, _hdrs())
    if code in (404, 410) or _root_redirect(url, final): return ""
    og_v = get_og(html, "video");  og_i = get_og(html, "image")
    og_t = get_og(html, "title");  og_d = get_og(html, "description")
    if og_v and og_v.startswith("http"): return og_t or og_d or "Video"
    if og_i and _cdn(og_i):             return og_t or og_d or "Content"
    if og_t and og_t.lower() not in generic: return og_t
    if og_d and og_d.lower() not in generic and len(og_d) > 10: return og_d
    return ""


# ─── META OEMBED API ──────────────────────────────────────────────
async def _meta_oembed(url: str, endpoint: str) -> Optional[dict]:
    if not _meta_token(): return None
    api = (f"https://graph.facebook.com/v19.0/{endpoint}"
           f"?url={url_quote(url, safe='')}&access_token={_meta_token()}&format=json")
    try:
        text, code, _ = await _fetch_direct(api, {"Accept": "application/json", "User-Agent": _ua()})
        if code == 200:
            d = json.loads(text)
            return {"status": "ACTIVE", "title": (d.get("title") or d.get("author_name") or "Post")[:80]}
        if code in (400, 404):
            try:
                ec = json.loads(text).get("error", {}).get("code", 0)
                if ec in (100, 803): return {"status": "DOWN",  "title": ""}
                if ec == 190:        return None
            except Exception: pass
    except Exception: pass
    return None


# ─── TELEGRAM BOT API ─────────────────────────────────────────────
async def _tg_api_check(url: str) -> Optional[dict]:
    if not _tg_token(): return None
    parsed = urlparse(url)
    parts  = [p for p in parsed.path.strip("/").split("/") if p and p != "s"]
    if len(parts) < 2: return None
    channel = parts[0]
    try: msg_id = int(parts[1])
    except ValueError: return None

    base = f"https://api.telegram.org/bot{_tg_token()}"
    try:
        ct, cc, _ = await _fetch_direct(f"{base}/getChat?chat_id=%40{channel}",
                                        {"Accept": "application/json", "User-Agent": _ua()})
        if cc != 200: return {"status": "DOWN", "title": ""}
        cd = json.loads(ct)
        if not cd.get("ok"): return {"status": "DOWN", "title": ""}
        ch_title = cd["result"].get("title", channel)
        chat_id  = cd["result"]["id"]

        mt, mc, _ = await _fetch_direct(f"{base}/getMe", {"Accept": "application/json", "User-Agent": _ua()})
        if mc != 200: return None
        bot_id = json.loads(mt)["result"]["id"]

        ft, fc, _ = await _fetch_direct(
            f"{base}/forwardMessage?chat_id={bot_id}&from_chat_id={chat_id}"
            f"&message_id={msg_id}&disable_notification=true",
            {"Accept": "application/json", "User-Agent": _ua()})
        fwd = json.loads(ft)
        if fwd.get("ok"):
            fwd_id = fwd["result"]["message_id"]
            await _fetch_direct(f"{base}/deleteMessage?chat_id={bot_id}&message_id={fwd_id}",
                                 {"Accept": "application/json", "User-Agent": _ua()})
            return {"status": "ACTIVE", "title": ch_title[:80]}
        desc = fwd.get("description", "").lower()
        if "not found" in desc or "invalid" in desc or "deleted" in desc:
            return {"status": "DOWN", "title": ""}
    except Exception: pass
    return None


# ═══════════════════════════════════════════════════════════════════
#  PLATFORM CHECKERS
# ═══════════════════════════════════════════════════════════════════

async def check_instagram(url: str, tor: TorManager) -> dict:
    sc = _ig_code(url)
    if not sc: return {"url": url, "status": "DOWN", "title": ""}

    r = await _meta_oembed(url, "instagram_oembed")
    if r: return {"url": url, **r}

    got_404 = False

    async def _try_embed(eu: str, retry=True) -> Optional[str]:
        nonlocal got_404
        html, code, final = await _fetch_tor(eu, tor, _embed_hdrs())
        if code == 429:
            tor.rotate_ip(); await asyncio.sleep(5)
            html, code, final = await _fetch_tor(eu, tor, _embed_hdrs())
        if code == 404: got_404 = True; return None
        down = _embed_down(html) or _root_redirect(eu, final)
        if not down and (_has_media(html) or _has_likes(html)):
            return _ig_title(_strip_tags(html))
        if down and retry:
            tor.rotate_ip(); await asyncio.sleep(2)
            html2, code2, final2 = await _fetch_tor(eu, tor, _embed_hdrs())
            if code2 == 404: got_404 = True; return None
            if not (_embed_down(html2) or _root_redirect(eu, final2)):
                if _has_media(html2) or _has_likes(html2):
                    return _ig_title(_strip_tags(html2))
        return None

    t = await _try_embed(f"https://www.instagram.com/p/{sc}/embed/captioned/")
    if t: return {"url": url, "status": "ACTIVE", "title": t[:80]}

    if not got_404:
        t = await _try_embed(f"https://www.instagram.com/p/{sc}/embed/")
        if t: return {"url": url, "status": "ACTIVE", "title": t[:80]}

    _gen = {"instagram", "instagram – log in", "instagram - log in", ""}

    def _parse_direct(html, code, final):
        if code == 404: return {"url": url, "status": "DOWN", "title": ""}
        if code in (0, 410) or _root_redirect(url, final): return None
        ov = get_og(html, "video"); oi = get_og(html, "image")
        ot = get_og(html, "title"); od = get_og(html, "description")
        if ov and ov.startswith("http"):
            return {"url": url, "status": "ACTIVE", "title": (ot or od or "Instagram Video")[:80]}
        if oi and _cdn(oi):
            return {"url": url, "status": "ACTIVE", "title": (ot or od or "Instagram Post")[:80]}
        if ot and ot.lower() not in _gen:
            return {"url": url, "status": "ACTIVE", "title": ot[:80]}
        if od and od.lower() not in _gen and len(od) > 10:
            return {"url": url, "status": "ACTIVE", "title": od[:80]}
        return None

    fh = {"User-Agent": _FBBOT_UA, "Accept": "text/html,*/*;q=0.8",
          "Accept-Language": "en-US,en;q=0.5", "Accept-Encoding": "gzip, deflate"}
    h, c, f = await _fetch_direct(url, fh)
    res = _parse_direct(h, c, f)
    if res: return res

    if not got_404:
        gh = {"User-Agent": _GBOT_UA, "Accept": "text/html,*/*;q=0.8",
              "Accept-Language": "en-US,en;q=0.5", "Accept-Encoding": "gzip, deflate"}
        h, c, f = await _fetch_direct(url, gh)
        res = _parse_direct(h, c, f)
        if res: return res

    t = await _og_title(url, tor, _gen)
    if t: return {"url": url, "status": "ACTIVE", "title": t[:80]}
    return {"url": url, "status": "DOWN", "title": ""}


async def check_threads(url: str, tor: TorManager) -> dict:
    try:
        txt, code, _ = await _fetch_direct(
            f"https://www.threads.net/oembed?url={url_quote(url, safe='')}",
            {"Accept": "application/json", "User-Agent": _ua()})
        if code == 200:
            d = json.loads(txt)
            return {"url": url, "status": "ACTIVE", "title": (d.get("title") or d.get("author_name") or "Threads Post")[:80]}
        if code == 404: return {"url": url, "status": "DOWN", "title": ""}
    except Exception: pass

    _gen = {"threads", "threads – log in", "threads - log in", ""}

    def _parse(html, code, final):
        if code in (404, 410) or _root_redirect(url, final):
            return {"url": url, "status": "DOWN", "title": ""}
        ov = get_og(html, "video"); oi = get_og(html, "image")
        ot = get_og(html, "title"); od = get_og(html, "description")
        if ov and ov.startswith("http"):
            return {"url": url, "status": "ACTIVE", "title": (ot or od or "Threads Video")[:80]}
        if oi and _cdn(oi):
            title = ot if ot and ot.lower() not in _gen else od or "Threads Post"
            return {"url": url, "status": "ACTIVE", "title": title[:80]}
        if ot and ot.lower() not in _gen: return {"url": url, "status": "ACTIVE", "title": ot[:80]}
        if od and od.lower() not in _gen and len(od) > 10: return {"url": url, "status": "ACTIVE", "title": od[:80]}
        return None

    h, c, f = await _fetch_direct(url, {"User-Agent": _FBBOT_UA, "Accept": "text/html,*/*;q=0.8",
                                         "Accept-Language": "en-US,en;q=0.5", "Accept-Encoding": "gzip, deflate"})
    res = _parse(h, c, f)
    if res: return res

    h, c, f = await _fetch_tor(url, tor, _hdrs())
    if c == 429: tor.rotate_ip(); await asyncio.sleep(5); h, c, f = await _fetch_tor(url, tor, _hdrs())
    res = _parse(h, c, f)
    return res if res else {"url": url, "status": "DOWN", "title": ""}


async def check_facebook(url: str, tor: TorManager) -> dict:
    _gen = {"facebook", "log in to facebook", "facebook – log in or sign up", ""}

    # Attempt 0: oembed_post first (handles reels + posts + videos universally)
    r = await _meta_oembed(url, "oembed_post")
    if r: return {"url": url, **r}

    # Attempt 1: oembed_video as secondary (for /video/ and /watch/ links)
    if "/video" in url or "/watch" in url:
        r = await _meta_oembed(url, "oembed_video")
        if r: return {"url": url, **r}

    # Attempt 2: Facebookbot UA direct — Facebook MUST whitelist its own crawler
    # Same principle as Instagram: Meta serves OG tags to facebookexternalhit UA
    fb_h = {"User-Agent": _FBBOT_UA, "Accept": "text/html,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5", "Accept-Encoding": "gzip, deflate"}
    h, c, f = await _fetch_direct(url, fb_h)
    if c == 404:
        return {"url": url, "status": "DOWN", "title": ""}
    if c not in (0, 410) and not _root_redirect(url, f):
        ov = get_og(h, "video"); oi = get_og(h, "image")
        ot = get_og(h, "title"); od = get_og(h, "description")
        if ov and ov.startswith("http"):
            return {"url": url, "status": "ACTIVE", "title": (ot or od or "Facebook Video")[:80]}
        if oi and _cdn(oi):
            return {"url": url, "status": "ACTIVE", "title": (ot or od or "Facebook Post")[:80]}
        if ot and ot.lower() not in _gen:
            return {"url": url, "status": "ACTIVE", "title": ot[:80]}
        if od and od.lower() not in _gen and len(od) > 10:
            return {"url": url, "status": "ACTIVE", "title": od[:80]}

    # Attempt 3: Plugin embed via Tor (skip for /reel/ — plugin doesn't support that path)
    is_reel = "/reel" in url
    if not is_reel:
        is_vid = "/video" in url or "/watch" in url
        pu = f"https://www.facebook.com/plugins/{'video' if is_vid else 'post'}.php?href={url_quote(url, safe='')}&show_text=true"
        hd = _hdrs()
        h, c, _ = await _fetch_tor(pu, tor, hd)
        if c == 429: tor.rotate_ip(); await asyncio.sleep(5); h, c, _ = await _fetch_tor(pu, tor, hd)
        if c not in (404, 410) and not _is_down_html(h):
            if _has_media(h) or _cdn(h):
                ot = get_og(h, "title")
                return {"url": url, "status": "ACTIVE",
                        "title": (ot if ot and ot.lower() not in _gen else "Facebook Content")[:80]}

    # Attempt 4: OG tags via Tor on direct page
    t = await _og_title(url, tor, _gen)
    if t: return {"url": url, "status": "ACTIVE", "title": t[:80]}
    return {"url": url, "status": "DOWN", "title": ""}


async def check_twitter(url: str, tor: TorManager) -> dict:
    ou  = url.replace("x.com", "twitter.com")
    api = f"https://publish.twitter.com/oembed?url={url_quote(ou, safe='')}&omit_script=true"
    txt, code, _ = await _fetch_direct(api, _hdrs())
    if code == 429:
        await asyncio.sleep(5); txt, code, _ = await _fetch_tor(api, tor, _hdrs())
    if code == 200:
        try:
            d = json.loads(txt)
            if "unavailable" not in d.get("html", "").lower():
                t = d.get("author_name") or d.get("author_url", "").split("/")[-1] or "Tweet"
                return {"url": url, "status": "ACTIVE", "title": t[:80]}
        except Exception:
            return {"url": url, "status": "ACTIVE", "title": "Tweet"}
    _gen = {"x", "twitter", "x / twitter", "post", ""}
    t = await _og_title(url, tor, _gen)
    if t: return {"url": url, "status": "ACTIVE", "title": t[:80]}
    return {"url": url, "status": "DOWN", "title": ""}


async def check_tiktok(url: str, tor: TorManager) -> dict:
    api = f"https://www.tiktok.com/oembed?url={url_quote(url, safe='')}"
    hd  = _hdrs()
    txt, code, _ = await _fetch_direct(api, hd)
    if code in (0, 429) or "tiktok" not in txt.lower()[:50]:
        txt, code, _ = await _fetch_tor(api, tor, hd)
    if code == 429:
        tor.rotate_ip(); await asyncio.sleep(5); txt, code, _ = await _fetch_tor(api, tor, hd)
    if code == 200:
        try:
            d = json.loads(txt)
            t = d.get("title") or d.get("author_name") or "TikTok Video"
            _gen = {"tiktok", "tiktok - make your day", ""}
            return {"url": url, "status": "ACTIVE", "title": (t if t.lower() not in _gen else "TikTok Video")[:80]}
        except Exception:
            return {"url": url, "status": "ACTIVE", "title": "TikTok Video"}
    _gen = {"tiktok", "tiktok - make your day", "tiktok make your day", ""}
    t = await _og_title(url, tor, _gen)
    if t: return {"url": url, "status": "ACTIVE", "title": t[:80]}
    return {"url": url, "status": "DOWN", "title": ""}


async def check_telegram(url: str, tor: TorManager) -> dict:
    r = await _tg_api_check(url)
    if r: return {"url": url, **r}

    parsed = urlparse(url)
    pu = url if parsed.path.startswith("/s/") else f"https://t.me/s{parsed.path}"
    h, c, f = await _fetch_tor(pu, tor, _hdrs())
    if c == 429: tor.rotate_ip(); await asyncio.sleep(5); h, c, f = await _fetch_tor(pu, tor, _hdrs())
    if c in (404, 410) or _root_redirect(pu, f): return {"url": url, "status": "DOWN", "title": ""}

    _gen = {"telegram", "telegram – a new era of messaging", "telegram web", ""}
    hl = h.lower()
    if any(s in hl for s in ["channel not found", "post not found", "message was deleted"]):
        return {"url": url, "status": "DOWN", "title": ""}

    ot = get_og(h, "title"); od = get_og(h, "description"); oi = get_og(h, "image")
    if oi and ("cdn" in oi or "telegram" in oi.lower()):
        title = ot if ot and ot.lower() not in _gen else od or "Telegram Post"
        return {"url": url, "status": "ACTIVE", "title": title[:80]}
    if ot and ot.lower() not in _gen: return {"url": url, "status": "ACTIVE", "title": ot[:80]}
    if od and od.lower() not in _gen and len(od) > 10: return {"url": url, "status": "ACTIVE", "title": od[:80]}
    return {"url": url, "status": "DOWN", "title": ""}


async def check_sharechat(url: str, tor: TorManager) -> dict:
    h, c, f = await _fetch_tor(url, tor, _hdrs())
    if c == 429: tor.rotate_ip(); await asyncio.sleep(5); h, c, f = await _fetch_tor(url, tor, _hdrs())
    if c in (404, 410) or _root_redirect(url, f) or _is_down_html(h):
        return {"url": url, "status": "DOWN", "title": ""}
    _gen = {"sharechat", "sharechat - made in india", "moj", ""}
    hl = h.lower()
    if any(s in hl for s in ["post not found", "content not found", "post removed"]):
        return {"url": url, "status": "DOWN", "title": ""}
    ot = get_og(h, "title"); od = get_og(h, "description"); oi = get_og(h, "image")
    if oi and "sharechat" in oi.lower():
        title = ot if ot and ot.lower() not in _gen else od or "ShareChat Content"
        return {"url": url, "status": "ACTIVE", "title": title[:80]}
    if ot and ot.lower() not in _gen: return {"url": url, "status": "ACTIVE", "title": ot[:80]}
    if od and od.lower() not in _gen and len(od) > 10: return {"url": url, "status": "ACTIVE", "title": od[:80]}
    return {"url": url, "status": "DOWN", "title": ""}


async def check_youtube(url: str, tor: TorManager) -> dict:
    # YouTube oEmbed — free, no auth, works for videos + Shorts + youtu.be
    api = f"https://www.youtube.com/oembed?url={url_quote(url, safe='')}&format=json"
    txt, code, _ = await _fetch_direct(api, _hdrs())

    if code == 200:
        try:
            d = json.loads(txt)
            t = d.get("title") or d.get("author_name") or "YouTube Video"
            return {"url": url, "status": "ACTIVE", "title": t[:80]}
        except Exception:
            return {"url": url, "status": "ACTIVE", "title": "YouTube Video"}

    if code in (401, 403, 404):
        # 401/403 = private/age-restricted (content exists but inaccessible)
        # 404 = removed
        return {"url": url, "status": "DOWN", "title": ""}

    # Network issue — fallback via Tor OG tags
    _gen = {"youtube", "youtube - make the most of your video", ""}
    t = await _og_title(url, tor, _gen)
    if t: return {"url": url, "status": "ACTIVE", "title": t[:80]}
    return {"url": url, "status": "DOWN", "title": ""}


async def check_generic(url: str, tor: TorManager) -> dict:
    h, c, f = await _fetch_tor(url, tor, _hdrs())
    if c in (404, 410) or _root_redirect(url, f) or _is_down_html(h):
        return {"url": url, "status": "DOWN", "title": ""}
    ot = get_og(h, "title")
    if ot: return {"url": url, "status": "ACTIVE", "title": ot[:80]}
    if c == 200 and len(h) > 10_000: return {"url": url, "status": "ACTIVE", "title": "Web Page"}
    return {"url": url, "status": "DOWN", "title": ""}


# ─── MASTER CHECKER ───────────────────────────────────────────────
_CHECKERS = {
    "instagram": check_instagram, "threads":    check_threads,
    "facebook":  check_facebook,  "twitter":    check_twitter,
    "tiktok":    check_tiktok,    "telegram":   check_telegram,
    "sharechat": check_sharechat, "youtube":    check_youtube,
}

async def check_url(url: str, tor: TorManager, sem: asyncio.Semaphore,
                    stop: threading.Event) -> dict:
    async with sem:
        if stop.is_set():
            return {"url": url, "status": "ERROR", "title": "Cancelled", "platform": detect_platform(url)}
        await asyncio.sleep(random.uniform(*_delay()))
        plat    = detect_platform(url)
        checker = _CHECKERS.get(plat, check_generic)
        for attempt in range(3):
            if stop.is_set():
                return {"url": url, "status": "ERROR", "title": "Cancelled", "platform": plat}
            try:
                res = await checker(url, tor)
                res["platform"] = plat
                return res
            except aiohttp.ClientError as e:
                es = str(e).lower()
                if "429" in es or "rate" in es: tor.rotate_ip(); await asyncio.sleep(5 + attempt * 3)
                elif attempt < 2: await asyncio.sleep(3 + attempt * 2)
                else: return {"url": url, "status": "ERROR", "title": str(e)[:50], "platform": plat}
            except Exception as e:
                if attempt < 2: await asyncio.sleep(3 + attempt * 2)
                else: return {"url": url, "status": "ERROR", "title": str(e)[:50], "platform": plat}
        return {"url": url, "status": "ERROR", "title": "Max retries", "platform": plat}


# ─── CSV ──────────────────────────────────────────────────────────
_FIELDS = ["url", "status", "title", "platform"]

def init_csv():
    if not OUTPUT_FILE.exists():
        with open(OUTPUT_FILE, "w", newline="", encoding="utf-8-sig") as f:
            csv.DictWriter(f, fieldnames=_FIELDS).writeheader()

def append_csv(row: dict):
    with open(OUTPUT_FILE, "a", newline="", encoding="utf-8-sig") as f:
        csv.DictWriter(f, fieldnames=_FIELDS).writerow({c: row.get(c, "") for c in _FIELDS})


# ─── FILE LOADER ──────────────────────────────────────────────────
def load_file(path: str) -> list[str]:
    p = Path(path.strip().strip('"\''))
    if not p.exists(): return []
    if p.suffix.lower() == ".txt":
        return [_sanitize_url(ln) for ln in p.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
                if _sanitize_url(ln).startswith("http")]
    try:
        df  = pd.read_csv(p, dtype=str) if p.suffix.lower() == ".csv" else pd.read_excel(p, dtype=str)
        col = next((c for c in df.columns if "url" in c.lower()), df.columns[0])
        return [_sanitize_url(str(u)) for u in df[col].dropna().str.strip() if str(u).startswith("http")]
    except Exception: return []


# ─── ASYNC RUNNER ─────────────────────────────────────────────────
async def run_checks(urls: list[str], tor: TorManager, log_q: object,
                     stop: threading.Event, done: dict) -> list[dict]:
    pending = [u for u in urls if u not in done]
    results = list(done.values())

    if not pending:
        log_q.put(("INFO", f"All {len(urls)} URLs already done (resume complete)."))
        return results

    log_q.put(("INFO", f"Checking {len(pending)} URLs  |  {len(done)} resumed from checkpoint"))
    init_csv()
    sem   = asyncio.Semaphore(_concurrency())
    tasks = [asyncio.create_task(check_url(u, tor, sem, stop)) for u in pending]

    n = 0
    for fut in asyncio.as_completed(tasks):
        if stop.is_set():
            for t in tasks: t.cancel()
            break
        try:
            row = await fut
        except asyncio.CancelledError:
            break
        except Exception as e:
            row = {"url": "?", "status": "ERROR", "title": str(e)[:50], "platform": "unknown"}

        results.append(row)
        done[row["url"]] = row
        save_checkpoint(done)
        append_csv(row)
        n += 1

        pi  = PLATFORM_ICON.get(row.get("platform", "unknown"), "❓")
        si  = STATUS_EMOJI.get(row["status"], "❓")
        ttl = f" — {row['title'][:45]}" if row.get("title") else ""
        log_q.put(("RESULT", f"{pi} {si} [{row['status']:<6}] {row['url']}{ttl}",
                   row["status"], n, len(pending)))

    return results


# ─── ENTRY POINT ──────────────────────────────────────────────────
if __name__ == "__main__":
    gui = Path(__file__).parent / "gui.py"
    if gui.exists():
        import runpy; runpy.run_path(str(gui), run_name="__main__")
    else:
        print("Run gui.py to open the interface.")
