# How to set this app up on a new machine

A step-by-step guide to get **Agent Sessions UI** from nothing to running on another Mac. It
assumes you have never seen the project. Each step says how to check that it worked.

Time needed: about 10 minutes, most of it downloading dependencies.

## 0. What you need

| Need | Why | How to check | Install (Homebrew) |
|---|---|---|---|
| macOS | The only platform this was built and tested on. The Finder folder picker and the start-at-login service are macOS only. (Linux and Windows: see [section 11](#11-linux-and-windows-not-tested), untested.) | `sw_vers` | |
| Git | Get the code | `git --version` | `brew install git` |
| Python **3.11 or newer** (3.13 is what this was built on) | The backend | `python3.13 --version` | `brew install python@3.13` |
| Node.js and npm | Builds the web page | `node --version` | `brew install node` |
| Internet | Downloads dependencies (Python packages and npm packages) | | |
| *Optional:* **Claude Code** CLI | So there are Claude sessions to browse and control. Take-over needs version 2.1.269 or newer | `claude --version` | see Anthropic's install page |
| *Optional:* **GitHub Copilot** CLI | The same, for Copilot sessions | `copilot --version` | see GitHub's install page |
| *Optional:* Microsoft Edge | Only to run the browser tests | | |

You do not need either CLI to run the app. With neither installed it starts with an empty list.
With one installed, that one works.

Developed and tested on macOS with Python 3.13 and Node 26. Older Node versions are untested.
**Linux and Windows have never been tried**: [section 11](#11-linux-and-windows-not-tested)
has a best-effort walk-through, clearly marked as unverified.

> **If `git` complains about an Xcode licence**, run `sudo xcodebuild -license` once in a
> terminal and accept it.

## 1. Get the code onto the machine

This repository has **no remote yet** (it has never been pushed anywhere), so pick the option that
fits how you want to move it. Whichever you choose, you end with a normal git checkout.

### Option A: from a git remote (once you have pushed it)

```bash
git clone <repository-url> ~/code/agent-sessions-ui
cd ~/code/agent-sessions-ui
```

Replace `<repository-url>` with the address of wherever you host it. (Pushing is a separate
decision: this project has not chosen a host or a licence yet.)

### Option B: offline, with a git bundle (keeps the full history)

On the **old** machine, in the project folder:

```bash
git bundle create ~/agent-sessions-ui.bundle --all
```

Copy `agent-sessions-ui.bundle` to the new machine (AirDrop, USB stick, `scp`...). Then on the
**new** machine:

```bash
git clone ~/agent-sessions-ui.bundle ~/code/agent-sessions-ui
cd ~/code/agent-sessions-ui
git branch --show-current        # should print: main
```

### Option C: copy the folder (not recommended)

If you copy the project folder, **leave out** `backend/.venv`, `node_modules`,
`frontend/node_modules`, `frontend/dist`, `data` and `logs`. The Python environment contains
absolute paths and breaks when moved, and together they are over 600 MB. Setup (next step)
rebuilds all of them. For example:

```bash
rsync -a --exclude backend/.venv --exclude node_modules --exclude frontend/node_modules \
  --exclude frontend/dist --exclude data --exclude logs --exclude .git \
  old-mac:code/agent-sessions-ui/ ~/code/agent-sessions-ui/
```

(Without `.git` you lose the history and `scripts/verify.sh` cannot scan files.)

**Check:** `ls` in the project folder shows `backend`, `frontend`, `scripts`, `docs`, `config`,
`README.md`.

## 2. Run the one-step setup

```bash
cd ~/code/agent-sessions-ui
scripts/setup.sh
```

This script:

1. finds the newest Python 3.11 or later and creates a virtual environment in `backend/.venv`,
2. installs the Python dependencies (FastAPI, uvicorn, psutil, PyYAML and both agent SDKs) plus
   the test tools,
3. installs the npm packages and builds the web page into `frontend/dist`.

It prints `Setup complete.` and the next steps when it finishes. Use
`scripts/setup.sh --no-dev` to skip the test tools if you only want to run the app.

**If it stops**, the message says why. The common causes are in
[Troubleshooting](#9-troubleshooting).

## 3. Start the app

```bash
backend/.venv/bin/python scripts/serve.py
```

Leave that terminal open and go to **http://127.0.0.1:8770** in your browser.

Check it from another terminal:

```bash
curl -s http://127.0.0.1:8770/api/health          # {"status":"ok"}
curl -s http://127.0.0.1:8770/api/providers       # which providers loaded, and which were skipped
```

To use another port: `AGENT_UI_PORT=9000 backend/.venv/bin/python scripts/serve.py`.

The server **only listens on this machine** (127.0.0.1) and rejects any request whose `Host`
header is not `localhost` or `127.0.0.1`. That is deliberate, so open it as `127.0.0.1` or
`localhost`, never by the machine's network name or IP address.

**What you should see on a brand-new machine:** an empty session list ("No sessions yet"). That
is correct until the CLIs have created some sessions.

## 4. Sign in to the CLIs

The app stores no passwords or keys. It uses the sign-in that each CLI already has, and reads the
sessions those tools write to disk:

| Provider | Reads from | Sign in by |
|---|---|---|
| Claude Code | `~/.claude` | running `claude` once and signing in |
| GitHub Copilot | `~/.copilot` | running `copilot` once and signing in |

Use each tool for a bit, then reload the page: the sessions appear within about 10 seconds. If a
provider's folder does not exist, `/api/providers` lists it under `skipped` as `"not installed"`
and the other provider keeps working.

To point at a different folder, edit `config/providers.json`:

```json
{ "providers": { "claude": { "enabled": true, "home": "/path/to/another/.claude" } } }
```

## 5. Keep it running (optional): start at login

This installs a macOS LaunchAgent that starts the server when you log in and restarts it if it
crashes.

```bash
backend/.venv/bin/python scripts/install_startup.py --print    # preview, changes nothing
backend/.venv/bin/python scripts/install_startup.py            # install and start now
```

Then use **http://127.0.0.1:8770** as before. Logs go to `logs/server.log`.

```bash
launchctl print gui/$(id -u)/com.agent-sessions-ui | head     # is it running?
launchctl kickstart -k gui/$(id -u)/com.agent-sessions-ui     # restart it
backend/.venv/bin/python scripts/install_startup.py --uninstall   # remove it
```

Notes:

- The service points at **this folder's** paths. If you move the folder, uninstall and install
  again.
- It serves the built web page. After pulling new code, rebuild (`npm run build`) and restart it
  (the `kickstart` line).
- Do not run the service and the development servers (section 7) as your control surface at the
  same time: each treats the other's sessions as "someone else's", so a session you take over in
  one looks read-only in the other.

## 6. Check that the installation is healthy (optional)

```bash
# Backend tests only (about 20 seconds, no browser needed):
cd backend && .venv/bin/python -m pytest -q && cd ..

# Everything: web build, unit tests, browser tests in headless Microsoft Edge,
# lint, type checks and a scan for personal data. Needs Microsoft Edge installed.
scripts/verify.sh

# Prove the committed code works from scratch: clones it into a temp folder, sets it up,
# tests it and starts it. Needs internet.
scripts/check-clean-clone.sh
```

`scripts/verify.sh` ends with `ALL GREEN` when everything passes. All tests use made-up data in
temporary folders and never touch your real `~/.claude` or `~/.copilot`.

## 7. Development mode (optional)

If you want to change the code, with automatic reload:

```bash
npm install            # once, in the project root (installs the dev-server helper)
npm run dev            # API on 127.0.0.1:8765 (reloads on change), page on http://127.0.0.1:5173
```

To keep those running after you close the terminal:

```bash
scripts/dev-detached.sh start      # also: stop | status
```

They stop at logout or reboot. The login service above is the one that survives reboots.

## 8. Settings and files you may want to know about

| Path | What it is | Moves with the code? |
|---|---|---|
| `config/providers.json` | Which providers are on, and where their data lives | Yes |
| `backend/ask-rules.json` | Operations that always ask you first (`git push`, edits to `.env`, ...). Created with defaults on first run. | No: it is yours; copy it if you customised it |
| `config/jobs/*.json` | Agent jobs for the Stories screen. Copy `work-items.example.json` to `work-items.json` and edit it. | Yes (but your real tracker details should stay out of git) |
| `data/` | The search index (rebuilt automatically), pins, job caches | No: created fresh. Copy `data/pins.json` if you want your pins |
| `logs/` | `server.log` (rotated at 5 MB) | No |
| `~/.claude`, `~/.copilot` | **Your actual sessions.** Not part of this project | Copy separately only if you want the history on the new machine. They contain private conversation data. |

Environment variables (all optional): `AGENT_UI_PORT` (default 8770), `COPILOT_HOME`,
`CLAUDE_CONFIG_DIR`, `COPILOT_CLI_PATH`, `EDGE_PATH` (browser tests).

## 9. Troubleshooting

| What you see | Likely cause | Fix |
|---|---|---|
| `Python 3.11 or later is required` | Only an older Python is installed | `brew install python@3.13`, then run `scripts/setup.sh` again |
| `Node.js is required` | Node is not installed | `brew install node` |
| `git` or `xcodebuild` asks about a licence | Xcode command line tools licence not accepted | `sudo xcodebuild -license` |
| `npm install` fails with a 403 or registry error | A company network or mirror blocks the default registry | Create `frontend/.npmrc` containing `registry=https://registry.npmjs.org/`, then run setup again |
| Page is blank or old after pulling new code | The built page is out of date | `npm run build` (inside `frontend/`), then reload. If it runs as the login service, restart it too. |
| Backend change has no effect | The server does not reload by itself | Restart it (`launchctl kickstart ...`) or use dev mode |
| `Address already in use` | Something else is using port 8770 | `lsof -nP -iTCP:8770 -sTCP:LISTEN`, stop that, or use `AGENT_UI_PORT=9000` |
| `400` or "Invalid host header" | You opened it by IP or machine name | Use `http://127.0.0.1:8770` or `http://localhost:8770` |
| `Operation not permitted` when listing the project folder | macOS privacy blocks the terminal from reading Documents | System Settings, Privacy & Security, Files and Folders (or Full Disk Access): allow your terminal app, then open a new terminal. Or keep the project outside Documents. |
| A session says "read-only, held by terminal ttysNNN" | A terminal still has that session open | Go to that terminal and exit the session. The page notices within about 5 seconds. |
| Take over is refused for a Claude session | Claude Code is older than 2.1.269, or its status data could not be read | Update Claude Code |
| Model dropdown is empty or a text box for Copilot | The Copilot runtime is not installed or could not start | Install the Copilot CLI, or type a model id. Claude's list is built in. |
| Thinking level and context size are greyed out for Claude | Claude Code fixes them when a session starts; only the model can change mid-session | Set them in the **New session** dialog instead |
| `Browse…` does nothing or says no dialog is available | The dialog opens on the machine running the server and needs a desktop session. Linux also needs `zenity`, `kdialog` or Python's `tkinter`. Over SSH there is no screen. | Paste the folder path instead (`~` works). On Windows the dialog can open behind other windows: check the taskbar. |
| `ModuleNotFoundError` or odd import errors | The virtual environment was copied from another machine | Delete `backend/.venv` and run `scripts/setup.sh` again |

## 10. Update and uninstall

**Update** (after getting new code by any of the options in step 1):

```bash
scripts/setup.sh                                              # reinstalls dependencies, rebuilds the page
launchctl kickstart -k gui/$(id -u)/com.agent-sessions-ui     # only if you use the login service
```

**Uninstall:** run `scripts/install_startup.py --uninstall` if you installed the login service,
then delete the project folder. Nothing else is installed outside it. Your sessions in `~/.claude`
and `~/.copilot` are not touched.

## 11. Linux and Windows (not tested)

> **Status: nothing in this section has been run.** The project was built and tested on macOS
> only. This is a best-effort guide based on reading the code, and every step is unverified. If
> something here does not work, trust the error over this page, and the macOS steps above remain
> the reference.

### What should and should not work

| Part | Linux | Windows (native) | Why |
|---|---|---|---|
| Backend, web page, API | Likely works | Likely works | Python, FastAPI and React are cross-platform |
| Process ownership ("held by a terminal") | Likely works | Unverified | Uses `psutil`, which is cross-platform. The *files* it reads (Claude status files, Copilot lock files) have only been seen on macOS. |
| `scripts/setup.sh`, `verify.sh`, `check-clean-clone.sh` | Likely work (bash; the clean-clone check also needs `lsof`) | **Do not run** | bash scripts |
| `npm run dev`, `npm start`, `dev-detached.sh` | Likely work | **Do not run** | They hard-code `backend/.venv/bin/python` (on Windows it is `backend\.venv\Scripts\python.exe`) |
| Browse… (folder picker) | Uses `zenity`, `kdialog` or Tk if present (untested) | Uses a PowerShell folder dialog (untested) | Pasting the path always works |
| Start at login (`install_startup.py`) | Not available | Not available | macOS `launchctl` only. Equivalents below. |
| Backend tests | Likely pass | Expect some failures | Some tests use POSIX facts (process 1, file permissions) |
| Browser tests | Need `EDGE_PATH` set | Do not run | They look for Edge at its macOS path and start the server with a Unix path |

### Linux

Install Git, Python 3.11 or newer (with the `venv` module), Node.js and npm from your package
manager. Distribution Node packages are often old: if the build fails, install a current Node
from nodesource or `nvm`. For example on Debian or Ubuntu:

```bash
sudo apt install git python3 python3-venv nodejs npm lsof
```

Then follow steps 1 to 4 of this guide unchanged (`scripts/setup.sh`, then
`backend/.venv/bin/python scripts/serve.py`).

Start at login with a systemd **user** service (untested). Create
`~/.config/systemd/user/agent-sessions-ui.service`:

```ini
[Unit]
Description=Agent Sessions UI

[Service]
WorkingDirectory=%h/code/agent-sessions-ui
ExecStart=%h/code/agent-sessions-ui/backend/.venv/bin/python scripts/serve.py
Environment=AGENT_UI_PORT=8770
Restart=on-failure

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now agent-sessions-ui
loginctl enable-linger "$USER"          # keep it running when you are logged out
journalctl --user -u agent-sessions-ui  # logs
```

### Windows

There are two routes. **Route A is much more likely to work**, because the project's scripts are
bash scripts.

**Route A: WSL 2 (recommended).** Install WSL (`wsl --install` in an administrator PowerShell),
open the Linux shell, and follow the Linux instructions above *inside WSL*, keeping the project
in the Linux filesystem (for example `~/code/...`, not `/mnt/c/...`). Open
`http://127.0.0.1:8770` in your Windows browser.

> **Important safety limit.** The app only sees sessions in the folder it is pointed at, and it
> can only see *Linux-side* processes. If your Claude or Copilot CLIs run **on Windows**, their
> sessions live in your Windows profile and WSL cannot see those processes. If you point
> `config/providers.json` at `/mnt/c/Users/<you>/.claude`, **the app cannot tell when a Windows
> terminal has a session open, so its "read-only while a terminal holds it" protection does not
> hold.** Do not take over sessions in that setup. Install the CLIs inside WSL instead, so the
> sessions and the processes are on the same side.

**Route B: native Windows (PowerShell).** Install Git, Python 3.11 or newer and Node.js (for
example `winget install Git.Git Python.Python.3.13 OpenJS.NodeJS`), open a new PowerShell in the
project folder and run the steps by hand, because the scripts cannot run:

```powershell
py -3.13 -m venv backend\.venv
backend\.venv\Scripts\python -m pip install -r backend\requirements.txt
npm --prefix frontend install
npm --prefix frontend run build
backend\.venv\Scripts\python scripts\serve.py
```

Then open `http://127.0.0.1:8770`. Things to expect:

- The Copilot CLI is found with `shutil.which("copilot")`, which on Windows also matches
  `copilot.exe` or `copilot.cmd` on your `PATH`. If it is not found, set `COPILOT_CLI_PATH` to
  its full path.
- Start at login (untested): create a scheduled task that runs the same command at logon, for
  example `schtasks /Create /SC ONLOGON /TN AgentSessionsUI /TR "\"C:\path\to\backend\.venv\Scripts\python.exe\" \"C:\path\to\scripts\serve.py\""`.
  Check it with `schtasks /Query /TN AgentSessionsUI`.
- Whether the app correctly detects a terminal holding a Windows session is unverified.

### What would make Windows supported for real
Replacing the bash scripts with one cross-platform Python setup script, removing the hard-coded
`bin/python` paths, adding a Windows start-at-login option, and re-checking the session file
layouts and process ownership on a real Windows machine. None of that has been done.

## Reaching it from another computer

Do not expose the port to your network: the app has no accounts, and it refuses non-local `Host`
headers by design. If you need it on another machine, tunnel it over SSH instead, which keeps it
private (this should work with the `Host` check, as the tunnelled address is `localhost`, but it
has not been tested):

```bash
ssh -L 8770:127.0.0.1:8770 your-mac        # then browse http://localhost:8770 on the other machine
```
