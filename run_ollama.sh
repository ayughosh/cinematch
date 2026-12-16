#!/bin/bash
# Starts Ollama and pulls the model Melissa uses (needs tool-calling support).
MODEL="${OLLAMA_MODEL:-qwen3:1.7b}"

echo "Starting Ollama server..."
ollama serve &
sleep 5

echo "Pulling $MODEL"
ollama pull "$MODEL"

wait
