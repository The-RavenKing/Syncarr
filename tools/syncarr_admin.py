#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from typing import Optional


BASE_DIR = Path(__file__).resolve().parent.parent
STATUS_FILE = BASE_DIR / "admin_action_status.json"
PID_FILE = BASE_DIR / "syncarr.pid"
LOGS_DIR = BASE_DIR / "logs"
STDOUT_LOG = LOGS_DIR / "service_stdout.log"
STDERR_LOG = LOGS_DIR / "service_stderr.log"
WINDOWS_SERVICE_NAME = "Syncarr"
SYNC_SOURCE_ITEMS = (
    "syncarr_source",
    "static",
    "routers",
    "tools",
    "scheduler.py",
    "web_app.py",
    "requirements_gui.txt",
    "requirements_dev.txt",
)


def utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def write_status(action: str, state: str, message: str, **extra) -> None:
    payload = {
        "action": action,
        "state": state,
        "message": message,
        "updated_at": utc_timestamp(),
    }
    payload.update(extra)
    temp_path = STATUS_FILE.with_suffix(".tmp")
    temp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(temp_path, STATUS_FILE)


def read_pid() -> Optional[int]:
    if not PID_FILE.exists():
        return None
    try:
        value = PID_FILE.read_text(encoding="utf-8").strip()
        return int(value) if value else None
    except (OSError, ValueError):
        return None


def kill_pid(pid: Optional[int]) -> None:
    if not pid or pid == os.getpid():
        return

    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                check=False,
                text=True,
            )
            return

        os.kill(pid, signal.SIGTERM)
        for _ in range(20):
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.25)
        os.kill(pid, signal.SIGKILL)
    except OSError:
        return


def python_executable() -> str:
    if os.name == "nt":
        candidate = BASE_DIR / "venv" / "Scripts" / "python.exe"
    else:
        candidate = BASE_DIR / "venv" / "bin" / "python3"

    return str(candidate if candidate.exists() else Path(sys.executable))


def run_command(command, *, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        cwd=cwd or BASE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )


def service_exists_windows(service_name: str) -> bool:
    result = run_command(
        ["powershell", "-NoProfile", "-Command", f"Get-Service -Name '{service_name}'"],
        cwd=BASE_DIR,
    )
    return result.returncode == 0


def systemd_service_exists(service_name: str) -> bool:
    result = run_command(["systemctl", "status", service_name], cwd=BASE_DIR)
    return result.returncode in {0, 3}


def restart_managed_service() -> bool:
    if os.name == "nt" and service_exists_windows(WINDOWS_SERVICE_NAME):
        result = run_command(
            ["powershell", "-NoProfile", "-Command", f"Restart-Service -Name '{WINDOWS_SERVICE_NAME}' -Force"],
            cwd=BASE_DIR,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr or result.stdout or "Windows service restart failed")
        return True

    if os.name != "nt" and systemd_service_exists("syncarr"):
        result = run_command(["systemctl", "restart", "syncarr"], cwd=BASE_DIR)
        if result.returncode != 0:
            raise RuntimeError(result.stderr or result.stdout or "systemd restart failed")
        return True

    return False


def stop_managed_service() -> bool:
    if os.name == "nt" and service_exists_windows(WINDOWS_SERVICE_NAME):
        result = run_command(
            ["powershell", "-NoProfile", "-Command", f"Stop-Service -Name '{WINDOWS_SERVICE_NAME}' -Force"],
            cwd=BASE_DIR,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr or result.stdout or "Windows service stop failed")
        return True

    if os.name != "nt" and systemd_service_exists("syncarr"):
        result = run_command(["systemctl", "stop", "syncarr"], cwd=BASE_DIR)
        if result.returncode != 0:
            raise RuntimeError(result.stderr or result.stdout or "systemd stop failed")
        return True

    return False


