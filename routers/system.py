import os
import subprocess
import sys

from fastapi import APIRouter, Depends, WebSocket
from fastapi.websockets import WebSocketDisconnect
import jwt

from .auth import ALGORITHM, TokenData, get_current_user, get_secret_key, load_gui_config

router = APIRouter()


def is_websocket_authorized(websocket: WebSocket) -> bool:
    config = load_gui_config()
    if not config.get("auth_enabled", True):
        return True

    token = websocket.query_params.get("token")
    if not token:
        return False

    try:
        payload = jwt.decode(token, get_secret_key(), algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return False

    return bool(payload.get("sub"))


@router.websocket("/ws/logs")
async def websocket_endpoint(websocket: WebSocket):
    if not is_websocket_authorized(websocket):
        await websocket.close(code=1008)
        return

    await websocket.accept()
    process = None
    try:
        cwd = "syncarr_source"
        cmd = [sys.executable, "index.py"]
        
        if not os.path.exists(os.path.join(cwd, "index.py")):
             await websocket.send_text(f"Error: index.py not found in {cwd}")
             await websocket.close()
             return

        process = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1  # Line buffered
        )

        # Read output line by line and send to websocket
        for line in iter(process.stdout.readline, ''):
            if line:
                await websocket.send_text(line)
            else:
                break
                
        await websocket.send_text("Process finished.")
        process.wait()

    except WebSocketDisconnect:
        if process:
            process.terminate()
            print("Websocket disconnected, process terminated")
    except Exception as e:
         await websocket.send_text(f"Error: {str(e)}")
    finally:
        if process and process.poll() is None:
            process.terminate()

@router.post("/api/run")
async def run_sync_trigger(current_user: TokenData = Depends(get_current_user)):
    return {"message": "Use the WebSocket connection to run and view logs."}
