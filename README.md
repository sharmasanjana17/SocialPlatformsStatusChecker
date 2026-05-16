# Status Checker — Tor Edition

> **Automated multi-platform content takedown verification tool**  
> Built for **Copyright Integrity International (CII)**

---

## Table of Contents

1. [What is this?](#1-what-is-this)
2. [Why was it built?](#2-why-was-it-built)
3. [Who is it for?](#3-who-is-it-for)
4. [How does it work?](#4-how-does-it-work)
5. [Supported Platforms](#5-supported-platforms)
6. [System Requirements](#6-system-requirements)
7. [Setup — First Time](#7-setup--first-time)
8. [Getting API Tokens](#8-getting-api-tokens)
   - [Meta (Facebook / Instagram) App Token](#81-meta-facebook--instagram-app-token)
   - [Telegram Bot Token](#82-telegram-bot-token)
9. [How to Use](#9-how-to-use)
10. [Understanding Results](#10-understanding-results)
11. [Session & History](#11-session--history)
12. [Output Files](#12-output-files)
13. [Building the EXE](#13-building-the-exe)
14. [Troubleshooting](#14-troubleshooting)
15. [Project Credits](#15-project-credits)

---

## 1. What is this?

**Status Checker** is a desktop application that automatically checks whether social media posts, reels, videos, and other content are still **ACTIVE** (live/visible) or have been taken **DOWN** (removed/unavailable).

Given a list of URLs — from Instagram, Facebook, YouTube, TikTok, Twitter/X, Telegram, Threads, or ShareChat — the tool checks each one and tells you its current status. Results are exported to a CSV file for reporting.

It uses **Tor** (The Onion Router) to route requests through anonymous IPs, bypassing platform rate limits and regional blocks.

---

## 2. Why was it built?

Copyright Integrity International (CII) handles large-scale copyright enforcement across social media platforms. When infringing content is reported and platforms are asked to remove it, CII needs to **verify** that:

- The content was actually removed
- The removal happened within the required timeframe
- Evidence of takedown can be documented for legal/audit purposes

Manually checking hundreds or thousands of URLs is time-consuming, error-prone, and not scalable. This tool automates the entire verification process — checking up to **100,000+ URLs per day** — and produces structured output for case documentation.

---

## 3. Who is it for?

| Role | Usage |
|------|-------|
| **Copyright Analysts** | Upload URL lists, run checks, download results |
| **Legal Team** | Use CSV output as evidence of content takedown |
| **Team Leads** | Monitor session history, resume interrupted checks |
| **Developers** | Extend platform support, modify logic in `status-checker.py` |

---

## 4. How does it work?

```
Input URLs (CSV / Excel / TXT)
         │
         ▼
   Extract Platform
         │
         ├─── Instagram / Threads / Facebook ──► Meta Graph API (oEmbed)
         │                                        + Facebookbot UA fallback
         ├─── YouTube ──────────────────────────► YouTube oEmbed (free, no auth)
         ├─── TikTok ───────────────────────────► TikTok oEmbed + Tor fallback
         ├─── Twitter / X ──────────────────────► Twitter publish oEmbed (free)
         ├─── Telegram ─────────────────────────► Telegram Bot API (forward check)
         └─── ShareChat ────────────────────────► OG meta tag scrape via Tor
                   │
                   ▼
           Tor SOCKS5 Proxy
       (unique IP per request)
                   │
                   ▼
         ACTIVE / DOWN / ERROR
                   │
                   ▼
        CSV output + History log
```

**Key technical decisions:**

- **Tor with IsolateSOCKSAuth** — each request gets a different exit IP, preventing rate limiting based on IP
- **Meta Graph API oEmbed** — free endpoint using your App Token; higher rate limits than user tokens
- **Facebookbot User-Agent** — Meta must serve content to their own crawler, bypassing Tor IP blocks
- **YouTube oEmbed** — completely free, no API key required
- **Checkpoint system** — saves progress after every URL; interrupted sessions can be resumed

---

## 5. Supported Platforms

| Platform | Method | Auth Required |
|----------|--------|---------------|
| Instagram | Meta oEmbed API + Facebookbot UA | Meta App Token (recommended) |
| Facebook (posts, reels, videos) | Meta oEmbed API + Facebookbot UA | Meta App Token (recommended) |
| Threads | OG meta tags via Tor | None |
| YouTube (videos + Shorts) | YouTube oEmbed API | None |
| TikTok | TikTok oEmbed + Tor fallback | None |
| Twitter / X | Twitter publish oEmbed | None |
| Telegram | Telegram Bot API | Bot Token |
| ShareChat | OG meta tag scrape | None |

---

## 6. System Requirements

| Requirement | Detail |
|-------------|--------|
| OS | Windows 10 / 11 (64-bit) |
| Python | 3.10 or higher (for running from source) |
| Internet | Required (Tor downloads on first run ~50 MB) |
| RAM | 512 MB minimum |
| Disk | ~200 MB (includes Tor bundle) |

> **EXE users:** No Python needed. Just run `StatusChecker.exe`.

---

## 7. Setup — First Time

### Option A — Run the EXE (Recommended for non-developers)

1. Copy these files to one folder:
   ```
   StatusChecker.exe
   status-checker.py
   icon.ico            ← optional, for window icon
   ```

2. Double-click `StatusChecker.exe`

3. **Tor downloads automatically** on first run (~50 MB, one-time only). Wait for:
   ```
   🟢 Tor ready — stream isolation ON
   ```

4. Add your tokens (see [Section 8](#8-getting-api-tokens)) and click **Save Tokens**

5. Load your URL file and click **▶ Start Check**

---

### Option B — Run from Python Source

```bash
# 1. Clone / copy the project folder

# 2. Install dependencies
pip install customtkinter aiohttp aiohttp-socks pandas openpyxl xlrd stem requests certifi pillow

# 3. Run
python gui.py
```

---

### Folder structure after first run

```
StatusChecker.exe
status-checker.py
config.json                    ← tokens saved here (auto-created)
icon.ico
tor_bundle/                    ← Tor downloaded here (auto)
│   tor/
│   │   tor.exe
│   │   geoip
│   └── geoip6
└── data/
Status_Checker_History/        ← all session outputs
│   Session_2026-05-15--14-30-00.csv
│   Session_2026-05-15--14-30-00_meta.json
└── Session_2026-05-15--14-30-00_checkpoint.json
```

---

## 8. Getting API Tokens

Tokens are **optional but strongly recommended** for Instagram and Facebook. Without them, results may show `ERROR` for Meta platforms.

---

### 8.1 Meta (Facebook / Instagram) App Token

The **App Access Token** format is: `APP_ID|APP_SECRET`  
It **never expires** and has much higher rate limits than a user token.

#### Step 1 — Create a Facebook Developer Account

1. Go to [developers.facebook.com](https://developers.facebook.com)
2. Click **Get Started** → log in with your Facebook account
3. Verify your account (phone number may be required)

#### Step 2 — Create an App

1. Go to **My Apps** → **Create App**
2. Choose **Business** as app type → click **Next**
3. Fill in:
   - **App Name:** `CII Status Checker` (or any name)
   - **App Contact Email:** your email
4. Click **Create App**

#### Step 3 — Add the oEmbed Product

1. In your app dashboard, click **Add Product**
2. Find **oEmbed** → click **Set Up**
   > This is what allows the app to check Instagram and Facebook post status

#### Step 4 — Get Your App ID and App Secret

1. Go to **Settings** → **Basic**
2. Copy **App ID** (visible on screen)
3. Click **Show** next to **App Secret** → copy it

#### Step 5 — Build Your Token

Combine them like this:
```
APP_ID|APP_SECRET
```
Example:
```
1234567890123456|abcdef1234567890abcdef1234567890
```

#### Step 6 — Enter in the App

1. Open Status Checker
2. Paste the token in the **Meta App Token** field
3. Click the **✓** button to validate — you should see `✅ App: YourAppName`
4. Click **💾 Save Tokens**

#### Rate limits

| Token Type | Limit |
|------------|-------|
| App Access Token (APP_ID\|SECRET) | ~5,000 calls/hour |
| User Access Token (EAAY...) | ~200 calls/hour |

> **Use the App Access Token** (APP_ID|SECRET format). It never expires and has 25× higher limits.

---

### 8.2 Telegram Bot Token

Required only if your URL list contains Telegram message links.

#### Step 1 — Create a Bot

1. Open Telegram and search for **@BotFather**
2. Send the command: `/newbot`
3. Choose a name for your bot (e.g., `CII Checker Bot`)
4. Choose a username ending in `bot` (e.g., `cii_checker_bot`)
5. BotFather will send you a token like:
   ```
   7123456789:AAFxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
   ```

#### Step 2 — Enter in the App

1. Open Status Checker
2. Paste the token in the **Telegram Bot Token** field
3. Click **✓** to validate — you should see `✅ @cii_checker_bot`
4. Click **💾 Save Tokens**

> **Note:** The bot checks Telegram messages by attempting to forward them. No special permissions are needed — just the bot token.

---

## 9. How to Use

### Step 1 — Prepare your URL list

Accepted formats:

| Format | Notes |
|--------|-------|
| `.txt` | One URL per line |
| `.csv` | URLs in any column; first row can be header |
| `.xlsx` | URLs in any column of the first sheet |

Example `.txt`:
```
https://www.instagram.com/reel/ABC123/
https://www.facebook.com/reel/987654321/
https://www.youtube.com/shorts/xxxxxxxxxxx
https://t.me/channelname/123
```

### Step 2 — Load URLs

- Click **📁 Browse File** to load a file, OR
- Paste URLs directly into the text box

### Step 3 — Name your Session

Click **▶ Start Check** → a dialog will ask for a session name.

Enter something meaningful like:
```
Batch_Client_Warner_May2026
```

Files will be saved as: `Batch_Client_Warner_May2026_2026-05-15--14-30-00.csv`

### Step 4 — Monitor Progress

Watch the **Live Log** tab. Each URL shows:
```
[14:30:45] ✅ ACTIVE  https://www.instagram.com/reel/ABC123/  —  Reel Title Here
[14:30:47] ❌ DOWN    https://www.facebook.com/reel/987654321/
[14:30:49] ⚠️ ERROR   https://t.me/channelname/123
```

### Step 5 — Stop or Pause

- **⏸ Pause** — pauses after the current URL; click again to resume
- **⏹ Stop** — stops and saves all results collected so far

### Step 6 — Get Results

Results auto-save to `Status_Checker_History/` as a CSV file.

---

## 10. Understanding Results

| Status | Meaning |
|--------|---------|
| `ACTIVE` | Content is live and visible |
| `DOWN` | Content has been removed / URL returns 404 |
| `ERROR` | Could not determine status (network issue, timeout, etc.) |

> **ERROR ≠ DOWN.** Error means the check itself failed (e.g., Tor not ready, timeout). Re-run failed URLs using **🔁 Retry** in the History tab.

---

## 11. Session & History

Every run creates a named session. Switch to the **🕐 History** tab to see all past sessions.

Each session card shows:
- Session name and timestamp
- Count of ACTIVE / DOWN / ERROR / Total
- State: ✅ Complete | ⏸ Partial | 🔄 Running

**Actions available:**

| Button | What it does |
|--------|-------------|
| **📂 Open** | Opens the CSV file in Excel |
| **▶ Resume** | Continues an interrupted session from where it stopped |
| **🔁 Retry (N)** | Re-checks only the URLs that returned DOWN or ERROR |

---

## 12. Output Files

All files saved in `Status_Checker_History/` next to the EXE.

### CSV columns

| Column | Description |
|--------|-------------|
| `url` | Original URL checked |
| `status` | `ACTIVE` / `DOWN` / `ERROR` |
| `title` | Page/content title if found |
| `platform` | Detected platform name |
| `checked_at` | Timestamp of the check |

### Other files

| File | Purpose |
|------|---------|
| `SessionName_timestamp.csv` | Full results |
| `SessionName_timestamp_meta.json` | Session summary (counts, state) |
| `SessionName_timestamp_checkpoint.json` | Resume data (deleted when complete) |
| `config.json` | Saved tokens and settings |

---

## 13. Building the EXE

Requires Python + PyInstaller installed.

```powershell
# Place icon.ico in the project folder, then:
.\build.ps1
```

Build steps performed automatically:
1. Check Python installation
2. Install all dependencies via pip
3. Run PyInstaller with `StatusChecker.spec`
4. Output: `dist\StatusChecker.exe`

> After building, copy `status-checker.py` and `icon.ico` into the `dist\` folder alongside the EXE.

---

## 14. Troubleshooting

### Tor is slow to start
- First run downloads Tor (~50 MB) — wait a few minutes
- Subsequent runs start in 5–10 seconds
- If stuck, check your internet connection or firewall

### All Instagram/Facebook results show ERROR
- Your Meta App Token may be missing or expired
- Re-enter the token and click ✓ to validate
- Make sure the app has the **oEmbed** product added (see Section 8.1)

### Telegram results show ERROR
- Verify your Bot Token is correct
- Click ✓ in the Telegram field to validate

### App icon not showing correctly
- Place `icon.ico` next to `StatusChecker.exe`
- Restart the application

### Black console window appears briefly
- This was a known bug (Tor subprocess) — fixed in latest version
- Rebuild the EXE using `.\build.ps1`

### CSV opens with garbled characters in Excel
- The CSV uses UTF-8 with BOM — Excel should handle it automatically
- If not: Open Excel → Data → From Text/CSV → select the file → set encoding to UTF-8

---

## 15. Project Credits

```
╔══════════════════════════════════════════════════════════════╗
║         Copyright Integrity International (CII)             ║
║              Status Checker — Tor Edition v1.01             ║
╚══════════════════════════════════════════════════════════════╝

Developer        :  Sanjana Sharma
Contributor      :  Rahul Yadav
Under Guidance of:  Mr. Kiran Rao  (TCO — Technology Compliance Officer, CII)

Organization     :  Copyright Integrity International
                    Protecting intellectual property across digital platforms.

Purpose          :  Internal tool for automated content takedown verification.
                    Not for public distribution.
```

---

## License

This software is proprietary and confidential.  
Developed exclusively for **Copyright Integrity International (CII)**.  
Unauthorized copying, distribution, or use is strictly prohibited.

© 2026 Copyright Integrity International. All rights reserved.