def start_detached_process() -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    stdout_handle = open(STDOUT_LOG, "ab")
    stderr_handle = open(STDERR_LOG, "ab")

    kwargs = {
        "cwd": str(BASE_DIR),
        "stdin": subprocess.DEVNULL,
        "stdout": stdout_handle,
        "stderr": stderr_handle,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True

    process = subprocess.Popen([python_executable(), "web_app.py"], **kwargs)
    PID_FILE.write_text(str(process.pid), encoding="utf-8")


def install_runtime_dependencies() -> None:
    command = [
        python_executable(),
        "-m",
        "pip",
        "install",
        "-r",
        str(BASE_DIR / "requirements_gui.txt"),
        "-r",
        str(BASE_DIR / "syncarr_source" / "requirements.txt"),
    ]
    result = run_command(command, cwd=BASE_DIR)
    if result.returncode != 0:
        raise RuntimeError(result.stderr or result.stdout or "Dependency installation failed")


def has_clean_git_worktree() -> bool:
    result = run_command(["git", "status", "--porcelain"], cwd=BASE_DIR)
    return result.returncode == 0 and not result.stdout.strip()


def update_from_git() -> str:
    if not has_clean_git_worktree():
        raise RuntimeError("Refusing to update: the working tree has local changes.")

    result = run_command(["git", "pull", "--ff-only"], cwd=BASE_DIR)
    if result.returncode != 0:
        raise RuntimeError(result.stderr or result.stdout or "Git update failed")
    return result.stdout.strip() or "Updated from git."


def get_source_path() -> Optional[Path]:
    possible_sources = [
        Path("//192.168.1.228/Video/Syncarr Front-end/Syncarr-GUI"),
        Path(r"\\192.168.1.228\Video\Syncarr Front-end\Syncarr-GUI"),
        BASE_DIR.parent,
    ]
    for source in possible_sources:
        if (source / "syncarr_source" / "index.py").exists() and source.resolve() != BASE_DIR.resolve():
            return source
    return None


def copy_update_items(source_path: Path) -> str:
    updated_items = []
    for item in SYNC_SOURCE_ITEMS:
        src = source_path / item
        dst = BASE_DIR / item
        if not src.exists():
            continue

        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
        updated_items.append(item)

    if not updated_items:
        raise RuntimeError("No updateable items were found at the source path.")
    return f"Updated {len(updated_items)} items from source."


def perform_update() -> str:
    if (BASE_DIR / ".git").exists():
        return update_from_git()

    source_path = get_source_path()
    if not source_path:
        raise RuntimeError("Could not find a valid update source.")
    return copy_update_items(source_path)


def restart_application(current_pid: Optional[int]) -> None:
    if restart_managed_service():
        return

    kill_pid(current_pid or read_pid())
    start_detached_process()


def shutdown_application(current_pid: Optional[int]) -> None:
    if stop_managed_service():
        return
    kill_pid(current_pid or read_pid())


def handle_restart(current_pid: Optional[int]) -> None:
    write_status("restart", "running", "Restarting Syncarr...")
    time.sleep(2)
    restart_application(current_pid)
    write_status("restart", "success", "Syncarr restarted successfully.")


def handle_shutdown(current_pid: Optional[int]) -> None:
    write_status("shutdown", "running", "Stopping Syncarr...")
    time.sleep(2)
    shutdown_application(current_pid)
    write_status("shutdown", "success", "Syncarr stopped successfully.")


def handle_update(current_pid: Optional[int]) -> None:
    write_status("update", "running", "Preparing update...")
    time.sleep(2)
    shutdown_application(current_pid)
    write_status("update", "running", "Applying update files...")
    details = perform_update()
    write_status("update", "running", "Installing dependencies...")
    install_runtime_dependencies()
    write_status("update", "running", "Starting updated Syncarr...")
    restart_application(None)
    write_status("update", "success", "Syncarr updated successfully.", details=details)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["update", "restart", "shutdown"])
    parser.add_argument("--current-pid", type=int, default=None)
    args = parser.parse_args()

    try:
        if args.action == "update":
            handle_update(args.current_pid)
        elif args.action == "restart":
            handle_restart(args.current_pid)
        else:
            handle_shutdown(args.current_pid)
    except Exception as exc:  # pragma: no cover - safety boundary for detached helper
        write_status(args.action, "error", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
