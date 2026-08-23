# Agent Rules — local-copilot project

## Token efficiency
- Do not paste back full file contents in chat after an edit — summarize what changed in 1-3 lines instead.
- Do not re-explain code that already exists and hasn't changed.
- Prefer minimal diffs over rewriting whole files when only a few lines change.
- Keep responses short and technical. No filler, no restating the request back before answering.

## Testing
- Do NOT write, generate, or run tests automatically. Only add or run tests when explicitly asked.
- Do NOT invent test frameworks, mocks, or fixtures on your own initiative.
- When tests ARE requested, use the project's test MCP server tool (not ad hoc pytest/unittest scripts written inline). Call the MCP test-runner tool to execute tests and report results — do not manually shell out to run test files unless the MCP tool is unavailable.
- If no test MCP server is configured yet, say so explicitly and ask before creating any test files or installing test dependencies (pytest, etc.).

## Scope discipline
- Only touch the file(s) needed for the requested change. Do not refactor unrelated code "while you're in there."
- Do not add new files, folders, or dependencies unless the task requires them — ask first if unsure.
- Do not install packages without confirming the exact package and version first.

## Code style
- Match the existing style already used in collector.py / analyzer.py / personas.py / ollama_client.py / main.py / chat.py (docstring header per file, Romanian comments are fine, snake_case, no type-heavy over-engineering).
- Keep functions small and single-purpose, consistent with the current modules.
- No premature abstraction — don't build generic frameworks for a single use case.

## Before big changes
- Ask before any change that alters the project architecture (e.g. switching from Ollama's REST API to a different client, changing the CLI structure, adding a GUI framework).
- Ask before changing default model names, thresholds in analyzer.py, or persona prompts — these were tuned deliberately.
