# Sourced by setup.sh and run.sh: make sure the local Ollama server is answering.
if ! ollama list >/dev/null 2>&1; then
    echo "Starting Ollama..."
    nohup ollama serve >"${TMPDIR:-/tmp}/ollama-$USER.log" 2>&1 &
    for _ in $(seq 30); do
        ollama list >/dev/null 2>&1 && break
        sleep 1
    done
    ollama list >/dev/null 2>&1 || { echo "Ollama did not start. See ${TMPDIR:-/tmp}/ollama-$USER.log"; exit 1; }
fi
