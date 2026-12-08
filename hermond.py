"""
This file contains the main logic for the Hermond application, 
which is responsible for monitoring, managing system resources, and starting/stopping the application. 
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import logging
from pathlib import Path

import dotenv

# Set up logging configuration
logging.basicConfig(level=logging.INFO)

# Load environment variables from the .env file next to this script
SCRIPT_DIR = Path(__file__).resolve().parent
dotenv.load_dotenv(SCRIPT_DIR / ".env")

# Steam app ID of the Valheim *game* (the server binary needs this to init Steam)
VALHEIM_STEAM_APP_ID = "892970"
SERVER_BINARY = "valheim_server.x86_64"
PID_FILENAME = "hermod.pid"
LOG_FILENAME = "hermod.log"


def load_config() -> dict:
    """
    Reads server settings from environment variables (.env).
    Raises ValueError if required values are missing or invalid.
    """
    required = ("SERVER_NAME", "WORLD_NAME", "SERVER_PASSWORD")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise ValueError(f"Missing required settings in .env: {', '.join(missing)}")

    config = {
        "name": os.environ["SERVER_NAME"],
        "world": os.environ["WORLD_NAME"],
        "password": os.environ["SERVER_PASSWORD"],
        "port": os.getenv("SERVER_PORT", "2456"),
        "public": os.getenv("SERVER_PUBLIC", "0"),
        "valheim_dir": Path(os.getenv("VALHEIM_DIR", Path.home() / "valheim")).expanduser(),
    }

    # Valheim refuses to start with these passwords, so catch it early
    if len(config["password"]) < 5:
        raise ValueError("SERVER_PASSWORD must be at least 5 characters.")
    if config["name"] in config["password"]:
        raise ValueError("SERVER_PASSWORD must not contain SERVER_NAME.")

    return config


def _read_pid(pid_file: Path) -> int | None:
    """Returns the PID stored in pid_file, or None if missing/corrupt."""
    try:
        return int(pid_file.read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def _is_server_process(pid: int) -> bool:
    """
    True if pid is alive AND is actually the Valheim server.
    The cmdline check guards against a stale PID file whose number
    has been reused by some unrelated process.
    """
    try:
        os.kill(pid, 0)  # signal 0 = existence check, sends nothing
    except ProcessLookupError:
        return False
    except PermissionError:
        pass  # exists, but owned by another user; cmdline check decides

    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
    except (FileNotFoundError, PermissionError):
        return False
    return SERVER_BINARY.encode() in cmdline


def start_application() -> dict:
    """
    Starts the Valheim dedicated server in the background.

    Mirrors start.sh: sets SteamAppId and LD_LIBRARY_PATH, runs the binary
    from the install dir. Output goes to a log file and the PID is saved so
    later commands (stop/status) can find the process.

    Returns a dict describing the result, e.g.
        {"started": True, "already_running": False, "pid": 1234, "log_file": "..."}
    """
    logging.info("Starting Valheim server...")

    try:
        config = load_config()
    except ValueError as e:
        logging.error(str(e))
        return {"started": False, "error": str(e)}

    valheim_dir: Path = config["valheim_dir"]
    binary = valheim_dir / SERVER_BINARY
    pid_file = valheim_dir / PID_FILENAME
    log_file = valheim_dir / LOG_FILENAME

    if not binary.is_file():
        msg = f"Server binary not found at {binary}. Run the SteamCMD install first."
        logging.error(msg)
        return {"started": False, "error": msg}

    # Don't launch a second copy if one is already up
    existing_pid = _read_pid(pid_file)
    if existing_pid is not None:
        if _is_server_process(existing_pid):
            logging.info("Server already running (PID %d).", existing_pid)
            return {
                "started": False,
                "already_running": True,
                "pid": existing_pid,
                "log_file": str(log_file),
            }
        logging.info("Removing stale PID file (PID %d is not running).", existing_pid)
        pid_file.unlink(missing_ok=True)

    # Same environment as start.sh
    env = os.environ.copy()
    env["SteamAppId"] = VALHEIM_STEAM_APP_ID
    env["LD_LIBRARY_PATH"] = f"./linux64:{env.get('LD_LIBRARY_PATH', '')}"

    cmd = [
        f"./{SERVER_BINARY}",
        "-name", config["name"],
        "-port", str(config["port"]),
        "-world", config["world"],
        "-password", config["password"],
        "-public", str(config["public"]),
    ]

    with open(log_file, "a") as log:
        log.write(f"\n===== Hermod start {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
        log.flush()
        process = subprocess.Popen(
            cmd,
            cwd=valheim_dir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,  # survive the terminal closing / Ctrl+C here
        )

    pid_file.write_text(str(process.pid))

    # Catch instant failures (bad args, missing libs) before reporting success
    time.sleep(3)
    exit_code = process.poll()
    if exit_code is not None:
        pid_file.unlink(missing_ok=True)
        msg = f"Server exited immediately with code {exit_code}. See {log_file}."
        logging.error(msg)
        return {"started": False, "error": msg, "log_file": str(log_file)}

    logging.info("Server process started (PID %d). Log: %s", process.pid, log_file)
    logging.info("Wait for 'Game server connected' in the log before joining.")
    return {
        "started": True,
        "already_running": False,
        "pid": process.pid,
        "log_file": str(log_file),
    }



def stop_application():
    """
    Stops the Hermond application.
    """
    logging.info("Stopping Hermond application...")
    # Add logic to gracefully stop the application
    # For example, you might want to release resources, save state, etc.
    logging.info("Hermond application stopped successfully.")


def main():
    """
    Main entry point for the Hermond application.
    """
    if len(sys.argv) < 2:
        logging.error("No command provided. Use 'start' or 'stop'.")
        sys.exit(1)

    command = sys.argv[1].lower()

    if command == "start":
        result = start_application()
        print(json.dumps(result, indent=2))
        if not (result.get("started") or result.get("already_running")):
            sys.exit(1)
    elif command == "stop":
        stop_application()
    else:
        logging.error(f"Unknown command: {command}. Use 'start' or 'stop'.")
        sys.exit(1)

if __name__ == "__main__":
    main()