# Deployment Guide

## 1. Host and prerequisites

Verified on this workstation:

| Item | Value |
| --- | --- |
| OS | Windows 11 10.0.26200 |
| CPU | Intel Core i5-14490F (10C/16T) |
| RAM | 15.8 GB |
| Disk | D: 468 GB free |
| GPU | NVIDIA GeForce RTX 5060 Ti 8 GB |
| Driver | 610.88 (CUDA driver 13.3) |
| Python | 3.12.12 (project venv at `.venv`) |
| Node | 22.19.0 |
| Git | 2.52.0 bundled detection |
| Docker / WSL | not installed |

The application itself has no Docker requirement. For candidate **code** execution a
real sandbox (container/VM/restricted user) is required; until then only data-only
candidates are executed.

## 2. Install

```powershell
cd "D:\Auto Research\auto-research"

# Python environment already exists; recreate if needed:
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[gpu]"

# Frontend (already built; rebuild after changes)
cd web
npm.cmd install --no-audit --no-fund
npm.cmd run build
cd ..

# Initialize DB, directories and harness registry
.\.venv\Scripts\python.exe -m auto_research.cli init
.\.venv\Scripts\python.exe -m auto_research.cli doctor
```

## 3. Local start

```powershell
.\start.ps1
# or:
.\.venv\Scripts\python.exe -m auto_research.cli serve --host 127.0.0.1 --port 8080
```

`serve` spawns exactly one research worker unless `--no-worker` is passed. The worker
holds `runs/worker.lock`; a second worker exits instead of double-running research.

Open `http://127.0.0.1:8080` and create the first administrator (setup is available
only while zero users exist).

### Ports

- `8080` — HTTP control plane (default)
- `5173` — Vite dev server only during frontend development (do not use for deployment)

## 4. LAN access

```powershell
.\start.ps1 -Lan -Port 8080
# or
.\.venv\Scripts\python.exe -m auto_research.cli serve --lan --host 0.0.0.0 --port 8080
```

On this host the CLI printed:

```text
Auto Research Lab  http://127.0.0.1:8080
LAN                http://192.168.1.7:8080
```

Behavior:

- Binds `0.0.0.0` only when `--lan` is explicit.
- Computes the local /24 if no `allowed_lan_cidrs` are configured.
- Keeps authentication and CSRF enabled.
- Does **not** modify Windows Firewall, router NAT, or public exposure.

### Firewall (user action, not executed by the app)

If another device cannot connect, the user may add an inbound rule **for the private
profile only**, scoped to the LAN subnet. Example (review before running):

```powershell
New-NetFirewallRule -DisplayName "Auto Research Lab 8080" -Direction Inbound `
  -Protocol TCP -LocalPort 8080 -Profile Private -Action Allow `
  -RemoteAddress 192.168.1.0/24
```

Do not expose the port to the public internet. `0.0.0.0` is not a security boundary.

### Cross-device acceptance

A second authorized device was **not available** during this build. Local-interface
access was verified; cross-device reachability remains `BLOCKED` until the user tests
from a phone/tablet/PC on the same LAN and records the result.

## 5. HTTPS (recommended for long-term LAN use)

The app serves plain HTTP. Put a TLS reverse proxy in front of it, for example Caddy:

```caddyfile
https://lab.example.lan {
    reverse_proxy 127.0.0.1:8080
    tls internal
}
```

Then set `web.secure_cookie: true` in `configs/default.yaml` (or `AR_` override) so the
session cookie is marked Secure. HTTPS is **not configured** in this build; the recipe
is provided because long-lived LAN sessions and credentials should not travel in clear
text.

## 6. Autostart (optional, user opt-in)

The app does not install services or change startup policy. To run at logon, create a
Task Scheduler task with:

```text
Program:   D:\Auto Research\auto-research\.venv\Scripts\python.exe
Arguments: -m auto_research.cli serve --host 127.0.0.1 --port 8080
Start in:  D:\Auto Research\auto-research
```

Use “Run only when user is logged on” unless you have verified a headless/service
context. Desktop harnesses normally require an interactive logged-in session.

## 7. Operations

### Health

```powershell
Invoke-RestMethod http://127.0.0.1:8080/api/health
```

### Logs

- `runs/logs/worker.out` — worker output when spawned by `serve`.
- Per-run stdout/stderr are stored as artifacts and linked from experiments.
- Uvicorn logs go to the console (or your process supervisor).

### Backup

```powershell
.\.venv\Scripts\python.exe scripts\backup_db.py
```

Uses SQLite's online backup API, runs `PRAGMA quick_check`, and writes a manifest under
`runs/backups/`. Restore by stopping the app, replacing `runs/auto_research.db` with a
backup, and starting again. Artifacts are content-addressed; copy `runs/artifacts/`
along with the DB for complete evidence.

### Upgrade

```powershell
# stop the app
.\.venv\Scripts\python.exe -m pip install -e .
cd web; npm.cmd run build; cd ..
# start again
```

Migrations are applied by `init_db()` on startup. Back up first.

### Troubleshooting

| Symptom | Check |
| --- | --- |
| `another research worker already owns this data directory` | A worker is already running; use one. Stop the stale process only after confirming it is yours. |
| Worker offline | Check `runs/logs/worker.out`; run `doctor`; ensure `runs/worker.lock` is not held by a live process. |
| Report unavailable | Baseline/finalization may not have completed; regenerate from the Report tab. |
| 401 on API | Session expired; log in again. |
| 403 on POST | CSRF header missing/stale; refresh the page. |
| LAN unreachable | Firewall/private profile/subnet; verify the printed IP. |
| GPU telemetry unavailable | `nvidia-smi` path/driver; the UI will show unavailable, not zero. |

## 8. Uninstall / cleanup

Do not delete `runs/` unless you intend to remove research evidence. To reset the UI
only, stop the app and move `runs/auto_research.db*` aside (keep artifacts if needed).
The project itself can be removed by deleting the `auto-research` directory when the
user confirms no evidence is needed.
