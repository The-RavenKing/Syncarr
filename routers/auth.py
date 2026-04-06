from base64 import urlsafe_b64encode, urlsafe_b64decode
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import json
import os
import secrets
import threading
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
import jwt
from pydantic import BaseModel, Field, field_validator

router = APIRouter()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUI_CONFIG_FILE = os.path.join(BASE_DIR, "gui_config.json")
INITIAL_ADMIN_FILE = os.path.join(BASE_DIR, "initial_admin_credentials.txt")
DEFAULT_PORT = 28245
DEFAULT_USERNAME = "admin"
DEFAULT_HASH_NAME = "sha256"
DEFAULT_HASH_ITERATIONS = 200_000
LEGACY_SECRET_KEYS = {
    "syncarr_secret_key_change_me",
    "generate_a_random_secret_key_here",
}
_config_lock = threading.Lock()


def _b64encode(value: bytes) -> str:
    return urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return urlsafe_b64decode(value + padding)


def hash_password(password: str, *, salt: Optional[bytes] = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        DEFAULT_HASH_NAME,
        password.encode("utf-8"),
        salt,
        DEFAULT_HASH_ITERATIONS,
    )
    return (
        f"pbkdf2_{DEFAULT_HASH_NAME}$"
        f"{DEFAULT_HASH_ITERATIONS}$"
        f"{_b64encode(salt)}$"
        f"{_b64encode(digest)}"
    )


def is_password_hash(value: str) -> bool:
    return isinstance(value, str) and value.startswith("pbkdf2_")


def verify_password(password: str, stored_value: str) -> bool:
    if not stored_value:
        return False
    if not is_password_hash(stored_value):
        return hmac.compare_digest(password, stored_value)

    try:
        algorithm, iterations, salt, expected_digest = stored_value.split("$", 3)
        hash_name = algorithm.replace("pbkdf2_", "", 1)
        digest = hashlib.pbkdf2_hmac(
            hash_name,
            password.encode("utf-8"),
            _b64decode(salt),
            int(iterations),
        )
        return hmac.compare_digest(_b64encode(digest), expected_digest)
    except (ValueError, TypeError):
        return False


def write_initial_admin_credentials(username: str, password: str) -> None:
    with open(INITIAL_ADMIN_FILE, "w", encoding="utf-8") as file_handle:
        file_handle.write("Syncarr initial credentials\n")
        file_handle.write(f"Username: {username}\n")
        file_handle.write(f"Password: {password}\n")
        file_handle.write("Change these credentials after the first login.\n")
    try:
        os.chmod(INITIAL_ADMIN_FILE, 0o600)
    except OSError:
        pass


def remove_initial_admin_credentials() -> None:
    if os.path.exists(INITIAL_ADMIN_FILE):
        try:
            os.remove(INITIAL_ADMIN_FILE)
        except OSError:
            pass


def save_gui_config(config):
    with open(GUI_CONFIG_FILE, "w", encoding="utf-8") as file_handle:
        json.dump(config, file_handle, indent=4)


def _normalize_gui_config(config: dict, *, persist: bool) -> dict:
    changed = False

    if not config.get("port"):
        config["port"] = DEFAULT_PORT
        changed = True

    secret_key = config.get("secret_key")
    if not secret_key or secret_key in LEGACY_SECRET_KEYS or len(secret_key) < 32:
        config["secret_key"] = secrets.token_urlsafe(48)
        changed = True

    auth_enabled = config.get("auth_enabled")
    if auth_enabled is None:
        config["auth_enabled"] = True
        changed = True

    users = config.get("auth_users") or {}
    normalized_users = {}
    for username, stored_value in users.items():
        if not stored_value:
            continue
        if is_password_hash(stored_value):
            normalized_users[username] = stored_value
            continue
        normalized_users[username] = hash_password(stored_value)
        changed = True

    if config.get("auth_enabled", True) and not normalized_users:
        initial_password = secrets.token_urlsafe(12)
        normalized_users[DEFAULT_USERNAME] = hash_password(initial_password)
        write_initial_admin_credentials(DEFAULT_USERNAME, initial_password)
        print(
            "Created initial Syncarr admin credentials. "
            f"Read {INITIAL_ADMIN_FILE} and rotate them after first login."
        )
        changed = True

    config["auth_users"] = normalized_users

    if persist and changed:
        save_gui_config(config)

    return config


