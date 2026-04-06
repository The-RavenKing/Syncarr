import uuid
from pathlib import Path
from typing import List, Literal, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
import requests
import json
import os
import subprocess
import sys

from .auth import TokenData, get_current_user
import scheduler
from utils.config_manager import load_jobs, save_jobs

router = APIRouter()

REQUEST_TIMEOUT_SECONDS = 30
BASE_DIR = Path(__file__).resolve().parent.parent
ADMIN_HELPER = BASE_DIR / "tools" / "syncarr_admin.py"
ADMIN_STATUS_FILE = BASE_DIR / "admin_action_status.json"


def normalize_service_url(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError("URL is required")
    if "://" not in normalized:
        normalized = f"http://{normalized}"
    parsed = urlparse(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Enter a valid HTTP or HTTPS URL")
    return normalized.rstrip("/")


def get_api_prefix(job_type: str) -> str:
    return "/api/v1" if job_type == "lidarr" else "/api/v3"


def build_service_request(url: str, job_type: str, resource: str) -> str:
    return f"{normalize_service_url(url)}{get_api_prefix(job_type)}/{resource.lstrip('/')}"


def request_service_json(url: str, key: str, job_type: str, resource: str, *, skip_ssl_verify: bool):
    try:
        response = requests.get(
            build_service_request(url, job_type, resource),
            params={"apikey": key},
            timeout=REQUEST_TIMEOUT_SECONDS,
            verify=not skip_ssl_verify,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Unable to reach upstream service: {exc}") from exc

    if response.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Upstream service returned HTTP {response.status_code}",
        )

    try:
        return response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Upstream service returned invalid JSON") from exc


class JobConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url_a: str
    key_a: str = Field(min_length=8, max_length=512)
    url_b: str
    key_b: str = Field(min_length=8, max_length=512)
    profile_a: str = ""
    path_a: str = ""
    profile_b: str = ""
    path_b: str = ""
    bidirectional: bool = False
    debug_logging: bool = False
    skip_ssl_verify: bool = False
    sync_missing: bool = False
    unmonitor_if_downloaded: bool = False

    @field_validator("url_a", "url_b")
    @classmethod
    def validate_urls(cls, value: str) -> str:
        return normalize_service_url(value)

    @field_validator("key_a", "key_b", "profile_a", "path_a", "profile_b", "path_b")
    @classmethod
    def strip_string_values(cls, value: str) -> str:
        return value.strip()


class Job(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Optional[str] = None
    name: str = Field(min_length=1, max_length=120)
    type: Literal["radarr", "sonarr", "lidarr"]
    interval_minutes: int = Field(ge=5, le=1440)
    config: JobConfig
    last_run: Optional[str] = "Never"
    status: Optional[Literal["Idle", "Running", "Error"]] = "Idle"

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Job name is required")
        return value


class FetchProfilesRequest(BaseModel):
    url: str
    key: str = Field(min_length=8, max_length=512)
    type: Literal["radarr", "sonarr", "lidarr"]
    skip_ssl_verify: bool = False

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return normalize_service_url(value)

    @field_validator("key")
    @classmethod
    def strip_key(cls, value: str) -> str:
        return value.strip()


def serialize_job(job: Job) -> dict:
    return job.model_dump()


def read_job_or_404(job_id: str) -> dict:
    job = next((entry for entry in load_jobs() if entry["id"] == job_id), None)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


def save_jobs_or_500(jobs: List[dict]) -> None:
    if not save_jobs(jobs):
        raise HTTPException(status_code=500, detail="Unable to persist job configuration")


@router.get("/api/jobs", response_model=List[Job])
async def get_jobs(current_user: TokenData = Depends(get_current_user)):
    return [Job.model_validate(job) for job in load_jobs()]

@router.post("/api/jobs")
async def create_job(job: Job, current_user: TokenData = Depends(get_current_user)):
    jobs = load_jobs()
    if not job.id:
        job.id = str(uuid.uuid4())

    jobs.append(serialize_job(job))
    save_jobs_or_500(jobs)
    return job

@router.put("/api/jobs/{job_id}")
async def update_job(job_id: str, job: Job, current_user: TokenData = Depends(get_current_user)):
    jobs = load_jobs()
    for i, j in enumerate(jobs):
        if j['id'] == job_id:
            job.id = job_id
            jobs[i] = serialize_job(job)
            save_jobs_or_500(jobs)
            return job
    raise HTTPException(status_code=404, detail="Job not found")

@router.delete("/api/jobs/{job_id}")
async def delete_job(job_id: str, current_user: TokenData = Depends(get_current_user)):
    jobs = load_jobs()
    if not any(j["id"] == job_id for j in jobs):
        raise HTTPException(status_code=404, detail="Job not found")
    jobs = [j for j in jobs if j['id'] != job_id]
    save_jobs_or_500(jobs)
    return {"status": "success"}

@router.post("/api/jobs/{job_id}/test")
async def test_connection(job_id: str, current_user: TokenData = Depends(get_current_user)):
    job = Job.model_validate(read_job_or_404(job_id))
    request_service_json(
        job.config.url_a,
        job.config.key_a,
        job.type,
        "system/status",
        skip_ssl_verify=job.config.skip_ssl_verify,
    )
    return {"status": "success", "message": "Connection to Instance A successful"}

@router.post("/api/jobs/{job_id}/test-b")
async def test_connection_b(job_id: str, current_user: TokenData = Depends(get_current_user)):
    job = Job.model_validate(read_job_or_404(job_id))
    request_service_json(
        job.config.url_b,
        job.config.key_b,
        job.type,
        "system/status",
        skip_ssl_verify=job.config.skip_ssl_verify,
    )
    return {"status": "success", "message": "Connection to Instance B successful"}

@router.post("/api/fetch-profiles")
async def fetch_profiles(req: FetchProfilesRequest, current_user: TokenData = Depends(get_current_user)):
    profiles = request_service_json(
        req.url,
        req.key,
        req.type,
        "qualityprofile",
        skip_ssl_verify=req.skip_ssl_verify,
    )
    return {"status": "success", "profiles": [profile.get("name") for profile in profiles if profile.get("name")]}

@router.post("/api/fetch-rootfolders")
async def fetch_rootfolders(req: FetchProfilesRequest, current_user: TokenData = Depends(get_current_user)):
    folders = request_service_json(
        req.url,
        req.key,
        req.type,
        "rootfolder",
        skip_ssl_verify=req.skip_ssl_verify,
    )
    return {"status": "success", "folders": [folder.get("path") for folder in folders if folder.get("path")]}

@router.get("/api/jobs/{job_id}/logs")
async def get_job_logs(job_id: str, current_user: TokenData = Depends(get_current_user)):
    read_job_or_404(job_id)
    logs = scheduler.get_job_logs(job_id)
    return {"logs": logs}

@router.get("/api/jobs/{job_id}/progress")
async def get_job_progress(job_id: str, current_user: TokenData = Depends(get_current_user)):
    read_job_or_404(job_id)
    progress = scheduler.get_job_progress(job_id)
    if progress:
        return {"has_progress": True, **progress}
    return {"has_progress": False}

@router.post("/api/jobs/{job_id}/run")
async def run_job_endpoint(job_id: str, current_user: TokenData = Depends(get_current_user)):
    job = read_job_or_404(job_id)

    if not scheduler.start_job(job):
        raise HTTPException(status_code=409, detail="Job is already running")

    return {"status": "success", "message": "Job started"}


def read_admin_status() -> dict:
    if not ADMIN_STATUS_FILE.exists():
        return {"action": None, "state": "idle", "message": "No admin action has been scheduled yet."}

    try:
        with open(ADMIN_STATUS_FILE, "r", encoding="utf-8") as file_handle:
            return json.load(file_handle)
    except (OSError, json.JSONDecodeError):
        return {"action": None, "state": "error", "message": "Admin status file is unreadable."}


def launch_admin_action(action: str) -> None:
    if not ADMIN_HELPER.exists():
        raise HTTPException(status_code=500, detail="Admin helper script is missing")

    command = [sys.executable, str(ADMIN_HELPER), action, "--current-pid", str(os.getpid())]
    kwargs = {
        "cwd": str(BASE_DIR),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True

    try:
        subprocess.Popen(command, **kwargs)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Failed to launch admin action: {exc}") from exc


@router.get("/api/admin/status")
async def get_admin_status(current_user: TokenData = Depends(get_current_user)):
    return read_admin_status()

@router.post("/api/update")
async def update_syncarr(current_user: TokenData = Depends(get_current_user)):
    launch_admin_action("update")
    return {
        "status": "scheduled",
        "message": "Update scheduled. Syncarr will stop, apply the update, and restart.",
    }


@router.post("/api/restart")
async def restart_service(current_user: TokenData = Depends(get_current_user)):
    launch_admin_action("restart")
    return {"status": "scheduled", "message": "Restart scheduled. Syncarr will restart in a few seconds."}

@router.post("/api/shutdown")
async def shutdown_service(current_user: TokenData = Depends(get_current_user)):
    launch_admin_action("shutdown")
    return {"status": "scheduled", "message": "Shutdown scheduled. Syncarr will stop in a few seconds."}
