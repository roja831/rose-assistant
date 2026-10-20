#!/usr/bin/env bash
# ─── ROSE Backend Startup Script ──────────────────────────────────────────────
# Run this from the rose_backend directory
# Prerequisites:
#   1. Python 3.11+
#   2. pip install -r requirements.txt
#   3. ollama pull qwen2.5:7b
#   4. (Optional) pip install kokoro-onnx soundfile  # for natural voice TTS
#   5. (Optional) ollama pull llava                   # for image understanding

set -e

echo "🌹 Starting ROSE Backend..."
echo ""

# Load environment variables from .env file
if [ -f .env ]; then
    echo "📋 Loading environment from .env file..."
    set -a
    source .env
    set +a
    echo "✅ Environment loaded"
fi

# Check if ROSE_SECRET_KEY is set, use default for dev if not
if [ -z "$ROSE_SECRET_KEY" ]; then
    echo "⚠️  ROSE_SECRET_KEY not set! Using default for development only."
    export ROSE_SECRET_KEY="rose-dev-secret-key-change-in-production"
fi

# Check Ollama is running
if ! curl -s http://localhost:11434/api/tags > /dev/null 2>&1; then
    echo "⚠️  Ollama not running. Start it with: ollama serve"
    echo "   Then pull the model: ollama pull qwen2.5:7b"
    exit 1
fi
echo "✅ Ollama is running"

# STT speed tip: on slower machines the default Whisper "base" model adds
# seconds of latency per voice turn. Set ROSE_WHISPER_MODEL=tiny.en (or tiny)
# for near-instant local transcription at slightly lower accuracy.
if [ -n "$ROSE_WHISPER_MODEL" ]; then
    echo "✅ Using Whisper model: $ROSE_WHISPER_MODEL"
fi

# Start FastAPI
echo "🚀 Starting FastAPI server on port 8000..."
uvicorn main:app --host 0.0.0.0 --port 8000 --reload --reload-exclude='scratch/*' --log-level info
