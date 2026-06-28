from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


TURN_COMPLETE_TYPES = {"", "agent-turn-complete", "turn-complete"}
DEFAULT_TIMEOUT_MS = "9000"
MAX_PATH_LEN = 90


@dataclass(frozen=True)
class WorkspaceInfo:
    label: str
    source: str
    window: str = ""


def safe_text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def truncate_middle(text: str, max_len: int = MAX_PATH_LEN) -> str:
    if len(text) <= max_len:
        return text
    keep = max_len - 3
    left = keep // 2
    right = keep - left
    return f"{text[:left]}...{text[-right:]}"


def read_payload(argv: list[str]) -> dict[str, Any]:
    if not argv:
        return {}
    raw = argv[-1]
    if not raw or raw.startswith("-"):
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def synthetic_payload() -> dict[str, Any]:
    return {
        "type": "agent-turn-complete",
        "cwd": os.getcwd(),
    }


def is_turn_complete(payload: dict[str, Any]) -> bool:
    event_type = safe_text(payload.get("type") or "agent-turn-complete").strip().lower()
    return event_type in TURN_COMPLETE_TYPES


def notify_env() -> dict[str, str]:
    env = os.environ.copy()
    uid = os.getuid()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{uid}")
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path=/run/user/{uid}/bus")
    return env


def project_name(cwd: str) -> str:
    normalized = cwd.rstrip(os.sep)
    if not normalized:
        return cwd or "unknown project"
    return os.path.basename(normalized) or normalized


def run_json(command: list[str], timeout: float = 1.5) -> Any:
    try:
        result = subprocess.run(
            command,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=timeout,
            env=notify_env(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0 or not result.stdout.strip():
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def read_parent_pid(pid: int) -> int | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    command_end = stat.rfind(")")
    if command_end == -1:
        return None
    fields = stat[command_end + 1 :].strip().split()
    if len(fields) < 2:
        return None
    try:
        parent = int(fields[1])
    except ValueError:
        return None
    return parent if parent > 0 and parent != pid else None


def ancestor_pids(start_pid: int, limit: int = 32) -> list[int]:
    pids: list[int] = []
    seen: set[int] = set()
    current = start_pid
    for _ in range(limit):
        if current <= 1 or current in seen:
            break
        pids.append(current)
        seen.add(current)
        parent = read_parent_pid(current)
        if parent is None:
            break
        current = parent
    return pids


def read_process_cwd(pid: int) -> str:
    try:
        return os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return ""


def read_process_cmdline(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    return raw.replace(b"\0", b" ").decode("utf-8", "replace")


def normalize_path(path: str) -> str:
    if not path:
        return ""
    return os.path.realpath(os.path.expanduser(path)).rstrip(os.sep) or os.sep


def codex_processes_for_cwd(cwd: str) -> list[int]:
    target = normalize_path(cwd)
    if not target:
        return []

    matches: list[int] = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        pid = int(proc.name)
        if normalize_path(read_process_cwd(pid)) != target:
            continue
        cmdline = read_process_cmdline(pid).lower()
        if "codex" not in cmdline:
            continue
        matches.append(pid)
    return matches


def ancestor_chain_matches_cwd(pids: list[int], cwd: str) -> bool:
    target = normalize_path(cwd)
    if not target:
        return False
    for pid in pids:
        cmdline = read_process_cmdline(pid).lower()
        if "codex" not in cmdline:
            continue
        if normalize_path(read_process_cwd(pid)) == target:
            return True
    return False


def format_workspace(workspace: Any) -> str:
    if not isinstance(workspace, dict):
        return ""
    workspace_id = workspace.get("id")
    name = safe_text(workspace.get("name")).strip()
    if isinstance(workspace_id, int) and name:
        return f"{workspace_id} ({name})"
    if isinstance(workspace_id, int):
        return str(workspace_id)
    return name


def window_label(client: dict[str, Any]) -> str:
    class_name = safe_text(client.get("class")).strip()
    title = safe_text(client.get("title")).strip()
    if class_name and title:
        return truncate_middle(f"{class_name}: {title}", 80)
    return class_name or truncate_middle(title, 80)


def workspace_from_ancestor_pids(clients: list[Any], pids: set[int], source: str) -> WorkspaceInfo | None:
    if isinstance(clients, list):
        for client in clients:
            if not isinstance(client, dict):
                continue
            client_pid = client.get("pid")
            if not isinstance(client_pid, int) or client_pid not in pids:
                continue
            label = format_workspace(client.get("workspace"))
            if label:
                return WorkspaceInfo(
                    label=label,
                    source=source,
                    window=window_label(client),
                )
    return None


def detect_hyprland_workspace(cwd: str) -> WorkspaceInfo | None:
    clients = run_json(["hyprctl", "clients", "-j"])
    if not isinstance(clients, list):
        return None

    own_ancestors = ancestor_pids(os.getpid())
    if ancestor_chain_matches_cwd(own_ancestors, cwd):
        direct = workspace_from_ancestor_pids(clients, set(own_ancestors), "terminal")
        if direct:
            return direct

    for pid in codex_processes_for_cwd(cwd):
        inferred = workspace_from_ancestor_pids(clients, set(ancestor_pids(pid)), "cwd-process")
        if inferred:
            return inferred

    return None


def build_notification(payload: dict[str, Any]) -> tuple[str, str]:
    cwd = safe_text(payload.get("cwd")).strip() or os.getcwd()
    name = project_name(cwd)
    workspace = detect_hyprland_workspace(cwd)

    title = f"Codex 任务完成 - {name}"
    lines = [
        f"项目: {name}",
        f"路径: {truncate_middle(cwd)}",
    ]
    if workspace:
        if workspace.source in {"terminal", "cwd-process"}:
            lines.append(f"工作区: {workspace.label}")
            if workspace.window:
                lines.append(f"窗口: {workspace.window}")
        else:
            lines.append(f"当前工作区: {workspace.label}")
    else:
        lines.append("工作区: 未匹配到 Codex 终端")
    lines.append("回到终端查看结果。")
    return title, "\n".join(lines)


def send_notification(title: str, body: str) -> int:
    timeout = os.environ.get("CODEX_TASK_NOTIFY_TIMEOUT_MS", DEFAULT_TIMEOUT_MS)
    urgency = os.environ.get("CODEX_TASK_NOTIFY_URGENCY", "normal")
    try:
        subprocess.run(
            [
                "notify-send",
                "-a",
                "Codex",
                "-i",
                "utilities-terminal",
                "-u",
                urgency,
                "-t",
                timeout,
                title,
                body,
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=notify_env(),
        )
    except OSError:
        return 0
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="codex-task-notify",
        description="Send desktop notifications for Codex turn completion.",
    )
    parser.add_argument("payload", nargs="?", help="Codex notify JSON payload")
    parser.add_argument("--test", action="store_true", help="send a synthetic test notification")
    parser.add_argument("--print", dest="print_message", action="store_true", help="print title/body instead of notifying")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(raw_argv)
    payload = synthetic_payload() if args.test else read_payload(raw_argv)
    if not payload or not is_turn_complete(payload):
        return 0

    title, body = build_notification(payload)
    if args.print_message:
        print(title)
        print(body)
        return 0
    return send_notification(title, body)
