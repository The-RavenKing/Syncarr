#!/bin/bash
# Syncarr Linux Silent Runner

cd "$(dirname "$0")"

# Create venv if not exists
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
    ./venv/bin/pip install -r requirements_gui.txt -r syncarr_source/requirements.txt
fi

# Initialize config if not exists
if [ ! -f "gui_config.json" ]; then
    cp gui_config.json.example gui_config.json
fi

# Run silently
mkdir -p logs
nohup ./venv/bin/python3 web_app.py >> logs/service_stdout.log 2>> logs/service_stderr.log &
echo $! > syncarr.pid
echo "Syncarr is starting in the background..."
echo "Check logs/ folder for application details."
