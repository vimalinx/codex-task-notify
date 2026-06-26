# codex-task-notify

Desktop completion notifications for Codex CLI on Linux/Hyprland.

The program is meant to be used from Codex's top-level `notify` config:

```toml
notify = ["/home/vimalinx/Projects/codex-task-notify/codex-task-notify"]
```

It receives the Codex notification JSON payload as the final argument, filters to turn-completion events, and sends a minimal `notify-send` desktop notification.

## Features

- Shows the Codex project name and working directory.
- Shows the Hyprland workspace when available.
- Attempts to match the Codex terminal window by walking the notify process ancestry and comparing it to `hyprctl clients -j`.
- Falls back to `hyprctl activeworkspace -j` when no terminal window can be matched.
- Does not include assistant output in the desktop notification.
- Exits with code `0` on notification failures so the hook never blocks Codex.

## Usage

Run a synthetic notification:

```bash
/home/vimalinx/Projects/codex-task-notify/codex-task-notify --test
```

Run against a synthetic Codex payload:

```bash
/home/vimalinx/Projects/codex-task-notify/codex-task-notify '{"type":"agent-turn-complete","cwd":"/home/vimalinx"}'
```

## Development

No third-party Python dependencies are required.

```bash
python3 -m py_compile src/codex_task_notify/*.py
python3 -m codex_task_notify --test
```

When running with `python3 -m codex_task_notify` from the source tree, set:

```bash
PYTHONPATH=/home/vimalinx/Projects/codex-task-notify/src
```
