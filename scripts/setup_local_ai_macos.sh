#!/usr/bin/env bash
set -euo pipefail

MODEL="${OLLAMA_MODEL:-qwen2.5:3b}"
BASE_URL="${OLLAMA_BASE_URL:-http://127.0.0.1:11434}"
LOG_DIR="$HOME/Library/Logs"
LOG_FILE="$LOG_DIR/tradex-ollama.log"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "This helper is for macOS. Install Ollama from https://ollama.com/download for your operating system."
  exit 1
fi

if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew was not found."
  echo "Install Homebrew from https://brew.sh, then rerun this script."
  echo "Alternatively install Ollama from https://ollama.com/download/mac."
  exit 1
fi

if ! command -v ollama >/dev/null 2>&1; then
  echo "Installing Ollama with Homebrew..."
  brew install ollama
fi

if ! curl --silent --fail "$BASE_URL/api/tags" >/dev/null 2>&1; then
  echo "Starting the local Ollama service..."
  mkdir -p "$LOG_DIR"
  nohup ollama serve >"$LOG_FILE" 2>&1 </dev/null &
  ready=0
  for attempt in $(seq 1 30); do
    if curl --silent --fail "$BASE_URL/api/tags" >/dev/null 2>&1; then
      ready=1
      break
    fi
    sleep 2
  done
  if [[ "$ready" -ne 1 ]]; then
    echo "Ollama did not become ready. Check $LOG_FILE"
    exit 1
  fi
else
  echo "Ollama is already responding at $BASE_URL"
fi

echo "Pulling the recommended lightweight model: $MODEL"
ollama pull "$MODEL"

echo
echo "Ollama is ready. Add these values to your TradeX .env file (do not overwrite other settings):"
echo "OLLAMA_BASE_URL=$BASE_URL"
echo "OLLAMA_MODEL=$MODEL"
echo
echo "Verify installed models with: ollama list"
echo "Local service log: $LOG_FILE"
