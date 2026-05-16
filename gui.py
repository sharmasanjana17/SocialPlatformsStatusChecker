#!/usr/bin/env python3
# ═══════════════════════════════════════════════════════════════════
# Status Checker GUI v5
# Features: session naming · history · token validation · resume/retry
# ═══════════════════════════════════════════════════════════════════

import sys, importlib.util, asyncio, threading, os, json, glob, re, time
import queue as Q
import datetime
from pathlib import Path

# Windows: DPI awareness + taskbar identity — must run before any Tk window
if sys.platform == "win32":
    import ctypes
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try: ctypes.windll.user32.SetProcessDPIAware()
        except Exception: pass
    try: ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "CopyrightIntegrity.StatusChecker.v5")
    except Exception: pass

import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog, messagebox
import requests

# ── Load core ─────────────────────────────────────────────────────
def _load_core():
    if getattr(sys, "frozen", False):
        for base in (Path(getattr(sys, "_MEIPASS", "")), Path(sys.executable).parent):
            p = base / "status-checker.py"
            if p.exists(): break
    else:
        p = Path(__file__).parent / "status-checker.py"
    if not p.exists():
        messagebox.showerror("Missing", f"status-checker.py not found:\n{p}")
        sys.exit(1)
    spec = importlib.util.spec_from_file_location("_sc_core", p)
    mod  = importlib.util.module_from_spec(spec)
    sys.modules["_sc_core"] = mod
    spec.loader.exec_module(mod)
    return mod

try:
    sc = _load_core()
except KeyboardInterrupt:
    sys.exit(0)

# ── Dirs ──────────────────────────────────────────────────────────
def _base() -> Path:
    return Path(sys.executable).parent if getattr(sys, "frozen", False) \
           else Path(__file__).parent

BASE_DIR     = _base()
HISTORY_DIR  = BASE_DIR / "Status_Checker_History"
HISTORY_DIR.mkdir(exist_ok=True)
sc.LOG_FILE        = HISTORY_DIR / "failed.log"
sc.CHECKPOINT_FILE = HISTORY_DIR / "checkpoint.json"  # overridden per session


# ═══════════════════════════════════════════════════════════════════
#  TOKEN VALIDATORS
# ═══════════════════════════════════════════════════════════════════
def validate_meta_token(token: str) -> str:
    if not token.strip(): return ""
    try:
        # User Access Token → /me endpoint
        r = requests.get("https://graph.facebook.com/me",
                         params={"access_token": token, "fields": "name"}, timeout=6)
        if r.status_code == 200:
            name = r.json().get("name", "")
            if name: return f"✅  {name}"
        # App Access Token (ID|SECRET format or EAAA…) → /app endpoint
        r2 = requests.get("https://graph.facebook.com/app",
                          params={"access_token": token, "fields": "name"}, timeout=6)
        if r2.status_code == 200:
            name = r2.json().get("name", "")
            if name: return f"✅  App: {name}"
        ec = r.json().get("error", {}).get("code", 0)
        if ec == 190: return "❌  Token expired / invalid"
        return "❌  Invalid token"
    except Exception:
        return "⚠️  Network error"

def validate_tg_token(token: str) -> str:
    if not token.strip(): return ""
    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=6)
        if r.status_code == 200 and r.json().get("ok"):
            u = r.json()["result"]
            return f"✅  @{u.get('username') or u.get('first_name', '?')}"
        return "❌  Invalid token"
    except Exception:
        return "⚠️  Network error"


# ═══════════════════════════════════════════════════════════════════
#  SESSION HELPERS
# ═══════════════════════════════════════════════════════════════════
def _slugify(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_\-]", "_", name.strip())[:40]

def _session_key(name: str) -> str:
    ts = datetime.datetime.now().strftime("%Y-%m-%d--%H-%M-%S")
    return f"{_slugify(name)}_{ts}"

def _meta_path(key: str)  -> Path: return HISTORY_DIR / f"{key}_meta.json"
def _csv_path(key: str)   -> Path: return HISTORY_DIR / f"{key}.csv"
def _ckpt_path(key: str)  -> Path: return HISTORY_DIR / f"{key}_checkpoint.json"

def save_session_meta(key: str, name: str, state: str, counts: dict,
                      source: str = "", total_urls: int = 0):
    meta = {
        "key": key, "name": name, "state": state,
        "started_at": key.split("_", 1)[1] if "_" in key else "",
        "finished_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "total": total_urls or counts.get("total", 0),
        "active": counts.get("ACTIVE", 0),
        "down":   counts.get("DOWN", 0),
        "error":  counts.get("ERROR", 0),
        "source": source,
    }
    _meta_path(key).write_text(json.dumps(meta, indent=2), encoding="utf-8")

