# Hermod-Valheim

On-demand Valheim server: Discord-controlled start/stop, Terraform + Ansible with Prometheus/Grafana observability.

> **Status:** Phase 1 — running the dedicated server by hand on a local box (WSL2 / Ubuntu) and wrapping it in a Python CLI.

---

## Roadmap

- [x] Install SteamCMD and the Valheim dedicated server
- [x] Run the server by hand and join from a PC
- [x] `hermond.py start` — launch in background with PID + log file
- [ ] `hermond.py stop` — SIGINT, wait for save, SIGKILL as last resort
- [ ] `hermond.py status` — PID alive + "Game server connected" in log
- [ ] `hermond.py backup` — zip worlds on every stop, keep last N
- [ ] Discord bot controlling start/stop
- [ ] Cloud deploy (Terraform + Ansible)
- [ ] Observability (Prometheus + Grafana)

---

## Requirements

- Ubuntu (WSL2, VM, or bare metal) with ~4 GB RAM free for the server
- Python 3 with a virtualenv
- A dedicated non-sudo `steam` user to run the server

---

## Setup

### 1. Create the `steam` user

Run as your **normal (sudo) user**:

```bash
sudo useradd -m -s /bin/bash steam
```

The server runs as `steam` so a compromise doesn't get admin rights. `steam` is intentionally **not** in sudoers — do all `apt`/`sudo` steps as your own user.

### 2. Install SteamCMD (as your sudo user)

```bash
sudo add-apt-repository -y multiverse
sudo dpkg --add-architecture i386
sudo apt update
sudo apt install steamcmd
```

On Ubuntu it installs to `/usr/games/steamcmd`.

### 3. Install the Valheim dedicated server (as `steam`)

```bash
sudo -u steam /usr/games/steamcmd +force_install_dir /home/steam/valheim \
  +login anonymous +app_update 896660 validate +quit
```

Success looks like `Success! App '896660' fully installed.` Re-run the same command to update.

### 4. Python environment

```bash
python3 -m venv .venv
.venv/bin/pip install python-dotenv
```

### 5. Configure `.env`

Create a `.env` in the repo root (it is git-ignored — never commit it):

```ini
SERVER_NAME="MyServer"
WORLD_NAME="MyWorld"
SERVER_PASSWORD="change-me"     # min 5 chars, must not contain SERVER_NAME
SERVER_PORT=2456
SERVER_PUBLIC=0                 # 1 = show in public server list
VALHEIM_DIR="/home/steam/valheim"
```

---

## Running the server

### Option A — by hand (foreground)

As the `steam` user:

```bash
cd ~/valheim
export SteamAppId=892970
export LD_LIBRARY_PATH=./linux64:$LD_LIBRARY_PATH
./valheim_server.x86_64 -name "MyServer" -port 2456 -world "MyWorld" -password "change-me" -public 0
```

`start.sh` in this repo contains the same commands as a template.

The server is ready when the log shows **`Game server connected`**. The first start generates the world and takes a minute or two.

### Option B — via the Python wrapper (background)

```bash
.venv/bin/python hermond.py start
```

- Reads settings from `.env`
- Starts the server detached from the terminal (`start_new_session=True`)
- Writes `hermod.pid` and `hermod.log` into `VALHEIM_DIR`
- Refuses to start a second copy if one is already running; cleans up stale PID files
- Prints a JSON result, e.g. `{"started": true, "pid": 1234, "log_file": "..."}`

Watch the log:

```bash
tail -f /home/steam/valheim/hermod.log
```

> The process user must be able to write to `VALHEIM_DIR` — run as `steam`, or point `VALHEIM_DIR` somewhere your user owns.

---

## Stopping the server safely

| Action | Effect |
|---|---|
| **Ctrl+C** (once, then wait 10–30 s) | SIGINT → Valheim **saves the world** and exits. Correct way. |
| **Ctrl+Z** | **Suspends** the process — no save, still holds the ports. Avoid. Recover with `fg` then Ctrl+C. |
| `kill -INT <pid>` | Same as Ctrl+C, for a background server (e.g. started by `hermond.py`). |
| `kill -9 <pid>` | Last resort only — skips the save. |

Find a running server: `pgrep -a valheim`.

Valheim also autosaves every 30 minutes.

---

## Joining

### From the same PC (WSL2)

```bash
hostname -I     # use the first address, e.g. 172.21.x.x — ignore 172.17.0.1 (Docker)
```

In Valheim: **Join Game → Join IP → `<wsl-ip>:2456`**. The WSL IP changes after WSL restarts.

Alternatively, enable mirrored networking in `C:\Users\<you>\.wslconfig` and use `127.0.0.1:2456`:

```ini
[wsl2]
networkingMode=mirrored
memory=6GB
```

Then `wsl --shutdown` from PowerShell.

### Friends (outside your network)

The WSL IP is private to your PC. Options:

1. **Crossplay join code (easiest)** — add `-crossplay` to the launch args; a join code appears in the log. No port forwarding needed.
2. **Port forwarding** — mirrored WSL networking + Windows Firewall allow UDP 2456–2457 + router forward UDP 2456–2457. Doesn't work behind CGNAT.
3. **Tailscale / ZeroTier** — friends join via your VPN IP.

Ports used: **UDP 2456–2457**.

---

## World files

```
/home/steam/.config/unity3d/IronGate/Valheim/worlds_local/
  MyWorld.db    # world data
  MyWorld.fwl   # world metadata
  *.old         # Valheim's own previous-save backups
```

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `steam is not in the sudoers file` | Expected. `exit` back to your own user for `sudo` commands. |
| SteamCMD: `Failed to install app '896660' (Missing configuration)` | Re-run the install. If it persists, add `+app_info_update 1` before `+app_update`, or clear `~/Steam/appcache` and retry. |
| `./valheim_server.x86_64: not found` | Install didn't complete — `ls ~/valheim` should list the binary, not just `steamapps`. |
| Pasted commands get garbled (`-$ $ $ port`) | `steam`'s shell is `sh`. Paste one line at a time, or `sudo usermod -s /bin/bash steam`. |
| Can't join from Windows | Use the WSL IP (not `localhost`) — WSL2 localhost forwarding is TCP-only; Valheim is UDP. |

---

## Project layout

```
hermond.py        # CLI: start (done), stop (stub)
start.sh          # manual start template
.env              # server settings + password (git-ignored)
requirement.txt   # Python dependencies
```
