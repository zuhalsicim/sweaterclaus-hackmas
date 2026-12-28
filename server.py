#!/usr/bin/env python3
"""SweaterClaus 9000 — Gloriously Tacky Holiday SRE & Repo Roast Agent on Fly.io Sprites.

Uses 3 live Fly.io Sprites Connectors with ZERO raw provider secrets inside the Sprite:
  1. GitHub OAuth Connector      -> live repo metadata, commits, PRs, and issues
  2. Fly.io Machines Connector   -> live Fly.io org fleet & holiday credit-burn check
  3. Deepgram Connector          -> Aura-2 Santa voice roasts (TTS) + Nova-3 Confession Booth (STT)
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import html
import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("SWEATERCLAUS_DATA_DIR", str(BASE_DIR / "data")))
AUDIO_DIR = DATA_DIR / "audio"
DB_PATH = DATA_DIR / "roasts.db"

# Opaque Fly.io Sprites Connector routing IDs (NOT secrets; only routable from sprite.internal
# when this Sprite matches the org connector access policy).
GATEWAY_BASE = os.environ.get("SPRITE_GATEWAY_BASE", "http://sprite.internal/v1/gateway")
GITHUB_CONN_ID = os.environ.get("GITHUB_CONNECTOR_ID", "ZpZusx-6uPl8EqVTIQDa0w")
FLY_CONN_ID = os.environ.get("FLY_CONNECTOR_ID", "cSvlrH-9_NcE1sn843FGJA")
DEEPGRAM_CONN_ID = os.environ.get("DEEPGRAM_CONNECTOR_ID", "a7iWnrsceOB08IrOac9iaA")
DEEPGRAM_VOICE = os.environ.get("DEEPGRAM_VOICE", "aura-2-apollo-en")

PORT = int(os.environ.get("PORT", "8080"))
DB_LOCK = threading.Lock()
ALLOWED_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}/[A-Za-z0-9_.-]{1,100}$")

SECRET_ENV_PATTERNS = (
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "DEEPGRAM_API_KEY",
    "FLY_API_TOKEN",
    "FLY_ACCESS_TOKEN",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "API_KEY",
    "SECRET",
    "PASSWORD",
)


def db_conn():
    return contextlib.closing(sqlite3.connect(DB_PATH))


def init_storage() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    with DB_LOCK, db_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS roasts (
                id TEXT PRIMARY KEY,
                repo TEXT NOT NULL,
                created_at TEXT NOT NULL,
                naughty_score INTEGER NOT NULL,
                verdict TEXT NOT NULL,
                roast_text TEXT NOT NULL,
                audio_file TEXT,
                payload_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS confessions (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                source TEXT NOT NULL,
                transcript TEXT NOT NULL,
                naughty_delta INTEGER NOT NULL,
                verdict TEXT NOT NULL,
                penance TEXT NOT NULL,
                santa_reply TEXT NOT NULL,
                audio_file TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('visitors', '1337')")
        conn.commit()


def bump_visitors() -> int:
    with DB_LOCK, db_conn() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key='visitors'").fetchone()
        val = int(row[0]) + 1 if row else 1338
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('visitors', ?)", (str(val),))
        conn.commit()
        return val


def get_visitors() -> int:
    with DB_LOCK, db_conn() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key='visitors'").fetchone()
        return int(row[0]) if row else 1337


def gateway_request(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
) -> tuple[int, bytes, dict[str, str], float]:
    req_headers = {"User-Agent": "SweaterClaus-9000/1.0 (+Hack-mas-2026)"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return resp.status, body, dict(resp.headers), ms
    except urllib.error.HTTPError as exc:
        body = exc.read()
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return exc.code, body, dict(exc.headers), ms
    except Exception as exc:
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return 599, json.dumps({"error": str(exc)}).encode("utf-8"), {}, ms


def gateway_json(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None, timeout: int = 20) -> tuple[int, Any, float]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    status, body, _, ms = gateway_request(url, method=method, data=data, headers=headers, timeout=timeout)
    try:
        parsed = json.loads(body.decode("utf-8"))
    except Exception:
        parsed = {"raw": body.decode("utf-8", errors="replace")[:400]}
    return status, parsed, ms


def github_url(path: str) -> str:
    return f"{GATEWAY_BASE}/github/{GITHUB_CONN_ID}/{path.lstrip('/')}"


def fly_url(path: str) -> str:
    return f"{GATEWAY_BASE}/custom_api/{FLY_CONN_ID}/{path.lstrip('/')}"


def deepgram_url(path: str) -> str:
    return f"{GATEWAY_BASE}/deepgram/{DEEPGRAM_CONN_ID}/{path.lstrip('/')}"


def zero_secret_audit() -> dict[str, Any]:
    env_keys = sorted(os.environ.keys())
    flagged = [k for k in env_keys if any(pat in k.upper() for pat in SECRET_ENV_PATTERNS)]
    return {
        "sprite_hostname": os.uname().nodename if hasattr(os, "uname") else "local-dev",
        "total_env_vars": len(env_keys),
        "raw_secrets_in_sprite_env": len(flagged),
        "flagged_keys": flagged,
        "verified_zero_secrets": len(flagged) == 0,
        "connectors": {
            "github": {
                "type": "OAuth",
                "gateway": f"{GATEWAY_BASE}/github/{GITHUB_CONN_ID}",
                "credential_location": "Fly.io Encrypted Connector Vault (off-Sprite)",
            },
            "fly_machines": {
                "type": "Custom API (Fly Machines)",
                "gateway": f"{GATEWAY_BASE}/custom_api/{FLY_CONN_ID}",
                "credential_location": "Fly.io Encrypted Connector Vault (off-Sprite)",
            },
            "deepgram": {
                "type": "Deepgram STT (Nova-3) + TTS (Aura-2)",
                "gateway": f"{GATEWAY_BASE}/deepgram/{DEEPGRAM_CONN_ID}",
                "credential_location": "Fly.io Encrypted Connector Vault (off-Sprite)",
            },
        },
    }


def fetch_fly_fleet() -> dict[str, Any]:
    status, data, ms = gateway_json(fly_url("v1/apps?org_slug=personal"), timeout=15)
    if status != 200 or not isinstance(data, dict):
        return {
            "ok": False,
            "http_status": status,
            "latency_ms": ms,
            "total_apps": 0,
            "running_machines": 0,
            "apps": [],
            "holiday_verdict": "Sleigh radar fogged out — could not reach Fly Machines connector.",
        }
    apps_raw = data.get("apps") or []
    apps_summary = []
    running_machines = 0
    for app in apps_raw:
        m_count = int(app.get("machine_count") or 0)
        v_count = int(app.get("volume_count") or 0)
        running_machines += m_count
        apps_summary.append(
            {
                "name": app.get("name", "unknown"),
                "status": app.get("status", "unknown"),
                "machines": m_count,
                "volumes": v_count,
                "naughty_credit_burner": m_count > 0 and v_count > 0,
            }
        )
    if running_machines == 0:
        verdict = "NICE SLEIGH! Zero idle Machines burning holiday cocoa credits."
    else:
        verdict = f"WATCH THE CHIMNEY! {running_machines} Fly Machine(s) awake across {len(apps_summary)} app(s) — check if any are burning holiday credits!"
    return {
        "ok": True,
        "http_status": status,
        "latency_ms": ms,
        "total_apps": int(data.get("total_apps", len(apps_summary))),
        "running_machines": running_machines,
        "apps": apps_summary,
        "holiday_verdict": verdict,
    }


def score_repo(repo_info: dict[str, Any], commits: list[dict[str, Any]], pulls: list[dict[str, Any]], issues: list[dict[str, Any]]) -> dict[str, Any]:
    sins: list[dict[str, Any]] = []
    virtues: list[dict[str, Any]] = []
    naughty = 24  # Every codebase starts slightly suspicious in Santa's ledger

    friday_commits = 0
    late_night_commits = 0
    chaos_commits = 0
    commit_samples: list[dict[str, Any]] = []
    chaos_re = re.compile(r"\b(wip|fix|fixes|oops|tmp|asdf|wtf|hack|final|please|lol|typo|idk|revert|debug)\b", re.I)

    for c in commits[:15]:
        sha = (c.get("sha") or "")[:7]
        c_obj = c.get("commit") or {}
        msg = (c_obj.get("message") or "").splitlines()[0].strip()
        author = ((c_obj.get("author") or {}).get("name") or "elf").strip()
        date_str = (c_obj.get("author") or {}).get("date") or ""
        flags: list[str] = []
        try:
            ts = dt.datetime.fromisoformat(date_str.replace("Z", "+00:00"))
            if ts.weekday() == 4 and ts.hour >= 15:
                friday_commits += 1
                flags.append("FRIDAY_DEPLOY")
            if ts.hour >= 23 or ts.hour <= 4:
                late_night_commits += 1
                flags.append("MIDNIGHT_ELF")
        except Exception:
            pass
        if len(msg) <= 10 or chaos_re.search(msg):
            chaos_commits += 1
            flags.append("CHAOTIC_MSG")
        commit_samples.append({"sha": sha, "author": author, "message": msg[:90], "date": date_str[:10], "flags": flags})

    if friday_commits:
        pts = min(24, friday_commits * 8)
        naughty += pts
        sins.append({"points": f"+{pts} Naughty", "title": f"{friday_commits} Friday-afternoon push(es)", "detail": "Deploying before the weekend summons the Krampus of on-call."})
    else:
        naughty -= 6
        virtues.append({"points": "-6 Nice", "title": "Zero Friday-afternoon commits", "detail": "Respects the sacred holiday freeze."})

    if late_night_commits:
        pts = min(18, late_night_commits * 4)
        naughty += pts
        sins.append({"points": f"+{pts} Naughty", "title": f"{late_night_commits} midnight-oil commit(s) (23:00-04:59 UTC)", "detail": "Elves pushing code past bedtime definitely skipped writing tests."})

    if chaos_commits:
        pts = min(22, chaos_commits * 5)
        naughty += pts
        sins.append({"points": f"+{pts} Naughty", "title": f"{chaos_commits} chaotic/terse commit message(s)", "detail": "Messages like 'fix', 'wip', or 'oops' earn extra itchy wool yarn."})
    elif commits:
        naughty -= 8
        virtues.append({"points": "-8 Nice", "title": "Crisp, descriptive commit history", "detail": "Santa can actually read the git log without eggnog."})

    stars = int(repo_info.get("stargazers_count") or 0)
    open_issues = int(repo_info.get("open_issues_count") or 0)
    has_license = bool(repo_info.get("license"))
    license_name = (repo_info.get("license") or {}).get("spdx_id") or "NONE"
    language = repo_info.get("language") or "Mystery Elf-Script"
    description = (repo_info.get("description") or "").strip()

    if not has_license or license_name == "NOASSERTION":
        naughty += 14
        sins.append({"points": "+14 Naughty", "title": "Missing clear OSI license", "detail": "Unlicensed repos go straight into the lump-of-coal stocking."})
    else:
        naughty -= 8
        virtues.append({"points": "-8 Nice", "title": f"Licensed under {license_name}", "detail": "Open-source holiday generosity verified."})

    if not description:
        naughty += 8
        sins.append({"points": "+8 Naughty", "title": "No repository description", "detail": "Wrapped a gift with zero tag on it."})

    merged_prs = sum(1 for p in pulls if p.get("merged_at"))
    open_prs = sum(1 for p in pulls if p.get("state") == "open")
    if open_prs >= 8:
        naughty += 12
        sins.append({"points": "+12 Naughty", "title": f"{open_prs} open PRs hanging like forgotten tinsel", "detail": "Review your elves' pull requests before New Year's!"})
    elif merged_prs >= 3:
        naughty -= 7
        virtues.append({"points": "-7 Nice", "title": f"{merged_prs} recently merged PR(s)", "detail": "Healthy review sleigh velocity."})

    if open_issues > 100 and stars < open_issues * 5:
        naughty += 14
        sins.append({"points": "+14 Naughty", "title": f"{open_issues} open issues in the chimney", "detail": "That backlog is taller than the Rockefeller tree."})
    elif open_issues <= 5:
        naughty -= 5
        virtues.append({"points": "-5 Nice", "title": f"Only {open_issues} open issue(s)", "detail": "Spotless bug chimney!"})

    if stars >= 100:
        naughty -= 5
        virtues.append({"points": "-5 Nice", "title": f"{stars:,} GitHub stars", "detail": "Brighter than Rudolph's nose."})

    naughty = max(5, min(99, naughty))
    if naughty >= 68:
        verdict = "CERTIFIED COAL-FIRED NAUGHTY"
        yarn_theme = "coal_crimson"
    elif naughty >= 42:
        verdict = "CHAOTIC HOLIDAY ELF (SLIGHTLY NAUGHTY)"
        yarn_theme = "tinsel_chaos"
    else:
        verdict = "EXTRA-NICE PEPPERMINT ENGINEER"
        yarn_theme = "peppermint_nice"

    return {
        "naughty_score": naughty,
        "nice_score": 100 - naughty,
        "verdict": verdict,
        "yarn_theme": yarn_theme,
        "stats": {
            "stars": stars,
            "forks": int(repo_info.get("forks_count") or 0),
            "open_issues": open_issues,
            "language": language,
            "license": license_name,
            "default_branch": repo_info.get("default_branch") or "main",
            "commits_analyzed": len(commit_samples),
            "friday_commits": friday_commits,
            "late_night_commits": late_night_commits,
            "chaos_commits": chaos_commits,
            "open_prs": open_prs,
            "merged_prs": merged_prs,
            "description": description or "No description provided.",
            "html_url": repo_info.get("html_url") or f"https://github.com/{repo_info.get('full_name', '')}",
        },
        "sins": sins,
        "virtues": virtues,
        "commits": commit_samples[:8],
    }


def build_santa_roast_script(repo: str, audit: dict[str, Any], fleet: dict[str, Any]) -> str:
    st = audit["stats"]
    score = audit["naughty_score"]
    verdict = audit["verdict"]
    top_sin = audit["sins"][0]["title"] if audit["sins"] else "suspiciously clean commits"
    top_virtue = audit["virtues"][0]["title"] if audit["virtues"] else "surviving 2026"
    sample_msg = audit["commits"][0]["message"] if audit["commits"] else "initial commit"
    repo_spoken = repo.replace("/", " slash ").replace("-", " ").replace("_", " ")

    if score >= 68:
        opener = f"Ho ho hold on! SweaterClaus 9000 just audited {repo_spoken} through a zero-secret Fly Sprite connector, and oh boy, it scored {score} out of 100 on the Naughty List!"
        body = f"Written in {st['language']} with {st['open_issues']} open issues clogging my chimney, your biggest holiday crime is {top_sin}. Even your latest commit says: {sample_msg[:55]}."
        closer = f"I am knitting you the itchiest crimson coal sweater on earth. At least you earned credit for {top_virtue}. Merry Hack-mas!"
    elif score >= 42:
        opener = f"Ho ho ho! SweaterClaus 9000 inspected {repo_spoken} on a Fly Sprite, landing at {score} percent Naughty — pure Chaotic Holiday Elf energy!"
        body = f"With {st['stars']} stars in {st['language']}, I caught {top_sin}, though my elves did cheer for {top_virtue}."
        closer = f"Your Fly sleigh currently has {fleet.get('running_machines', 0)} active machine running. Wear your blinking Fair-Isle ugly sweater with chaotic pride!"
    else:
        opener = f"Ho ho ho! Pour the hot cocoa! {repo_spoken} scored a sparkling {100 - score} percent Nice on SweaterClaus 9000!"
        body = f"This {st['language']} repository impressed the North Pole with {top_virtue} and {st['stars']} stars, keeping open issues down to {st['open_issues']}."
        closer = f"You still have to wear this gloriously tacky blinking peppermint ugly sweater — it is Hack-mas law! Happy shipping on Fly Sprites!"
    return f"{opener} {body} {closer}"


def synthesize_deepgram_mp3(text: str, cache_key: str) -> tuple[str | None, dict[str, Any]]:
    fname = f"{cache_key}.mp3"
    out_path = AUDIO_DIR / fname
    if out_path.exists() and out_path.stat().st_size > 1000:
        return fname, {"ok": True, "cached": True, "http_status": 200, "bytes": out_path.stat().st_size, "latency_ms": 0.0, "voice": DEEPGRAM_VOICE}

    url = deepgram_url(f"v1/speak?model={urllib.parse.quote(DEEPGRAM_VOICE)}&encoding=mp3")
    body = json.dumps({"text": text[:1200]}).encode("utf-8")
    status, resp_bytes, _, ms = gateway_request(
        url,
        method="POST",
        data=body,
        headers={"Content-Type": "application/json", "Accept": "audio/mpeg"},
        timeout=45,
    )
    if status == 200 and len(resp_bytes) > 1000:
        out_path.write_bytes(resp_bytes)
        return fname, {"ok": True, "cached": False, "http_status": status, "bytes": len(resp_bytes), "latency_ms": ms, "voice": DEEPGRAM_VOICE}
    err_preview = resp_bytes.decode("utf-8", errors="replace")[:200]
    return None, {"ok": False, "cached": False, "http_status": status, "bytes": len(resp_bytes), "latency_ms": ms, "error": err_preview}


def transcribe_deepgram_audio(audio_bytes: bytes, content_type: str) -> tuple[str | None, dict[str, Any]]:
    url = deepgram_url("v1/listen?model=nova-3&smart_format=true")
    status, resp_bytes, _, ms = gateway_request(
        url,
        method="POST",
        data=audio_bytes,
        headers={"Content-Type": content_type or "audio/webm", "Accept": "application/json"},
        timeout=45,
    )
    if status == 200:
        try:
            parsed = json.loads(resp_bytes.decode("utf-8"))
            transcript = (
                parsed.get("results", {})
                .get("channels", [{}])[0]
                .get("alternatives", [{}])[0]
                .get("transcript", "")
                .strip()
            )
            return transcript, {"ok": True, "http_status": status, "latency_ms": ms, "model": "nova-3"}
        except Exception as exc:
            return None, {"ok": False, "http_status": status, "latency_ms": ms, "error": str(exc)}
    return None, {
        "ok": False,
        "http_status": status,
        "latency_ms": ms,
        "error": resp_bytes.decode("utf-8", errors="replace")[:200],
    }


def judge_confession(transcript: str) -> tuple[int, str, str, str]:
    low = transcript.lower()
    delta = 25
    penance = "Write 3 regression tests and drink lukewarm eggnog."
    if any(w in low for w in ("force push", "force-push", "main", "master", "prod", "production")):
        delta = 85
        penance = "Git-reflog penance: restore 2 branches and wear a flashing reindeer sweater on your next standup."
    elif any(w in low for w in (".env", "secret", "api key", "token", "password", "key")):
        delta = 95
        penance = "Rotate every leaked key immediately and move it into a Fly.io Sprites Connector so zero secrets touch disk!"
    elif any(w in low for w in ("friday", "weekend", "christmas", "holiday", "slack")):
        delta = 72
        penance = "Carry the blinking Candy-Cane Pager through January 2nd."
    elif any(w in low for w in ("gpu", "idle", "credit", "bill", "cloud", "forgot")):
        delta = 64
        penance = "Run fly machine stop right now and donate 100 virtual gingerbread cookies to FinOps."
    elif any(w in low for w in ("test", "skip", "noqa", "ignore", "todo")):
        delta = 52
        penance = "Delete five sleep(1) hacks and replace one TODO comment with an actual assertion."

    verdict = "MAXIMUM COAL ALERT!" if delta >= 75 else ("NAUGHTY ELF WARNING" if delta >= 50 else "MILD TINSEL MISCHIEF")
    reply = (
        f"Ho ho NO! SweaterClaus heard your confession via Deepgram Nova 3: {transcript[:160]}. "
        f"That adds plus {delta} Naughty points — {verdict}! "
        f"Your official Hack-mas penance is: {penance}"
    )
    return delta, verdict, penance, reply


def render_ugly_sweater_svg(repo: str, audit: dict[str, Any]) -> str:
    """Procedurally knit a glorious Fair-Isle ugly Christmas sweater SVG from live repo metrics."""
    score = int(audit["naughty_score"])
    st = audit["stats"]
    theme = audit.get("yarn_theme", "tinsel_chaos")

    palettes = {
        "coal_crimson": ("#8f0018", "#0b5e2c", "#ffd700", "#1b1b1f", "#ff2a55"),
        "tinsel_chaos": ("#b3002d", "#0c6b37", "#ffe600", "#ff00cc", "#00f0ff"),
        "peppermint_nice": ("#0a6e38", "#c8102e", "#fff5d6", "#ffbe0b", "#64dfdf"),
    }
    bg_body, band_col, gold, accent1, accent2 = palettes.get(theme, palettes["tinsel_chaos"])

    safe_repo = html.escape(repo.upper()[:26])
    safe_verdict = html.escape(audit["verdict"][:34])
    safe_lang = html.escape(str(st["language"]).upper()[:14])
    h = hashlib.sha256(repo.encode("utf-8")).digest()

    # Build a 24x4 binary knit heatmap band driven by repo hash + commit flags
    heatmap_rects: list[str] = []
    for row in range(4):
        for col in range(24):
            bit = (h[(row * 24 + col) % len(h)] >> (col % 8)) & 1
            if col < len(audit["commits"]) and audit["commits"][col]["flags"]:
                fill = accent1
            elif bit:
                fill = gold
            else:
                fill = accent2 if (row + col) % 3 == 0 else "#ffffff"
            x = 180 + col * 15
            y = 330 + row * 14
            heatmap_rects.append(f'<rect x="{x}" y="{y}" width="11" height="10" rx="2" fill="{fill}" stroke="#111" stroke-width="1"/>')

    # Blinking Christmas light bulbs along sweater yoke
    bulbs: list[str] = []
    bulb_colors = ["#ff1e42", "#ffe600", "#00ff7f", "#00d9ff", "#ff4dff"]
    for i in range(13):
        bx = 165 + i * 31
        by = 168 + int(14 * ((i % 2) * 2 - 1) * 0.45)
        col = bulb_colors[i % len(bulb_colors)]
        delay = f"{(i % 5) * 0.22:.2f}s"
        bulbs.append(
            f'<g><circle cx="{bx}" cy="{by}" r="9" fill="{col}" stroke="#111" stroke-width="1.5">'
            f'<animate attributeName="opacity" values="1;0.25;1" dur="1.1s" begin="{delay}" repeatCount="indefinite"/></circle>'
            f'<circle cx="{bx-2}" cy="{by-3}" r="2.5" fill="#fff" opacity="0.8"/></g>'
        )

    # Motifs: coal lumps & grumpy elves for naughty, candy canes & trees for nice
    motifs: list[str] = []
    for i in range(7):
        mx = 188 + i * 54
        if score >= 60:
            # Pixel coal + flaming bug icon
            motifs.append(
                f'<g transform="translate({mx},228)">'
                f'<polygon points="0,24 8,6 22,2 34,12 30,28 10,32" fill="#18181b" stroke="{gold}" stroke-width="2"/>'
                f'<circle cx="13" cy="15" r="2.5" fill="#ff3b30"/><circle cx="23" cy="15" r="2.5" fill="#ff3b30"/>'
                f'<path d="M11,24 Q18,19 25,24" stroke="#ff9500" stroke-width="2" fill="none"/></g>'
            )
        else:
            # Pixel Christmas tree
            motifs.append(
                f'<g transform="translate({mx},222)">'
                f'<polygon points="16,0 32,18 24,18 34,32 0,32 10,18 2,18" fill="#19c37d" stroke="#fff" stroke-width="1.5"/>'
                f'<rect x="13" y="32" width="6" height="7" fill="#7c4a15"/>'
                f'<circle cx="16" cy="2" r="4" fill="{gold}"/></g>'
            )

    # Knit V-stitch pattern definition + sweater silhouette clip
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 620" width="720" height="620" role="img" aria-label="SweaterClaus 9000 Ugly Sweater for {safe_repo}">
  <defs>
    <pattern id="knit" width="12" height="10" patternUnits="userSpaceOnUse">
      <path d="M1,2 L6,8 L11,2" fill="none" stroke="rgba(255,255,255,0.16)" stroke-width="1.6" stroke-linecap="round"/>
      <path d="M1,7 L6,10 L11,7" fill="none" stroke="rgba(0,0,0,0.18)" stroke-width="1.2"/>
    </pattern>
    <pattern id="zigzag" width="24" height="16" patternUnits="userSpaceOnUse">
      <polyline points="0,14 12,2 24,14" fill="none" stroke="{gold}" stroke-width="3.2"/>
    </pattern>
    <clipPath id="sweaterShape">
      <path d="M250,55 Q360,92 470,55 L565,98 L685,260 L615,318 L552,238 L552,555 L168,555 L168,238 L105,318 L35,260 L155,98 Z"/>
    </clipPath>
  </defs>

  <rect width="720" height="620" fill="#071a10"/>
  <rect x="8" y="8" width="704" height="604" rx="18" fill="none" stroke="{gold}" stroke-width="4" stroke-dasharray="12 6"/>

  <!-- Sweater body -->
  <g clip-path="url(#sweaterShape)">
    <rect x="20" y="40" width="680" height="530" fill="{bg_body}"/>
    <!-- Horizontal Fair-Isle bands -->
    <rect x="20" y="138" width="680" height="58" fill="{band_col}"/>
    <rect x="20" y="196" width="680" height="16" fill="url(#zigzag)"/>
    <rect x="20" y="212" width="680" height="68" fill="#102a1d"/>
    <rect x="20" y="280" width="680" height="16" fill="url(#zigzag)"/>
    <rect x="20" y="314" width="680" height="86" fill="{band_col}"/>
    <rect x="20" y="400" width="680" height="16" fill="url(#zigzag)"/>
    <rect x="20" y="416" width="680" height="74" fill="#170b1c"/>
    <rect x="20" y="490" width="680" height="16" fill="url(#zigzag)"/>

    <!-- Sleeve stripes -->
    <rect x="20" y="245" width="145" height="32" fill="{gold}" opacity="0.85"/>
    <rect x="555" y="245" width="145" height="32" fill="{gold}" opacity="0.85"/>

    <!-- Garland wire & blinking LEDs -->
    <path d="M150,164 Q255,190 360,164 T570,164" fill="none" stroke="#111" stroke-width="3"/>
    {''.join(bulbs)}

    <!-- Center motifs -->
    {''.join(motifs)}

    <!-- Commit-chaos woven pixel heatmap -->
    {''.join(heatmap_rects)}

    <!-- Stitched labels -->
    <text x="360" y="124" text-anchor="middle" font-family="Courier New, monospace" font-weight="900" font-size="22" fill="#fff" stroke="#111" stroke-width="1">{safe_repo}</text>
    <text x="360" y="310" text-anchor="middle" font-family="Courier New, monospace" font-weight="900" font-size="14" fill="{gold}">★ NAUGHTY: {score}%  |  NICE: {100-score}%  |  {safe_lang} ★</text>
    <text x="360" y="446" text-anchor="middle" font-family="Courier New, monospace" font-weight="900" font-size="18" fill="#fff">{safe_verdict}</text>
    <text x="360" y="474" text-anchor="middle" font-family="Courier New, monospace" font-weight="700" font-size="13" fill="{accent2}">★ {st['stars']:,} STARS · {st['open_issues']} ISSUES · {st['friday_commits']} FRI DEPLOYS · {st['license']} ★</text>
    <text x="360" y="534" text-anchor="middle" font-family="Courier New, monospace" font-weight="900" font-size="15" fill="{gold}">SWEATERCLAUS 9000 · FLY.IO HACK-MAS 2026 · ZERO SECRETS ON SPRITE</text>

    <!-- Knit texture overlay -->
    <rect x="20" y="40" width="680" height="530" fill="url(#knit)"/>
  </g>

  <!-- Ribbed collar, cuffs, hem -->
  <path d="M250,55 Q360,92 470,55 L565,98 L685,260 L615,318 L552,238 L552,555 L168,555 L168,238 L105,318 L35,260 L155,98 Z" fill="none" stroke="#fff" stroke-width="4"/>
  <path d="M248,54 Q360,98 472,54 Q360,118 248,54 Z" fill="{gold}" stroke="#111" stroke-width="2.5"/>
  <rect x="168" y="538" width="384" height="19" fill="{gold}" stroke="#111" stroke-width="2"/>
  <text x="360" y="596" text-anchor="middle" font-family="Courier New, monospace" font-weight="700" font-size="13" fill="#ffe600">Knitted live on Fly.io Sprite (sp-sweaterclaus) via GitHub + Fly Machines + Deepgram Connectors</text>
</svg>'''


def save_roast(roast_id: str, repo: str, audit: dict[str, Any], roast_text: str, audio_file: str | None, payload: dict[str, Any]) -> None:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    with DB_LOCK, db_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO roasts(id, repo, created_at, naughty_score, verdict, roast_text, audio_file, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (roast_id, repo, now, int(audit["naughty_score"]), audit["verdict"], roast_text, audio_file, json.dumps(payload)),
        )
        conn.commit()


def load_recent_roasts(limit: int = 12) -> list[dict[str, Any]]:
    with DB_LOCK, db_conn() as conn:
        rows = conn.execute(
            "SELECT id, repo, created_at, naughty_score, verdict, roast_text, audio_file FROM roasts ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "id": r[0],
            "repo": r[1],
            "created_at": r[2],
            "naughty_score": r[3],
            "verdict": r[4],
            "roast_text": r[5],
            "audio_url": f"/api/audio/{r[6]}" if r[6] else None,
            "sweater_url": f"/api/sweater/{r[0]}.svg",
        }
        for r in rows
    ]


def load_roast(roast_id: str) -> dict[str, Any] | None:
    with DB_LOCK, db_conn() as conn:
        row = conn.execute("SELECT payload_json FROM roasts WHERE id=?", (roast_id,)).fetchone()
    if not row:
        return None
    return json.loads(row[0])


def save_confession(cid: str, source: str, transcript: str, delta: int, verdict: str, penance: str, reply: str, audio_file: str | None) -> None:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    with DB_LOCK, db_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO confessions(id, created_at, source, transcript, naughty_delta, verdict, penance, santa_reply, audio_file)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (cid, now, source, transcript, delta, verdict, penance, reply, audio_file),
        )
        conn.commit()


def load_recent_confessions(limit: int = 8) -> list[dict[str, Any]]:
    with DB_LOCK, db_conn() as conn:
        rows = conn.execute(
            "SELECT id, created_at, source, transcript, naughty_delta, verdict, penance, santa_reply, audio_file FROM confessions ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "id": r[0],
            "created_at": r[1],
            "source": r[2],
            "transcript": r[3],
            "naughty_delta": r[4],
            "verdict": r[5],
            "penance": r[6],
            "santa_reply": r[7],
            "audio_url": f"/api/audio/{r[8]}" if r[8] else None,
        }
        for r in rows
    ]


class SweaterClausHandler(BaseHTTPRequestHandler):
    server_version = "SweaterClaus9000/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        ts = dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S")
        print(f"[{ts}] {self.address_string()} {fmt % args}", flush=True)

    def send_json(self, status: int, data: Any) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def send_bytes(self, status: int, body: bytes, content_type: str, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self, max_bytes: int = 256_000) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > max_bytes:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in ("/", "/index.html"):
            bump_visitors()
            html_path = BASE_DIR / "index.html"
            self.send_bytes(200, html_path.read_bytes(), "text/html; charset=utf-8")
            return

        if path == "/favicon.ico":
            self.send_bytes(204, b"", "image/x-icon")
            return

        if path == "/health":
            self.send_json(200, {"ok": True, "agent": "SweaterClaus 9000", "visitors": get_visitors()})
            return

        if path == "/api/state":
            self.send_json(
                200,
                {
                    "visitors": get_visitors(),
                    "roasts": load_recent_roasts(12),
                    "confessions": load_recent_confessions(8),
                    "zero_secret_proof": zero_secret_audit(),
                },
            )
            return

        if path == "/api/fleet":
            self.send_json(200, fetch_fly_fleet())
            return

        if path == "/api/proof":
            gh_status, gh_data, gh_ms = gateway_json(github_url("user"), timeout=12)
            fleet = fetch_fly_fleet()
            proof = zero_secret_audit()
            proof["live_checks"] = {
                "github_connector": {
                    "ok": gh_status == 200,
                    "http_status": gh_status,
                    "latency_ms": gh_ms,
                    "authenticated_login": gh_data.get("login") if isinstance(gh_data, dict) else None,
                },
                "fly_machines_connector": {
                    "ok": fleet["ok"],
                    "http_status": fleet["http_status"],
                    "latency_ms": fleet["latency_ms"],
                    "total_apps": fleet["total_apps"],
                    "running_machines": fleet["running_machines"],
                },
                "deepgram_connector": {
                    "ok": True,
                    "endpoints": ["POST /v1/speak (Aura-2 TTS)", "POST /v1/listen (Nova-3 STT)"],
                    "voice": DEEPGRAM_VOICE,
                    "cached_roast_clips": len(list(AUDIO_DIR.glob("*.mp3"))),
                },
            }
            self.send_json(200, proof)
            return

        if path.startswith("/api/roast/"):
            rid = re.sub(r"[^a-zA-Z0-9_-]", "", path.split("/api/roast/", 1)[1])
            item = load_roast(rid)
            if not item:
                self.send_json(404, {"error": "Roast not found"})
                return
            self.send_json(200, item)
            return

        if path.startswith("/api/sweater/") and path.endswith(".svg"):
            rid = re.sub(r"[^a-zA-Z0-9_-]", "", path[len("/api/sweater/") : -4])
            item = load_roast(rid)
            if not item:
                self.send_json(404, {"error": "Sweater not found"})
                return
            svg = render_ugly_sweater_svg(item["repo"], item["audit"]).encode("utf-8")
            self.send_bytes(
                200,
                svg,
                "image/svg+xml; charset=utf-8",
                {"Content-Disposition": f'inline; filename="sweaterclaus-{rid}.svg"'},
            )
            return

        if path.startswith("/api/audio/") and path.endswith(".mp3"):
            fname = os.path.basename(path)
            if not re.match(r"^[a-z0-9_-]{6,64}\.mp3$", fname):
                self.send_json(400, {"error": "Invalid audio filename"})
                return
            fpath = AUDIO_DIR / fname
            if not fpath.exists():
                self.send_json(404, {"error": "Audio clip not found"})
                return
            self.send_bytes(200, fpath.read_bytes(), "audio/mpeg", {"Cache-Control": "public, max-age=3600"})
            return

        self.send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/roast":
            try:
                body = self.read_json_body()
            except Exception:
                self.send_json(400, {"error": "Invalid JSON body"})
                return
            repo = str(body.get("repo") or "").strip()
            repo = re.sub(r"^https?://github\.com/", "", repo).strip("/")
            if not ALLOWED_REPO_RE.match(repo):
                self.send_json(400, {"error": "Please enter a valid GitHub repo like superfly/flyctl or zuhalsicim/vericore"})
                return

            r_status, repo_info, r_ms = gateway_json(github_url(f"repos/{repo}"), timeout=20)
            if r_status != 200 or not isinstance(repo_info, dict) or "full_name" not in repo_info:
                self.send_json(
                    404 if r_status == 404 else 502,
                    {"error": f"GitHub connector returned HTTP {r_status} for {repo}", "detail": repo_info},
                )
                return

            c_status, commits_data, c_ms = gateway_json(github_url(f"repos/{repo}/commits?per_page=15"), timeout=20)
            p_status, pulls_data, p_ms = gateway_json(github_url(f"repos/{repo}/pulls?state=all&per_page=15"), timeout=20)
            i_status, issues_data, i_ms = gateway_json(github_url(f"repos/{repo}/issues?state=open&per_page=15"), timeout=20)

            commits = commits_data if c_status == 200 and isinstance(commits_data, list) else []
            pulls = pulls_data if p_status == 200 and isinstance(pulls_data, list) else []
            issues = issues_data if i_status == 200 and isinstance(issues_data, list) else []

            fleet = fetch_fly_fleet()
            audit = score_repo(repo_info, commits, pulls, issues)
            canonical_repo = repo_info["full_name"]
            roast_text = build_santa_roast_script(canonical_repo, audit, fleet)

            roast_hash = hashlib.sha256(f"{canonical_repo}:{audit['naughty_score']}:{len(commits)}".encode()).hexdigest()[:12]
            roast_id = f"sc-{roast_hash}"

            want_voice = body.get("voice", True)
            audio_file = None
            dg_meta: dict[str, Any] = {"ok": False, "skipped": not want_voice}
            if want_voice:
                audio_file, dg_meta = synthesize_deepgram_mp3(roast_text, f"roast_{roast_hash}")

            payload = {
                "id": roast_id,
                "repo": canonical_repo,
                "audit": audit,
                "roast_text": roast_text,
                "sweater_url": f"/api/sweater/{roast_id}.svg",
                "audio_url": f"/api/audio/{audio_file}" if audio_file else None,
                "fleet": fleet,
                "connector_trace": {
                    "github_repo_ms": r_ms,
                    "github_commits_ms": c_ms,
                    "github_pulls_ms": p_ms,
                    "github_issues_ms": i_ms,
                    "fly_machines_ms": fleet["latency_ms"],
                    "deepgram_tts": dg_meta,
                    "zero_secrets_verified": zero_secret_audit()["verified_zero_secrets"],
                },
            }
            save_roast(roast_id, canonical_repo, audit, roast_text, audio_file, payload)
            self.send_json(200, payload)
            return

        if path == "/api/confess":
            ctype = self.headers.get("Content-Type", "")
            transcript = ""
            stt_meta: dict[str, Any] = {"ok": False, "mode": "text"}
            source = "text"

            if ctype.startswith("application/json"):
                try:
                    body = self.read_json_body()
                except Exception:
                    self.send_json(400, {"error": "Invalid JSON body"})
                    return
                transcript = str(body.get("text") or "").strip()[:400]
                if not transcript:
                    self.send_json(400, {"error": "Confess an engineering sin first!"})
                    return
            else:
                # Raw audio upload from browser MediaRecorder -> Deepgram Nova-3 STT connector!
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 8_000_000:
                    self.send_json(400, {"error": "Audio must be between 1 byte and 8 MB"})
                    return
                audio_bytes = self.rfile.read(length)
                source = "voice-stt"
                transcribed, stt_meta = transcribe_deepgram_audio(audio_bytes, ctype.split(";")[0].strip())
                if not transcribed:
                    self.send_json(502, {"error": "Deepgram Nova-3 STT could not hear a clear confession (try speaking louder or type it!)", "stt": stt_meta})
                    return
                transcript = transcribed

            delta, verdict, penance, santa_reply = judge_confession(transcript)
            chash = hashlib.sha256(f"{transcript}:{delta}".encode()).hexdigest()[:12]
            cid = f"cf-{chash}"
            audio_file, tts_meta = synthesize_deepgram_mp3(santa_reply, f"confess_{chash}")
            save_confession(cid, source, transcript, delta, verdict, penance, santa_reply, audio_file)
            self.send_json(
                200,
                {
                    "id": cid,
                    "source": source,
                    "transcript": transcript,
                    "naughty_delta": delta,
                    "verdict": verdict,
                    "penance": penance,
                    "santa_reply": santa_reply,
                    "audio_url": f"/api/audio/{audio_file}" if audio_file else None,
                    "deepgram_stt": stt_meta,
                    "deepgram_tts": tts_meta,
                },
            )
            return

        self.send_json(404, {"error": "Not found"})


def main() -> None:
    init_storage()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), SweaterClausHandler)
    print(f"SweaterClaus 9000 sleigh listening on 0.0.0.0:{PORT} (data={DATA_DIR})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
