import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest


SCRIPT = Path(__file__).with_name("statusline.py")
spec = importlib.util.spec_from_file_location("agy_statusline", SCRIPT)
statusline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(statusline)


class StatuslineTests(unittest.TestCase):
    def test_renders_full_gemini_payload(self):
        payload = {
            "cwd": "/home/sjkwon/other",
            "model": {
                "id": "Gemini 4 Neon (High)",
                "display_name": "Gemini 4 Neon (High)",
                "effort": "high",
            },
            "workspace": {
                "current_dir": "/home/sjkwon/code/personal",
                "project_dir": "/home/sjkwon/code/personal",
            },
            "cycle_mode": "auto",
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.9784},
                "gemini-weekly": {"remaining_fraction": 0.8149},
                "3p-5h": {"remaining_fraction": 1.0},
                "3p-weekly": {"remaining_fraction": 1.0},
            },
        }
        self.assertEqual(
            statusline.render(payload, home="/home/sjkwon"),
            "Gemini 4 Neon high · ~/code/personal · Auto · 5h 98% left · weekly 81% left",
        )

    def test_selects_3p_quota_for_claude_and_gpt_models(self):
        payload = {
            "cwd": "/home/sjkwon/code/personal",
            "model": {
                "id": "claude-opus-5.5",
                "display_name": "Claude Opus 5.5",
                "effort": "medium",
            },
            "cycle_mode": "accept-edits",
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.2},
                "gemini-weekly": {"remaining_fraction": 0.3},
                "3p-5h": {"remaining_fraction": 1.0},
                "3p-weekly": {"remaining_fraction": 0.67},
            },
        }
        self.assertEqual(
            statusline.render(payload, home="/home/sjkwon"),
            "Claude Opus 5.5 medium · ~/code/personal · Accept edits · 5h 100% left · weekly 67% left",
        )

    def test_keeps_non_effort_parentheses_in_model_name(self):
        payload = {
            "cwd": "/home/sjkwon",
            "model": {
                "id": "orchestrator-neon",
                "display_name": "Orchestrator (Neon)",
                "effort": "high",
            },
            "cycle_mode": "plan",
        }
        self.assertEqual(
            statusline.render(payload, home="/home/sjkwon"),
            "Orchestrator (Neon) high · ~ · Plan",
        )

    def test_defaults_mode_to_ask_and_skips_disabled_or_missing_quota(self):
        payload = {
            "cwd": "/tmp/work",
            "model": None,
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.5, "disabled": True},
                "gemini-weekly": {"remaining_fraction": 0.9378},
            },
        }
        self.assertEqual(
            statusline.render(payload, home="/home/sjkwon"),
            "/tmp/work · Ask · weekly 94% left",
        )

    def test_cli_handles_stdin_and_empty_or_invalid_input(self):
        valid = subprocess.run(
            [sys.executable, str(SCRIPT)],
            input=json.dumps({"cwd": "/tmp/demo", "cycle_mode": "auto"}),
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(valid.stdout.strip(), "/tmp/demo · Auto")

        for bad in ("", "not-json"):
            res = subprocess.run(
                [sys.executable, str(SCRIPT)],
                input=bad,
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertEqual(res.stdout, "")


if __name__ == "__main__":
    unittest.main()