def load_all_sessions() -> list[dict]:
    out = []
    for mf in sorted(HISTORY_DIR.glob("*_meta.json"), reverse=True):
        try:
            d = json.loads(mf.read_text(encoding="utf-8"))
            # If checkpoint still exists → still partial regardless of saved state
            if _ckpt_path(d.get("key", "")).exists():
                d["state"] = "partial"
            d["_meta_file"] = str(mf)
            out.append(d)
        except Exception:
            pass
    return out

def load_failed_urls(key: str) -> list[str]:
    csv_f = _csv_path(key)
    if not csv_f.exists(): return []
    urls = []
    import csv
    with open(csv_f, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row.get("status", "") in ("DOWN", "ERROR"):
                u = row.get("url", "").strip()
                if u: urls.append(u)
    return urls


# ═══════════════════════════════════════════════════════════════════
#  SESSION NAME DIALOG
# ═══════════════════════════════════════════════════════════════════
class SessionDialog(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("New Session")
        self.geometry("440x200")
        self.resizable(False, False)
        self.grab_set()
        self.result = None

        ctk.CTkLabel(self, text="Session Name",
                     font=("Segoe UI", 14, "bold")).pack(pady=(22, 4))
        ctk.CTkLabel(self, text="Give this batch a name — it appears in History for easy tracking.",
                     text_color=("gray50", "gray60"),
                     font=("Segoe UI", 11), wraplength=380).pack()

        self._var = ctk.StringVar(value="Session")
        e = ctk.CTkEntry(self, textvariable=self._var, width=380,
                         font=("Segoe UI", 13), height=38)
        e.pack(pady=(12, 16))
        e.focus_set(); e.select_range(0, "end")

        bf = ctk.CTkFrame(self, fg_color="transparent")
        bf.pack()
        ctk.CTkButton(bf, text="Cancel", width=110, fg_color=("gray80", "gray30"),
                      text_color=("black", "white"),
                      command=self.destroy).pack(side="left", padx=6)
        ctk.CTkButton(bf, text="▶  Start", width=110,
                      command=self._ok).pack(side="left", padx=6)

        self.bind("<Return>", lambda _: self._ok())
        self.bind("<Escape>", lambda _: self.destroy())
        self.wait_window()

    def _ok(self):
        v = self._var.get().strip()
        if v: self.result = v; self.destroy()


# ═══════════════════════════════════════════════════════════════════
#  MAIN APP
# ═══════════════════════════════════════════════════════════════════
class StatusCheckerApp(ctk.CTk):

    # ── Init ──────────────────────────────────────────────────────
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Status Checker  ·  Tor Edition v1.01")
        self.geometry("1100x760")
        self.minsize(900, 620)

        # Search for icon.ico: bundled _MEIPASS first, then next to exe/script
        _ico = None
        for _base in (
            Path(getattr(sys, "_MEIPASS", "")),
            Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent,
            BASE_DIR,
        ):
            _p = _base / "icon.ico"
            if _p.exists(): _ico = _p; break
        if _ico:
            # Delay needed — customtkinter overrides iconbitmap during init
            self.after(200, lambda p=str(_ico): self.iconbitmap(p))

        self._tor        = sc.TorManager()
        self._log_q      = Q.Queue()
        self._stop       = threading.Event()
        self._running    = False
        self._file_path  = None
        self._counts     = {"ACTIVE": 0, "DOWN": 0, "ERROR": 0, "total": 0}
        self._session_key  = ""
        self._session_name = ""
        self._total_urls   = 0

        self._tor.set_log(lambda m: self._log_q.put(("INFO", m)))
        self._pulse_i   = 0
        self._stat_anim = {}   # key → after-id for counter animation
        self._build()
        self._poll()
        self.after(300, self._tor_pulse)
        threading.Thread(target=self._tor.start, daemon=True).start()

    # ── BUILD ─────────────────────────────────────────────────────
    def _build(self):
        # Header
        hdr = ctk.CTkFrame(self, height=48, corner_radius=0,
                           fg_color=("#FFFFFF", "#1C1C1E"))
        hdr.pack(fill="x"); hdr.pack_propagate(False)

        ctk.CTkLabel(hdr, text="  ◉  Status Checker",
                     font=("Segoe UI", 15, "bold"),
                     text_color=("#007AFF", "#0A84FF")).pack(side="left", padx=(14, 6), pady=8)
        ctk.CTkLabel(hdr, text="Instagram · Facebook · YouTube · Threads · TikTok · Telegram · Twitter · ShareChat",
                     font=("Segoe UI", 10),
                     text_color=("gray50", "gray60")).pack(side="left")

        sw = ctk.CTkSwitch(hdr, text="Dark", onvalue="dark", offvalue="light",
                           command=self._toggle_theme, font=("Segoe UI", 11))
        sw.select(); self._theme_sw = sw
        sw.pack(side="right", padx=(6, 16))

        self._tor_lbl = ctk.CTkLabel(hdr, text="  🧅 Tor starting…",
                                      font=("Segoe UI", 11),
                                      text_color=("#FF3B30", "#FF453A"))
        self._tor_lbl.pack(side="right", padx=8)

        # Body: left + right
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=12, pady=10)
        body.grid_columnconfigure(0, weight=1, minsize=300)
        body.grid_columnconfigure(1, weight=3)
        body.grid_rowconfigure(0, weight=1)

        self._build_left(body)
        self._build_right(body)

    # ── LEFT PANEL ────────────────────────────────────────────────
    def _build_left(self, parent):
        left = ctk.CTkFrame(parent, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        # ── Token card ───────────────────────────────────────────
        tc = ctk.CTkFrame(left, corner_radius=10, fg_color=("#FFFFFF", "#1C1C1E"))
        tc.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        ctk.CTkLabel(tc, text="🔑  API Tokens",
                     font=("Segoe UI", 13, "bold"),
                     text_color=("#007AFF", "#0A84FF")).pack(anchor="w", padx=14, pady=(12, 0))

        # Meta token
        ctk.CTkLabel(tc, text="Meta App Token", font=("Segoe UI", 10),
                     text_color=("gray50", "gray60")).pack(anchor="w", padx=14, pady=(8, 0))
        self._meta_var = ctk.StringVar(value=sc.CFG.get("meta_app_token", ""))
        meta_row = ctk.CTkFrame(tc, fg_color="transparent")
        meta_row.pack(fill="x", padx=14, pady=(2, 0))
        ctk.CTkEntry(meta_row, textvariable=self._meta_var,
                     font=("Consolas", 10), height=32, corner_radius=6).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(meta_row, text="✓", width=32, height=32, corner_radius=6,
                      command=lambda: threading.Thread(target=self._do_meta_val, daemon=True).start()
                      ).pack(side="left", padx=(4, 0))
        self._meta_val_lbl = ctk.CTkLabel(tc, text="", font=("Segoe UI", 10),
                                           text_color=("gray50", "gray60"))
        self._meta_val_lbl.pack(anchor="w", padx=14, pady=(2, 6))
        self._meta_var.trace_add("write", lambda *_: self._meta_val_lbl.configure(text=""))

        # Telegram token
        ctk.CTkLabel(tc, text="Telegram Bot Token", font=("Segoe UI", 10),
                     text_color=("gray50", "gray60")).pack(anchor="w", padx=14, pady=(4, 0))
        self._tg_var = ctk.StringVar(value=sc.CFG.get("telegram_bot_token", ""))
        tg_row = ctk.CTkFrame(tc, fg_color="transparent")
        tg_row.pack(fill="x", padx=14, pady=(2, 0))
        ctk.CTkEntry(tg_row, textvariable=self._tg_var,
                     font=("Consolas", 10), height=32, corner_radius=6).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(tg_row, text="✓", width=32, height=32, corner_radius=6,
                      command=lambda: threading.Thread(target=self._do_tg_val, daemon=True).start()
                      ).pack(side="left", padx=(4, 0))
        self._tg_val_lbl = ctk.CTkLabel(tc, text="", font=("Segoe UI", 10),
                                         text_color=("gray50", "gray60"))
        self._tg_val_lbl.pack(anchor="w", padx=14, pady=(2, 6))
        self._tg_var.trace_add("write", lambda *_: self._tg_val_lbl.configure(text=""))

        ctk.CTkButton(tc, text="💾  Save Tokens", height=34, corner_radius=6,
                      font=("Segoe UI", 12, "bold"),
                      command=self._save_tokens).pack(fill="x", padx=14, pady=(4, 14))

        # ── Input card ───────────────────────────────────────────
        ic = ctk.CTkFrame(left, corner_radius=10, fg_color=("#FFFFFF", "#1C1C1E"))
        ic.grid(row=1, column=0, sticky="nsew", pady=(0, 8))
        ic.rowconfigure(3, weight=1)
        ic.columnconfigure(0, weight=1)

        ctk.CTkLabel(ic, text="📥  Input URLs",
                     font=("Segoe UI", 13, "bold"),
                     text_color=("#007AFF", "#0A84FF")).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 6))

        ctk.CTkButton(ic, text="📁  Browse File  (CSV / XLSX / TXT)",
                      height=34, corner_radius=6, font=("Segoe UI", 11),
                      fg_color=("gray85", "#2C2C2E"), text_color=("black", "white"),
                      hover_color=("gray75", "#3A3A3C"),
                      command=self._browse).grid(row=0, column=1, sticky="e", padx=14, pady=(12, 6))

        self._fname_lbl = ctk.CTkLabel(ic, text="No file selected",
                                        font=("Segoe UI", 10),
                                        text_color=("gray50", "gray60"), wraplength=260)
        self._fname_lbl.grid(row=1, column=0, columnspan=2, sticky="w", padx=14, pady=(0, 4))

        ctk.CTkLabel(ic, text="Or paste URLs (one per line):",
                     font=("Segoe UI", 10),
                     text_color=("gray50", "gray60")).grid(row=2, column=0, columnspan=2,
                                                             sticky="w", padx=14, pady=(4, 2))
        self._url_box = ctk.CTkTextbox(ic, font=("Consolas", 10), corner_radius=6,
                                        border_width=1, wrap="none")
        self._url_box.grid(row=3, column=0, columnspan=2, sticky="nsew", padx=14, pady=(0, 12))

        # ── Controls ─────────────────────────────────────────────
        cc = ctk.CTkFrame(left, fg_color="transparent")
        cc.grid(row=2, column=0, sticky="ew")
        cc.columnconfigure(0, weight=1)

        self._start_btn = ctk.CTkButton(cc, text="▶  Start Check", height=42,
                                         corner_radius=8, font=("Segoe UI", 13, "bold"),
                                         command=self._start)
        self._start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self._stop_btn  = ctk.CTkButton(cc, text="⏹", height=42, width=48,
                                         corner_radius=8,
                                         fg_color=("#FF3B30", "#FF453A"),
                                         hover_color=("#D62A20", "#FF6961"),
                                         state="disabled", command=self._stop_run)
        self._stop_btn.grid(row=0, column=1)

        ctk.CTkLabel(left, text=f"📂  {HISTORY_DIR}",
                     font=("Segoe UI", 9), text_color=("gray50", "gray60"),
                     wraplength=280, justify="left").grid(row=3, column=0, sticky="w", pady=(6, 0))

    # ── RIGHT PANEL ───────────────────────────────────────────────
    def _build_right(self, parent):
        right = ctk.CTkFrame(parent, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(2, weight=1)
        right.columnconfigure(0, weight=1)

        # Stats bar
        sf = ctk.CTkFrame(right, corner_radius=10, fg_color=("#FFFFFF", "#1C1C1E"))
        sf.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        for key, label, col in [
            ("ACTIVE", "ACTIVE", ("#34C759", "#32D74B")),
            ("DOWN",   "DOWN",   ("#FF3B30", "#FF453A")),
            ("ERROR",  "ERROR",  ("#FF9500", "#FF9F0A")),
            ("total",  "TOTAL",  ("#007AFF", "#0A84FF")),
        ]:
            fc = ctk.CTkFrame(sf, fg_color="transparent")
            fc.pack(side="left", expand=True, pady=12)
            sv = ctk.StringVar(value="0")
            self.__dict__[f"_sv_{key}"] = sv
            ctk.CTkLabel(fc, textvariable=sv, text_color=col,
                         font=("Segoe UI", 28, "bold")).pack()
            ctk.CTkLabel(fc, text=label, text_color=("gray50", "gray60"),
                         font=("Segoe UI", 10)).pack()

        # Progress bar
        self._prog_bar = ctk.CTkProgressBar(right, height=10, corner_radius=5)
        self._prog_bar.set(0)
        self._prog_bar.grid(row=1, column=0, sticky="ew", pady=(0, 2))
        self._prog_lbl = ctk.CTkLabel(right, text="", font=("Segoe UI", 10),
                                       text_color=("gray50", "gray60"))
        self._prog_lbl.grid(row=1, column=0, sticky="e", pady=(0, 2))

        # Tab view: Log + History
        self._tabs = ctk.CTkTabview(right, corner_radius=10,
                                     fg_color=("#FFFFFF", "#1C1C1E"),
                                     segmented_button_selected_color=("#007AFF", "#0A84FF"),
                                     segmented_button_selected_hover_color=("#005CBE", "#409CFF"))
        self._tabs.grid(row=2, column=0, sticky="nsew")
        self._tabs.add("📋  Live Log")
        self._tabs.add("🕐  History")
        self._tabs.configure(command=self._on_tab_change)

        # Log tab
        log_tab = self._tabs.tab("📋  Live Log")
        log_tab.rowconfigure(0, weight=1); log_tab.columnconfigure(0, weight=1)

        self._log_box = ctk.CTkTextbox(
            log_tab, font=("Consolas", 10), corner_radius=6,
            fg_color=("#f5f5f7", "#11111b"), text_color=("#1a1a2e", "#cdd6f4"),
            state="disabled", wrap="none", border_width=0)
        self._log_box.grid(row=0, column=0, sticky="nsew", padx=8, pady=(4, 4))
        self._log_box.tag_config("ACTIVE", foreground="#32D74B")
        self._log_box.tag_config("DOWN",   foreground="#FF453A")
        self._log_box.tag_config("ERROR",  foreground="#FF9F0A")
        self._log_box.tag_config("INFO",   foreground="#0A84FF")
        self._log_box.tag_config("WARN",   foreground="#FFD60A")
        self._log_box.tag_config("TS",     foreground="#45475a")

        btn_row = ctk.CTkFrame(log_tab, fg_color="transparent")
        btn_row.grid(row=1, column=0, sticky="ew", padx=8, pady=(4, 8))
        ctk.CTkButton(btn_row, text="🗑  Clear", width=90, height=30,
                      font=("Segoe UI", 11),
                      fg_color=("gray80", "gray30"), text_color=("black", "white"),
                      command=self._clear_log).pack(side="left", padx=(0, 6))
        ctk.CTkButton(btn_row, text="📂  Open Folder", width=120, height=30,
                      font=("Segoe UI", 11),
                      fg_color=("gray80", "gray30"), text_color=("black", "white"),
                      command=lambda: os.startfile(str(HISTORY_DIR))).pack(side="left")

        # History tab
        hist_tab = self._tabs.tab("🕐  History")
        hist_tab.rowconfigure(0, weight=1); hist_tab.columnconfigure(0, weight=1)

        self._hist_scroll = ctk.CTkScrollableFrame(hist_tab, fg_color="transparent",
                                                    corner_radius=0)
        self._hist_scroll.grid(row=0, column=0, sticky="nsew")
        self._hist_scroll.columnconfigure(0, weight=1)
        self._hist_empty_lbl = ctk.CTkLabel(self._hist_scroll,
                                             text="No sessions yet.\nStart a check to see history here.",
                                             text_color=("gray50", "gray60"),
                                             font=("Segoe UI", 12), justify="center")

        ctk.CTkButton(hist_tab, text="🔄  Refresh", height=30, width=100,
                      font=("Segoe UI", 11),
                      fg_color=("gray80", "gray30"), text_color=("black", "white"),
                      command=self._refresh_history).grid(row=1, column=0,
                                                           sticky="e", padx=8, pady=(4, 8))

    # ── TOKEN VALIDATION ──────────────────────────────────────────
    def _do_meta_val(self):
        token = self._meta_var.get().strip()
        self.after(0, lambda: self._meta_val_lbl.configure(text="Checking…",
                                                             text_color=("gray50", "gray60")))
        res = validate_meta_token(token)
        col = ("#34C759", "#32D74B") if "✅" in res else ("#FF3B30", "#FF453A") if "❌" in res else ("gray50", "gray60")
        self.after(0, lambda: self._meta_val_lbl.configure(text=res, text_color=col))

    def _do_tg_val(self):
        token = self._tg_var.get().strip()
        self.after(0, lambda: self._tg_val_lbl.configure(text="Checking…",
                                                           text_color=("gray50", "gray60")))
        res = validate_tg_token(token)
        col = ("#34C759", "#32D74B") if "✅" in res else ("#FF3B30", "#FF453A") if "❌" in res else ("gray50", "gray60")
        self.after(0, lambda: self._tg_val_lbl.configure(text=res, text_color=col))

    # ── SAVE TOKENS ───────────────────────────────────────────────
    def _save_tokens(self):
        sc.CFG["meta_app_token"]     = self._meta_var.get().strip()
        sc.CFG["telegram_bot_token"] = self._tg_var.get().strip()
        sc.save_config(sc.CFG)
        self._log("INFO", "✅ Tokens saved to config.json")

    # ── INPUT ─────────────────────────────────────────────────────
    def _browse(self):
        path = filedialog.askopenfilename(
            filetypes=[("All supported", "*.csv *.xlsx *.xls *.txt"),
                       ("CSV", "*.csv"), ("Excel", "*.xlsx *.xls"), ("Text", "*.txt")])
        if path:
            self._file_path = path
            self._fname_lbl.configure(text=Path(path).name,
                                       text_color=("#34C759", "#32D74B"))

    def _collect_urls(self, extra: list[str] = None) -> list[str]:
        urls = list(extra or [])
        if not extra:
            if self._file_path:
                found = sc.load_file(self._file_path)
                self._log("INFO", f"📁 {len(found)} URLs from {Path(self._file_path).name}")
                urls.extend(found)
            for line in self._url_box.get("1.0", "end").splitlines():
                line = sc._sanitize_url(line.strip())
                if line.startswith("http"): urls.append(line)
        seen, out = set(), []
        for u in urls:
            if u not in seen: seen.add(u); out.append(u)
        if len(urls) - len(out):
            self._log("INFO", f"  {len(urls)-len(out)} duplicates removed")
        return out

    # ── START ─────────────────────────────────────────────────────
    def _start(self, urls_override: list[str] = None, resume_key: str = ""):
        if self._running: return
        if not self._tor.ready:
            messagebox.showwarning("Tor starting", "Tor is still bootstrapping. Please wait.")
            return

        urls = self._collect_urls(urls_override)
        if not urls:
            messagebox.showwarning("No URLs", "Browse a file or paste URLs first.")
            return

        # Ask session name
        dlg = SessionDialog(self)
        if dlg.result is None: return
        name = dlg.result

        # Resume logic
        done_cache = {}
        if resume_key:
            ckpt_f = _ckpt_path(resume_key)
            sc.CHECKPOINT_FILE = ckpt_f
            done_cache = sc.load_checkpoint()
            self._session_key = resume_key
        else:
            key = _session_key(name)
            self._session_key  = key
            sc.CHECKPOINT_FILE = _ckpt_path(key)
            sc.OUTPUT_FILE     = _csv_path(key)

        self._session_name = name
        self._total_urls   = len(urls)

        # Save initial meta
        save_session_meta(self._session_key, name, "running", {},
                          source=Path(self._file_path).name if self._file_path else "pasted",
                          total_urls=len(urls))

        # Reset UI
        self._counts = {"ACTIVE": 0, "DOWN": 0, "ERROR": 0, "total": 0}
        self._update_stats()
        self._prog_bar.set(0)
        self._prog_lbl.configure(text="")
        self._tabs.set("📋  Live Log")
        self._log("INFO", f"▶  Session: {name}  ({len(urls)} URLs)")
        self._running = True
        self._stop.clear()
        self._start_btn.configure(state="disabled")
        self._stop_btn.configure(state="normal")

        threading.Thread(target=self._worker, args=(urls, done_cache), daemon=True).start()

    def _stop_run(self):
        self._stop.set()
        self._log("WARN", "⏹  Stop requested — finishing active requests…")
        self._stop_btn.configure(state="disabled")

    def _worker(self, urls, done_cache):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            results = loop.run_until_complete(
                sc.run_checks(urls, self._tor, self._log_q, self._stop, done_cache))
        finally:
            loop.close()
        self._log_q.put(("DONE", results))

    # ── LOG POLL ──────────────────────────────────────────────────
    def _poll(self):
        try:
            while True:
                item = self._log_q.get_nowait()
                kind = item[0]
                if kind == "INFO":
                    self._log("INFO", item[1])
                    if "Tor ready" in item[1]:
                        self._tor_lbl.configure(text="  🟢  Tor ready — stream isolation ON",
                                                 text_color=("#34C759", "#32D74B"))
                        self._flash_tor_label()
                    elif "❌" in item[1] or "failed" in item[1].lower():
                        self._tor_lbl.configure(text="  🔴  Tor failed",
                                                 text_color=("#FF3B30", "#FF453A"))
                elif kind == "WARN":
                    self._log("WARN", item[1])
                elif kind == "RESULT":
                    _, msg, status, done_n, total_n = item
                    self._log(status, msg)
                    self._counts[status] = self._counts.get(status, 0) + 1
                    self._counts["total"] += 1
                    self._update_stats()
                    pct = done_n / total_n if total_n else 0
                    self._prog_bar.set(pct)
                    self._prog_lbl.configure(text=f"{done_n} / {total_n}  ({int(pct*100)}%)")
                elif kind == "DONE":
                    self._on_done(item[1])
        except Q.Empty:
            pass
        self.after(100, self._poll)

    def _on_done(self, results):
        self._running = False
        self._start_btn.configure(state="normal")
        self._stop_btn.configure(state="disabled")
        self._prog_bar.set(1.0)

        a = sum(1 for r in results if r["status"] == "ACTIVE")
        d = sum(1 for r in results if r["status"] == "DOWN")
        e = sum(1 for r in results if r["status"] == "ERROR")
        stopped = self._stop.is_set()
        state   = "partial" if stopped else "complete"

        save_session_meta(self._session_key, self._session_name, state, self._counts,
                          source=Path(self._file_path).name if self._file_path else "pasted",
                          total_urls=self._total_urls)

        if not stopped:
            sc.clear_checkpoint()

        self._log("INFO", "─" * 72)
        self._log("INFO", f"{'⏸ Stopped' if stopped else '✅ Done'}  —  "
                          f"ACTIVE: {a}  DOWN: {d}  ERROR: {e}  Total: {len(results)}")
        self._log("INFO", f"Session: {self._session_name}  →  {_csv_path(self._session_key)}")
        self._log("INFO", "─" * 72)

    # ── HISTORY ───────────────────────────────────────────────────
    def _on_tab_change(self):
        if "History" in self._tabs.get():
            self._refresh_history()

    def _refresh_history(self):
        # Clear old cards
        for w in self._hist_scroll.winfo_children():
            w.destroy()

        sessions = load_all_sessions()
        if not sessions:
            self._hist_empty_lbl = ctk.CTkLabel(
                self._hist_scroll,
                text="No sessions yet.\nStart a check to see history here.",
                text_color=("gray50", "gray60"),
                font=("Segoe UI", 12), justify="center")
            self._hist_empty_lbl.grid(row=0, column=0, pady=40)
            return

        for i, meta in enumerate(sessions):
            self._make_session_card(meta, i)

    def _make_session_card(self, meta: dict, row: int):
        state = meta.get("state", "unknown")
        state_icon  = {"complete": "✅", "partial": "⏸", "running": "🔄",
                        "stopped": "⏸"}.get(state, "❓")
        state_color = {"complete": ("#34C759","#32D74B"),
                        "partial":  ("#FFCC00","#FFD60A"),
                        "running":  ("#007AFF","#0A84FF")}.get(state, ("gray50","gray60"))

        card = ctk.CTkFrame(self._hist_scroll, corner_radius=8,
                             fg_color=("#FFFFFF", "#1C1C1E"))
        card.grid(row=row, column=0, sticky="ew", pady=(0, 6), padx=4)
        card.columnconfigure(1, weight=1)

        # State badge
        ctk.CTkLabel(card, text=state_icon, font=("Segoe UI", 18),
                     text_color=state_color).grid(row=0, column=0, rowspan=2,
                                                   padx=(12, 8), pady=10)

        # Name + time
        name = meta.get("name", meta.get("key", "Unknown"))
        key  = meta.get("key", "")
        ts   = key.split("_", 1)[1].replace("_", " ").replace("--", "  ") if "_" in key else ""
        ctk.CTkLabel(card, text=name, font=("Segoe UI", 12, "bold"),
                     anchor="w").grid(row=0, column=1, sticky="w", pady=(10, 0))
        ctk.CTkLabel(card, text=ts, font=("Segoe UI", 9),
                     text_color=("gray50", "gray60"), anchor="w"
                     ).grid(row=1, column=1, sticky="w", pady=(0, 4))

        # Stats
        stats_f = ctk.CTkFrame(card, fg_color="transparent")
        stats_f.grid(row=0, column=2, rowspan=2, padx=8)
        a = meta.get("active", 0); d = meta.get("down", 0)
        e = meta.get("error", 0);  t = meta.get("total", a+d+e)
        ctk.CTkLabel(stats_f, text=f"✅ {a}  ❌ {d}  ⚠️ {e}  / {t}",
                     font=("Consolas", 10),
                     text_color=("gray40", "gray70")).pack()

        # Action buttons
        bf = ctk.CTkFrame(card, fg_color="transparent")
        bf.grid(row=0, column=3, rowspan=2, padx=(4, 10))

        csv_f = _csv_path(key)
        if csv_f.exists():
            ctk.CTkButton(bf, text="📂 Open", width=72, height=26,
                          font=("Segoe UI", 10), corner_radius=5,
                          fg_color=("gray80","gray30"), text_color=("black","white"),
                          hover_color=("gray70","gray40"),
                          command=lambda f=csv_f: os.startfile(str(f))
                          ).pack(pady=(0, 3))

        if state in ("partial", "stopped") and _ckpt_path(key).exists():
            ctk.CTkButton(bf, text="▶ Resume", width=72, height=26,
                          font=("Segoe UI", 10), corner_radius=5,
                          command=lambda m=meta: self._action_resume(m)
                          ).pack(pady=(0, 3))

        failed = load_failed_urls(key) if csv_f.exists() else []
        if failed:
            ctk.CTkButton(bf, text=f"🔁 Retry ({len(failed)})", width=84, height=26,
                          font=("Segoe UI", 10), corner_radius=5,
                          fg_color=("#FF9500","#FF9F0A"),
                          hover_color=("#CC7800","#E08800"),
                          text_color="white",
                          command=lambda u=failed: self._action_retry(u)
                          ).pack()

    def _action_resume(self, meta: dict):
        key  = meta.get("key", "")
        ckpt = _ckpt_path(key)
        if not ckpt.exists():
            messagebox.showinfo("No checkpoint", "Checkpoint file not found.")
            return
        done  = json.loads(ckpt.read_text(encoding="utf-8")) if ckpt.exists() else {}
        urls  = list(done.keys()) + [u for u in [] if u not in done]
        # We need original URLs — load from CSV + checkpoint combined
        all_urls = list(done.keys())
        if not all_urls:
            messagebox.showinfo("Empty", "No URLs found in checkpoint.")
            return
        self._tabs.set("📋  Live Log")
        # Use session key from meta so files continue in same location
        sc.OUTPUT_FILE     = _csv_path(key)
        sc.CHECKPOINT_FILE = ckpt
        self._start(urls_override=all_urls, resume_key=key)

    def _action_retry(self, urls: list[str]):
        if not urls: return
        self._tabs.set("📋  Live Log")
        self._start(urls_override=urls)

    # ── HELPERS ───────────────────────────────────────────────────
    def _log(self, tag: str, msg: str):
        self._log_box.configure(state="normal")
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self._log_box.insert("end", f"[{ts}] ", "TS")
        self._log_box.insert("end", msg + "\n", tag)
        self._log_box.see("end")
        self._log_box.configure(state="disabled")

    def _clear_log(self):
        self._log_box.configure(state="normal")
        self._log_box.delete("1.0", "end")
        self._log_box.configure(state="disabled")

    def _update_stats(self):
        for k in ("ACTIVE", "DOWN", "ERROR", "total"):
            self._animate_stat(k, self._counts.get(k, 0))

    # ── ANIMATIONS ────────────────────────────────────────────────
    def _animate_stat(self, key: str, target: int):
        """Smooth easing counter: counts up to target with acceleration."""
        sv = self.__dict__.get(f"_sv_{key}")
        if not sv: return
        # Cancel any running animation for this key
        if key in self._stat_anim:
            try: self.after_cancel(self._stat_anim[key])
            except Exception: pass

        def _step(curr: int):
            if curr >= target:
                sv.set(str(target)); return
            gap  = target - curr
            inc  = max(1, gap // 4)       # ease-out: big jumps first
            nxt  = min(curr + inc, target)
            sv.set(str(nxt))
            self._stat_anim[key] = self.after(30, lambda: _step(nxt))

        try: curr = int(sv.get())
        except Exception: curr = 0
        _step(curr)

    def _tor_pulse(self):
        """Animate Tor status dots while bootstrapping."""
        if self._tor.ready: return
        self._pulse_i = (self._pulse_i + 1) % 4
        dots = "●" * self._pulse_i + "○" * (3 - self._pulse_i)
        self._tor_lbl.configure(text=f"  🧅  {dots}  Connecting…")
        self.after(450, self._tor_pulse)

    def _flash_tor_label(self, n=0):
        """Flash green label 3× when Tor connects."""
        colors = [("#34C759","#32D74B"), ("gray50","gray60"),
                  ("#34C759","#32D74B"), ("gray50","gray60"),
                  ("#34C759","#32D74B")]
        if n < len(colors):
            self._tor_lbl.configure(text_color=colors[n])
            self.after(180, lambda: self._flash_tor_label(n + 1))

    def _toggle_theme(self):
        mode = self._theme_sw.get()
        ctk.set_appearance_mode(mode)
        self._theme_sw.configure(text="Dark" if mode == "dark" else "Light")

    def on_close(self):
        self._stop.set()
        try: self._tor.stop()
        except Exception: pass
        self.destroy()


if __name__ == "__main__":
    try:
        app = StatusCheckerApp()
        app.protocol("WM_DELETE_WINDOW", app.on_close)
        app.mainloop()
    except KeyboardInterrupt:
        try: app.on_close()
        except Exception: pass
        sys.exit(0)
