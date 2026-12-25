# AI Investigation Desk

A local desktop assistant for cybercrime case records. An on-device model (Qwen3-8B via Ollama) searches evidence, analyses call records and drafts reports.

## Run
    bash setup.sh   # once, needs internet
    bash run.sh

Try it with the files in `samples/demo_case` (all fictional).

## Layout
    investigation_desk/core/  database and file reading
    investigation_desk/ai/    model and agent
    investigation_desk/ui/    window, dialogs, background worker
    scripts/                  helper scripts
    data/                     your case database (never commit this)

## Limits
Learning project, not validated for real investigations. No login yet. Check every AI answer against the cited source.
Internet lookups are off by default and need approval each time.
