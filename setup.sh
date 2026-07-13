#!/usr/bin/env bash
# One-time setup: creates the virtual environment and installs dependencies.
# Run this once. After that, use ./run.sh to start the app.

set -e

echo "Setting up PDF/Image to Excel Extractor..."
echo

python3 -m venv venv
source venv/bin/activate

echo
echo "Installing dependencies (this can take a few minutes)..."
pip install -r requirements.txt

echo
echo "Setup complete! Run ./run.sh any time to start the app."
