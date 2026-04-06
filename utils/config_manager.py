import json
import os
import shutil
import threading

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOBS_FILE = os.path.join(BASE_DIR, "jobs.json")
BACKUP_FILE = os.path.join(BASE_DIR, "jobs.json.bak")

_file_lock = threading.Lock()


def _atomic_write_json(path: str, payload) -> None:
    temp_file = f"{path}.tmp"
    with open(temp_file, "w", encoding="utf-8") as file_handle:
        json.dump(payload, file_handle, indent=4)
        file_handle.flush()
        os.fsync(file_handle.fileno())
    os.replace(temp_file, path)


def _write_jobs_unlocked(jobs) -> None:
    if os.path.exists(JOBS_FILE):
        try:
            shutil.copy2(JOBS_FILE, BACKUP_FILE)
        except OSError as exc:
            print(f"Warning: Failed to create backup: {exc}")
    _atomic_write_json(JOBS_FILE, jobs)


def _restore_backup():
    if not os.path.exists(BACKUP_FILE):
        return []

    try:
        shutil.copy2(BACKUP_FILE, JOBS_FILE)
        with open(JOBS_FILE, "r", encoding="utf-8") as file_handle:
            return json.load(file_handle)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error restoring backup: {exc}")
        return []


def load_jobs():
    with _file_lock:
        if not os.path.exists(JOBS_FILE):
            return []

        try:
            with open(JOBS_FILE, "r", encoding="utf-8") as file_handle:
                data = json.load(file_handle)
        except json.JSONDecodeError:
            print(f"Error decoding {JOBS_FILE}. Attempting to restore backup.")
            return _restore_backup()
        except OSError as exc:
            print(f"Error loading jobs: {exc}")
            return []

        return data if isinstance(data, list) else []


def save_jobs(jobs):
    with _file_lock:
        try:
            _write_jobs_unlocked(jobs)
            return True
        except OSError as exc:
            print(f"Error saving jobs: {exc}")
            temp_file = f"{JOBS_FILE}.tmp"
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except OSError:
                    pass
            return False


def update_job_status(job_id, status, last_run=None):
    with _file_lock:
        if not os.path.exists(JOBS_FILE):
            return False

        try:
            with open(JOBS_FILE, "r", encoding="utf-8") as file_handle:
                jobs = json.load(file_handle)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"Error loading jobs for status update: {exc}")
            return False

        if not isinstance(jobs, list):
            return False
        updated = False

        for job in jobs:
            if job.get("id") == job_id:
                job["status"] = status
                if last_run:
                    job["last_run"] = last_run
                updated = True
                break

        if not updated:
            return False

        try:
            _write_jobs_unlocked(jobs)
            return True
        except OSError as exc:
            print(f"Error updating job status: {exc}")
            return False
