#!/usr/bin/env bash
# Everyday launcher: activates the virtual environment and starts the app.
# Run setup.sh first if you haven't already.

if [ ! -f "venv/bin/activate" ]; then
    echo "Virtual environment not found. Run ./setup.sh first."
    exit 1
fi

source venv/bin/activate
python app.py
