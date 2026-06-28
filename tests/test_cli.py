from __future__ import annotations

import unittest
from unittest.mock import patch

from codex_task_notify import cli


CLIENTS = [
    {
        "pid": 10,
        "class": "foot",
        "title": "Real Codex",
        "workspace": {"id": 2, "name": "2"},
    },
    {
        "pid": 99,
        "class": "chromium",
        "title": "Active Browser",
        "workspace": {"id": 4, "name": "4"},
    },
]


class WorkspaceDetectionTests(unittest.TestCase):
    def test_no_active_workspace_fallback_when_terminal_is_not_matched(self) -> None:
        with (
            patch.object(cli, "run_json", return_value=CLIENTS),
            patch.object(cli, "ancestor_pids", return_value=[123, 456]),
            patch.object(cli, "ancestor_chain_matches_cwd", return_value=False),
            patch.object(cli, "codex_processes_for_cwd", return_value=[]),
        ):
            self.assertIsNone(cli.detect_hyprland_workspace("/home/vimalinx/Projects/VibeLifes/VibeLife"))

    def test_maps_running_codex_process_with_same_cwd_to_terminal(self) -> None:
        def ancestors(pid: int) -> list[int]:
            return [20, 10] if pid == 20 else [123, 456]

        with (
            patch.object(cli, "run_json", return_value=CLIENTS),
            patch.object(cli, "ancestor_pids", side_effect=ancestors),
            patch.object(cli, "ancestor_chain_matches_cwd", return_value=False),
            patch.object(cli, "codex_processes_for_cwd", return_value=[20]),
        ):
            info = cli.detect_hyprland_workspace("/home/vimalinx/Projects/VibeLifes/VibePartner")

        self.assertIsNotNone(info)
        assert info is not None
        self.assertEqual(info.label, "2 (2)")
        self.assertEqual(info.window, "foot: Real Codex")

    def test_build_notification_marks_unmatched_terminal(self) -> None:
        with patch.object(cli, "detect_hyprland_workspace", return_value=None):
            title, body = cli.build_notification(
                {"type": "agent-turn-complete", "cwd": "/home/vimalinx/Projects/VibeLifes/VibeLife"}
            )

        self.assertEqual(title, "Codex 任务完成 - VibeLife")
        self.assertIn("工作区: 未匹配到 Codex 终端", body)


if __name__ == "__main__":
    unittest.main()
