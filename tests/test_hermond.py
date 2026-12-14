"""
Tests for hermond.py.

The real Valheim server is never launched. Instead, each test that needs a
server gets a fake `valheim_server.x86_64` shell script in a temp directory.
Because the script runs as `/bin/sh ./valheim_server.x86_64 ...`, its
/proc/<pid>/cmdline contains the binary name, so the PID checks in
hermond.py behave exactly as they would against the real server.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import hermond

CONFIG_KEYS = (
    "SERVER_NAME",
    "WORLD_NAME",
    "SERVER_PASSWORD",
    "SERVER_PORT",
    "SERVER_PUBLIC",
    "VALHEIM_DIR",
)

# Fake server: prints what it received, then stays alive like a real server.
# No `exec` before sleep, so the process cmdline keeps the binary name.
RUNNING_SERVER = """#!/bin/sh
echo "SteamAppId=$SteamAppId"
echo "LD_LIBRARY_PATH=$LD_LIBRARY_PATH"
echo "ARGS=$*"
sleep 60
"""

# Fake server that crashes on startup.
CRASHING_SERVER = """#!/bin/sh
echo "boom"
exit 3
"""


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """
    hermond loads the real .env on import. Wipe those values so every test
    starts from a known, empty config and never touches the real server.
    """
    for key in CONFIG_KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def fast_sleep(monkeypatch):
    """start_application() waits 3s to catch crashes; shorten it for tests."""
    real_sleep = time.sleep
    monkeypatch.setattr(hermond.time, "sleep", lambda _secs: real_sleep(0.3))


@pytest.fixture
def valheim_dir(tmp_path, monkeypatch):
    """A temp install dir with a valid config pointing at it."""
    monkeypatch.setenv("SERVER_NAME", "Hermod")
    monkeypatch.setenv("WORLD_NAME", "Midgard")
    monkeypatch.setenv("SERVER_PASSWORD", "secret123")
    monkeypatch.setenv("VALHEIM_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def spawned():
    """Collects PIDs started during a test and kills them afterwards."""
    pids: list[int] = []
    yield pids
    for pid in pids:
        try:
            # Server runs in its own session, so kill the whole group
            # (the fake script plus its `sleep` child).
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass


def write_fake_server(directory: Path, script: str) -> Path:
    binary = directory / hermond.SERVER_BINARY
    binary.write_text(script)
    binary.chmod(0o755)
    return binary


def dead_pid() -> int:
    """A PID that is guaranteed not to be running (process already reaped)."""
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


def wait_for_text(path: Path, text: str, timeout: float = 5.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        content = path.read_text() if path.exists() else ""
        if text in content:
            return content
        time.sleep(0.05)
    raise AssertionError(f"{text!r} never appeared in {path}:\n{content}")


# --------------------------------------------------------------------------
# load_config
# --------------------------------------------------------------------------

class TestLoadConfig:
    def test_valid_config_with_defaults(self, monkeypatch):
        monkeypatch.setenv("SERVER_NAME", "Hermod")
        monkeypatch.setenv("WORLD_NAME", "Midgard")
        monkeypatch.setenv("SERVER_PASSWORD", "secret123")

        config = hermond.load_config()

        assert config["name"] == "Hermod"
        assert config["world"] == "Midgard"
        assert config["password"] == "secret123"
        assert config["port"] == "2456"
        assert config["public"] == "0"
        assert config["valheim_dir"] == Path.home() / "valheim"

    def test_optional_values_override_defaults(self, valheim_dir, monkeypatch):
        monkeypatch.setenv("SERVER_PORT", "2500")
        monkeypatch.setenv("SERVER_PUBLIC", "1")

        config = hermond.load_config()

        assert config["port"] == "2500"
        assert config["public"] == "1"
        assert config["valheim_dir"] == valheim_dir

    def test_valheim_dir_expands_tilde(self, valheim_dir, monkeypatch):
        monkeypatch.setenv("VALHEIM_DIR", "~/somewhere")
        assert hermond.load_config()["valheim_dir"] == Path.home() / "somewhere"

    def test_all_required_missing(self):
        with pytest.raises(ValueError) as exc:
            hermond.load_config()
        for key in ("SERVER_NAME", "WORLD_NAME", "SERVER_PASSWORD"):
            assert key in str(exc.value)

    @pytest.mark.parametrize("key", ["SERVER_NAME", "WORLD_NAME", "SERVER_PASSWORD"])
    def test_each_required_key(self, valheim_dir, monkeypatch, key):
        monkeypatch.delenv(key)
        with pytest.raises(ValueError, match=key):
            hermond.load_config()

    def test_empty_value_counts_as_missing(self, valheim_dir, monkeypatch):
        monkeypatch.setenv("WORLD_NAME", "")
        with pytest.raises(ValueError, match="WORLD_NAME"):
            hermond.load_config()

    def test_password_too_short(self, valheim_dir, monkeypatch):
        monkeypatch.setenv("SERVER_PASSWORD", "abcd")
        with pytest.raises(ValueError, match="at least 5"):
            hermond.load_config()

    def test_password_exactly_five_chars_ok(self, valheim_dir, monkeypatch):
        monkeypatch.setenv("SERVER_PASSWORD", "abcde")
        assert hermond.load_config()["password"] == "abcde"

    def test_password_containing_name_rejected(self, valheim_dir, monkeypatch):
        monkeypatch.setenv("SERVER_PASSWORD", "Hermod2024")
        with pytest.raises(ValueError, match="must not contain SERVER_NAME"):
            hermond.load_config()


# --------------------------------------------------------------------------
# _read_pid
# --------------------------------------------------------------------------

class TestReadPid:
    def test_missing_file(self, tmp_path):
        assert hermond._read_pid(tmp_path / "nope.pid") is None

    def test_valid_pid(self, tmp_path):
        pid_file = tmp_path / "x.pid"
        pid_file.write_text("1234")
        assert hermond._read_pid(pid_file) == 1234

    def test_pid_with_whitespace(self, tmp_path):
        pid_file = tmp_path / "x.pid"
        pid_file.write_text("  1234\n")
        assert hermond._read_pid(pid_file) == 1234

    @pytest.mark.parametrize("content", ["", "abc", "12.5", "12 34"])
    def test_corrupt_pid(self, tmp_path, content):
        pid_file = tmp_path / "x.pid"
        pid_file.write_text(content)
        assert hermond._read_pid(pid_file) is None


# --------------------------------------------------------------------------
# _is_server_process
# --------------------------------------------------------------------------

class TestIsServerProcess:
    def test_dead_pid(self):
        assert hermond._is_server_process(dead_pid()) is False

    def test_alive_but_not_valheim(self):
        # The test runner itself is alive but isn't the Valheim server,
        # which simulates a PID that has been reused by another program.
        assert hermond._is_server_process(os.getpid()) is False

    def test_running_fake_server(self, tmp_path, spawned):
        write_fake_server(tmp_path, RUNNING_SERVER)
        proc = subprocess.Popen(
            [f"./{hermond.SERVER_BINARY}"],
            cwd=tmp_path,
            stdout=subprocess.DEVNULL,
            start_new_session=True,
        )
        spawned.append(proc.pid)
        time.sleep(0.2)

        assert hermond._is_server_process(proc.pid) is True


# --------------------------------------------------------------------------
# start_application
# --------------------------------------------------------------------------

class TestStartApplication:
    def test_config_error_is_returned(self):
        result = hermond.start_application()
        assert result["started"] is False
        assert "Missing required settings" in result["error"]

    def test_missing_binary(self, valheim_dir):
        result = hermond.start_application()
        assert result["started"] is False
        assert "Server binary not found" in result["error"]
        assert not (valheim_dir / hermond.PID_FILENAME).exists()

    def test_starts_server(self, valheim_dir, spawned):
        write_fake_server(valheim_dir, RUNNING_SERVER)

        result = hermond.start_application()
        spawned.append(result["pid"])

        assert result["started"] is True
        assert result["already_running"] is False
        assert result["log_file"] == str(valheim_dir / hermond.LOG_FILENAME)

        pid_file = valheim_dir / hermond.PID_FILENAME
        assert pid_file.read_text() == str(result["pid"])
        assert hermond._is_server_process(result["pid"])

    def test_passes_env_and_args_like_start_sh(self, valheim_dir, spawned, monkeypatch):
        monkeypatch.setenv("SERVER_PORT", "2500")
        monkeypatch.setenv("SERVER_PUBLIC", "1")
        monkeypatch.setenv("LD_LIBRARY_PATH", "/existing/lib")
        write_fake_server(valheim_dir, RUNNING_SERVER)

        result = hermond.start_application()
        spawned.append(result["pid"])

        log = wait_for_text(Path(result["log_file"]), "ARGS=")
        assert "===== Hermod start" in log
        assert "SteamAppId=892970" in log
        assert "LD_LIBRARY_PATH=./linux64:/existing/lib" in log
        assert (
            "ARGS=-name Hermod -port 2500 -world Midgard "
            "-password secret123 -public 1"
        ) in log

    def test_runs_in_its_own_session(self, valheim_dir, spawned):
        """Server must not die when the launching terminal closes."""
        write_fake_server(valheim_dir, RUNNING_SERVER)

        result = hermond.start_application()
        spawned.append(result["pid"])

        assert os.getsid(result["pid"]) == result["pid"]
        assert os.getsid(result["pid"]) != os.getsid(0)

    def test_second_start_does_not_launch_another(self, valheim_dir, spawned):
        write_fake_server(valheim_dir, RUNNING_SERVER)

        first = hermond.start_application()
        spawned.append(first["pid"])
        second = hermond.start_application()

        assert second["started"] is False
        assert second["already_running"] is True
        assert second["pid"] == first["pid"]
        assert (valheim_dir / hermond.PID_FILENAME).read_text() == str(first["pid"])

    def test_stale_pid_file_is_replaced(self, valheim_dir, spawned):
        write_fake_server(valheim_dir, RUNNING_SERVER)
        stale = dead_pid()
        (valheim_dir / hermond.PID_FILENAME).write_text(str(stale))

        result = hermond.start_application()
        spawned.append(result["pid"])

        assert result["started"] is True
        assert result["pid"] != stale
        assert (valheim_dir / hermond.PID_FILENAME).read_text() == str(result["pid"])

    def test_reused_pid_is_not_mistaken_for_server(self, valheim_dir, spawned):
        """PID file points at a live process that isn't Valheim."""
        write_fake_server(valheim_dir, RUNNING_SERVER)
        (valheim_dir / hermond.PID_FILENAME).write_text(str(os.getpid()))

        result = hermond.start_application()
        spawned.append(result["pid"])

        assert result["started"] is True
        assert result["pid"] != os.getpid()

    def test_corrupt_pid_file_is_ignored(self, valheim_dir, spawned):
        write_fake_server(valheim_dir, RUNNING_SERVER)
        (valheim_dir / hermond.PID_FILENAME).write_text("garbage")

        result = hermond.start_application()
        spawned.append(result["pid"])

        assert result["started"] is True

    def test_immediate_crash_is_reported(self, valheim_dir):
        write_fake_server(valheim_dir, CRASHING_SERVER)

        result = hermond.start_application()

        assert result["started"] is False
        assert "exited immediately with code 3" in result["error"]
        assert not (valheim_dir / hermond.PID_FILENAME).exists()
        assert "boom" in Path(result["log_file"]).read_text()

    def test_log_is_appended_not_overwritten(self, valheim_dir):
        write_fake_server(valheim_dir, CRASHING_SERVER)
        log_file = valheim_dir / hermond.LOG_FILENAME
        log_file.write_text("previous run\n")

        hermond.start_application()

        content = log_file.read_text()
        assert content.startswith("previous run\n")
        assert "boom" in content


# --------------------------------------------------------------------------
# main (CLI)
# --------------------------------------------------------------------------

class TestMain:
    def test_no_command(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["hermond.py"])
        with pytest.raises(SystemExit) as exc:
            hermond.main()
        assert exc.value.code == 1

    def test_unknown_command(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["hermond.py", "explode"])
        with pytest.raises(SystemExit) as exc:
            hermond.main()
        assert exc.value.code == 1

    def test_start_failure_prints_json_and_exits_1(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["hermond.py", "start"])
        with pytest.raises(SystemExit) as exc:
            hermond.main()
        assert exc.value.code == 1
        output = json.loads(capsys.readouterr().out)
        assert output["started"] is False

    @pytest.mark.parametrize("result", [
        {"started": True, "already_running": False, "pid": 1},
        {"started": False, "already_running": True, "pid": 1},
    ])
    def test_start_success_exits_cleanly(self, monkeypatch, capsys, result):
        monkeypatch.setattr(sys, "argv", ["hermond.py", "START"])  # case-insensitive
        monkeypatch.setattr(hermond, "start_application", lambda: result)

        hermond.main()  # must not raise SystemExit

        assert json.loads(capsys.readouterr().out) == result