def load_gui_config():
    with _config_lock:
        if os.path.exists(GUI_CONFIG_FILE):
            try:
                with open(GUI_CONFIG_FILE, "r", encoding="utf-8") as file_handle:
                    config = json.load(file_handle)
            except (OSError, json.JSONDecodeError):
                config = {}
        else:
            config = {}
        return _normalize_gui_config(config, persist=True)


def get_secret_key() -> str:
    return load_gui_config()["secret_key"]


ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 300

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token", auto_error=False)

class Token(BaseModel):
    access_token: str
    token_type: str

class TokenData(BaseModel):
    username: Optional[str] = None


class UserUpdate(BaseModel):
    username: str
    password: str = Field(min_length=12, max_length=256)
    auth_enabled: Optional[bool] = True

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Username is required")
        if len(value) > 64:
            raise ValueError("Username must be 64 characters or fewer")
        return value

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(UTC) + expires_delta
    else:
        expire = datetime.now(UTC) + timedelta(minutes=15)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, get_secret_key(), algorithm=ALGORITHM)
    return encoded_jwt

async def get_current_user(token: str = Depends(oauth2_scheme)):
    config = load_gui_config()
    if not config.get("auth_enabled", True):
        return TokenData(username="admin_bypass")

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise credentials_exception

    try:
        payload = jwt.decode(token, get_secret_key(), algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
        token_data = TokenData(username=username)
    except jwt.PyJWTError:
        raise credentials_exception
    return token_data

@router.post("/token", response_model=Token)
async def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    gui_config = load_gui_config() # Reload to get latest
    if not gui_config.get("auth_enabled", True):
        # Even if disabled, we can return a dummy token if the frontend asks for it, 
        # but the frontend should handle tokenless state.
        access_token = create_access_token(data={"sub": "admin_bypass"})
        return {"access_token": access_token, "token_type": "bearer"}

    users = gui_config.get("auth_users", {})
    
    user_password = users.get(form_data.username)
    if not verify_password(form_data.password, user_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": form_data.username}, expires_delta=access_token_expires
    )
    return {"access_token": access_token, "token_type": "bearer"}

@router.get("/users/me")
async def read_users_me(current_user: TokenData = Depends(get_current_user)):
    return current_user

@router.get("/api/auth/status")
async def get_auth_status():
    config = load_gui_config()
    return {"auth_enabled": config.get("auth_enabled", True)}


@router.get("/api/auth/settings")
async def get_auth_settings(current_user: TokenData = Depends(get_current_user)):
    config = load_gui_config()
    usernames = list((config.get("auth_users") or {}).keys())
    return {
        "auth_enabled": config.get("auth_enabled", True),
        "port": config.get("port", DEFAULT_PORT),
        "username": usernames[0] if usernames else DEFAULT_USERNAME,
    }


@router.post("/api/auth/update")
async def update_auth(user_data: UserUpdate, current_user: TokenData = Depends(get_current_user)):
    config = load_gui_config()
    
    if user_data.auth_enabled is not None:
        config["auth_enabled"] = user_data.auth_enabled

    users = config.get("auth_users", {})
    if current_user.username and current_user.username != "admin_bypass" and current_user.username in users:
        del users[current_user.username]
        
    users[user_data.username.strip()] = hash_password(user_data.password)
    config["auth_users"] = users
    
    save_gui_config(config)
    remove_initial_admin_credentials()
    return {"status": "success", "message": "Credentials and security settings updated"}


class PortUpdate(BaseModel):
    port: int = Field(ge=1024, le=65535)

@router.post("/api/auth/port")
async def update_port(port_data: PortUpdate, current_user: TokenData = Depends(get_current_user)):
    config = load_gui_config()
    config["port"] = port_data.port
    save_gui_config(config)
    return {"status": "success", "message": "Port updated. Restart required."}
