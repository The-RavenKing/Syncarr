import atexit
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
import uvicorn
import os

from routers import auth, jobs, system
import scheduler

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PID_FILE = os.path.join(BASE_DIR, "syncarr.pid")


def cleanup_pid_file():
    try:
        if os.path.exists(PID_FILE):
            with open(PID_FILE, "r", encoding="utf-8") as file_handle:
                if file_handle.read().strip() == str(os.getpid()):
                    os.remove(PID_FILE)
    except OSError:
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    with open(PID_FILE, "w", encoding="utf-8") as file_handle:
        file_handle.write(str(os.getpid()))
    try:
        yield
    finally:
        cleanup_pid_file()


app = FastAPI(title="Syncarr Web GUI", lifespan=lifespan)


atexit.register(cleanup_pid_file)

# Mount static files
if not os.path.exists("static"):
    os.makedirs("static")
app.mount("/static", StaticFiles(directory="static"), name="static")

# Include routers
app.include_router(auth.router)
app.include_router(jobs.router) # Jobs replace Config
app.include_router(system.router)

@app.get("/")
async def root():
    return RedirectResponse(url="/static/index.html")

def get_port():
    try:
        return auth.load_gui_config().get("port", 28245)
    except Exception:
        return 28245

if __name__ == "__main__":
    # Start Scheduler
    scheduler.start_scheduler()
    
    port = get_port()
    print(f"Starting server on port {port}...")
    uvicorn.run(app, host="0.0.0.0", port=port)
