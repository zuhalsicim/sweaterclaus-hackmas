# 🎅 SweaterClaus 9000 🧶 — Gloriously Tacky Holiday SRE & Repo Roast Agent

> **Fly.io Hack-mas 2026 Submission** — Built for **The Ugliest Sweater Award ($1,000)**, **Grand Prize ($2,500)**, and **Deepgram Partner Prize**
>
> **Live Public Sprite Demo:** https://sp-sweaterclaus-b7tco.sprites.app  
> **GitHub Repository:** https://github.com/zuhalsicim/sweaterclaus-hackmas

SweaterClaus 9000 is a persistent personal holiday SRE agent running on **Fly.io Sprites 2** (`sp-sweaterclaus`) that knits any GitHub repository into a **custom Fair-Isle Ugly Christmas Sweater SVG**, roasts your real commits out loud using **Deepgram Aura-2 TTS**, transcribes your spoken engineering sins via **Deepgram Nova-3 STT**, and audits your **Fly.io Machines** fleet for idle holiday credit burners — **with ZERO raw provider API keys inside the Sprite**.

## Architecture (3 Zero-Secret Fly.io Sprites Connectors)

```mermaid
flowchart LR
  User["Browser (1996 Fair-Isle CRT UI + 8-bit Jingle Synth)"] -->|"Public HTTPS"| Sprite["Fly.io Sprite: sp-sweaterclaus (Python 3.14 + SQLite Disk)"]
  Sprite -->|"http://sprite.internal/v1/gateway/github/..."| GH["GitHub OAuth Connector (Zero token on Sprite)"]
  Sprite -->|"http://sprite.internal/v1/gateway/custom_api/..."| FLY["Fly.io Machines Connector (Zero token on Sprite)"]
  Sprite -->|"http://sprite.internal/v1/gateway/deepgram/..."| DG["Deepgram Connector: Nova-3 STT + Aura-2 TTS (Zero key on Sprite)"]
```

## What SweaterClaus 9000 Actually Does

1. **Git-Log Knitting Engine (`POST /api/roast`):**
   - Fetches live repository metadata, recent commits, PRs, and issues through the **GitHub OAuth Sprites Connector**.
   - Scores real engineering habits (**Naughty vs. Nice 0–100**): Friday-afternoon pushes, midnight-oil commits, chaotic messages (`fix`, `wip`, `oops`), missing OSI license, open PR tinsel backlog, and issue chimney depth.
   - Procedurally knits a **downloadable Fair-Isle Ugly Christmas Sweater SVG** (`/api/sweater/<id>.svg`) with knit V-stitch texture, blinking animated LED collar bulbs, commit-chaos woven heatmap band, and coal/tree motifs.
   - Calls **Deepgram Aura-2 TTS** (`aura-2-apollo-en`) through the **Deepgram Sprites Connector** to speak a tailored Santa roast of your repo, caching the MP3 on the Sprite's persistent disk across sleep/wake cycles.
2. **Santa's Voice Confession Booth (`POST /api/confess`):**
   - Record an engineering sin in your browser microphone (or use 1-click presets / text).
   - Audio uploads straight to **Deepgram Nova-3 STT** (`/v1/listen?model=nova-3`) through the **Deepgram Sprites Connector**, gets judged Naughty/Nice with a specific Hack-mas penance, and replies in **Deepgram Aura-2 Santa Voice Audio**.
3. **Zero-Secret Connector Proof & Fly.io Sleigh Fleet Audit (`GET /api/proof`, `GET /api/fleet`):**
   - Live-audits `os.environ` inside the running Sprite, verifying **`0` raw provider API keys** (`GITHUB_TOKEN`, `DEEPGRAM_API_KEY`, `FLY_API_TOKEN` all strictly absent).
   - Calls the **Fly.io Machines Sprites Connector** to inspect org apps and warn about active machines burning holiday credits.
4. **Persistent Wall of Shame & Retro Visitor Hit Counter:**
   - Stored in SQLite (`/home/sprite/sweaterclaus/data/roasts.db`) on the Sprite's persistent disk, surviving Sprite sleep/suspend and checkpoints.

## Deploy on a Fly.io Sprite

```bash
fly sprites create -o personal sp-sweaterclaus
fly sprites config update --url-auth public -o personal -s sp-sweaterclaus

# Configure GitHub, Fly.io Machines, and Deepgram connectors in the Fly.io dashboard
# with Sprite prefix "sp-sweaterclaus" (or "sp"), keeping all credentials off the Sprite.

fly sprites file push -o personal -s sp-sweaterclaus server.py /home/sprite/sweaterclaus/server.py
fly sprites file push -o personal -s sp-sweaterclaus index.html /home/sprite/sweaterclaus/index.html
fly sprites services register -o personal -s sp-sweaterclaus http --port 8080 --cwd /home/sprite/sweaterclaus -- python3 server.py
```

## Run Unit Tests Locally

```bash
python -m unittest discover -v -s tests
```

## License

MIT
