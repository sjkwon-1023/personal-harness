import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).with_name("statusline.py")
spec = importlib.util.spec_from_file_location("agy_statusline", SCRIPT)
statusline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(statusline)


class StatuslineTests(unittest.TestCase):
    def test_renders_full_real_agy_payload(self):
        payload = {
            "cwd": "/tmp",
            "model": {
                "id": "Gemini Neon (High)",
                "display_name": "Gemini Neon (High)",
                "effort": "high",
            },
            "workspace": {
                "current_dir": "/home/sjkwon/code/personal/personal-harness",
                "project_dir": "/home/sjkwon/code/personal/personal-harness",
            },
            "context_window": {
                "total_input_tokens": 200000,
                "total_output_tokens": 5000,
                "context_window_size": 1048576,
                "used_percentage": 19.6,
                "remaining_percentage": 80.4,
                "current_usage": None,
            },
            "quota": {
                "3p-5h": {"remaining_fraction": 1},
                "3p-weekly": {"remaining_fraction": 1},
                "gemini-5h": {
                    "remaining_fraction": 0.87059176,
                    "reset_time": "2026-12-21T08:24:05Z",
                    "reset_in_seconds": 12651,
                },
                "gemini-weekly": {
                    "remaining_fraction": 0.9514563,
                    "reset_time": "2026-12-27T22:24:05Z",
                    "reset_in_seconds": 581451,
                },
            },
            "agent_state": "idle",
            "cycle_mode": "accept-edits",
        }
        self.assertEqual(
            statusline.render(payload, home="/home/sjkwon"),
            "~/code/personal/personal-harness · Accept edits · Gemini Neon high · 5h 87% left · weekly 95% left · ctx 80% left",
        )

    def test_skips_uninitialized_startup_fields(self):
        payload = {
            "cwd": "/tmp",
            "model": None,
            "workspace": {"current_dir": "/tmp", "project_dir": "/tmp"},
            "context_window": {
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "context_window_size": 0,
                "used_percentage": 0,
                "remaining_percentage": 0,
                "current_usage": None,
            },
            "agent_state": "authenticating",
        }
        self.assertEqual(statusline.render(payload, home="/home/sjkwon"), "/tmp")

    def test_selects_3p_quota_for_claude_and_gpt_models(self):
        payload = {
            "cwd": "/home/sjkwon/code/personal",
            "model": {
                "id": "claude-opus-5.5",
                "display_name": "Claude Opus 5.5",
                "effort": {"level": "medium"},
            },
            "cycle_mode": "auto",
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.2},
                "gemini-weekly": {"remaining_fraction": 0.3},
                "3p-5h": {"remaining_fraction": 1.0},
                "3p-weekly": {"remaining_fraction": 0.67},
            },
            "context_window": {
                "context_window_size": 200000,
                "used_percentage": 35,
            },
        }
        self.assertEqual(
            statusline.render(payload, home="/home/sjkwon"),
            "~/code/personal · Auto · Claude Opus 5.5 medium · 5h 100% left · weekly 67% left · ctx 65% left",
        )

    def test_keeps_non_effort_parentheses_and_home_exact_match(self):
        payload = {
            "cwd": "/home/sjkwon/",
            "model": {
                "id": "orchestrator-neon",
                "display_name": "Orchestrator (Neon)",
                "effort": "high",
            },
            "cycle_mode": "plan",
        }
        self.assertEqual(
            statusline.render(payload, home="/home/sjkwon"),
            "~ · Plan · Orchestrator (Neon) high",
        )

    def test_defaults_omitted_idle_mode_to_ask_and_skips_disabled_quota(self):
        payload = {
            "cwd": "/tmp/work",
            "model": None,
            "agent_state": "idle",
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

        for bad in ("", "not-json", "[]", '"text"'):
            res = subprocess.run(
                [sys.executable, str(SCRIPT)],
                input=bad,
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertEqual(res.stdout, "")


class InstallTests(unittest.TestCase):
    def run_install(self, home):
        env = os.environ.copy()
        env["HOME"] = str(home)
        return subprocess.run(
            ["bash", str(REPO / "install.sh")],
            env=env,
            text=True,
            capture_output=True,
            check=True,
        )

    def test_removes_only_the_generated_codex_rule_and_keeps_the_mast_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            rules = home / ".codex/rules"
            rules.mkdir(parents=True)
            managed = rules / "personal-harness.rules"
            custom = rules / "default.rules"
            helper = REPO / "pane/pane-role.py"
            legacy = f'prefix_rule(pattern=["python3", "{helper}", "finish"], decision="allow")\n'
            managed.write_text(legacy)
            custom.write_text(legacy)
            instructions = rules.parent / "AGENTS.md"
            block = "<!-- >>> mast integration >>> -->\nkeep\n<!-- <<< mast integration <<< -->\n"
            instructions.write_text("old\n" + block)

            self.run_install(home)
            self.assertFalse(managed.exists())
            self.assertEqual(custom.read_text(), legacy)
            expected = (REPO / "AGENTS.md").read_text() + "\n" + block
            self.assertEqual(instructions.read_text(), expected)
            managed.write_text(legacy + "# custom\n")
            self.run_install(home)
            self.assertEqual(managed.read_text(), legacy + "# custom\n")
            self.assertEqual(instructions.read_text(), expected)
            managed.unlink()
            managed.symlink_to(custom)
            self.run_install(home)
            self.assertTrue(managed.is_symlink())
            self.assertEqual(custom.read_text(), legacy)

    def test_merges_agy_settings_without_overwriting_existing_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            agy_dir = home / ".gemini" / "antigravity-cli"
            agy_dir.mkdir(parents=True)
            settings_path = agy_dir / "settings.json"
            helper = str(REPO / "pane" / "pane-role.py")
            initial = {
                "theme": "dark",
                "permissions": {
                    "allow": [
                        "command(git status)",
                        f"command(python3 {helper} ack)",
                        f"command(python3 {helper} finish)",
                        f"command(python3 {helper} finish --custom)",
                        "command(python3 /other/pane-role.py ack)",
                    ],
                    "deny": ["write_file(/etc)"],
                },
                "usageIndicators": [],
                "statusLine": {"command": "", "padding": 1},
            }
            settings_path.write_text(json.dumps(initial, indent=2) + "\n")

            first = self.run_install(home)
            self.assertIn("갱신:", first.stdout)
            merged = json.loads(settings_path.read_text())
            self.assertEqual(merged["theme"], "dark")
            self.assertEqual(merged["permissions"]["deny"], ["write_file(/etc)"])
            self.assertEqual(
                merged["permissions"]["allow"],
                [
                    "command(git status)",
                    f"command(python3 {helper} finish --custom)",
                    "command(python3 /other/pane-role.py ack)",
                ],
            )
            self.assertEqual(merged["usageIndicators"], ["context", "quota", "reset"])
            self.assertEqual(
                merged["statusLine"],
                {
                    "command": "python3 $HOME/.config/coding-harness/agy/statusline.py",
                    "padding": 1,
                    "type": "command",
                    "enabled": True,
                    "stack_with_default": True,
                },
            )

            # 두 번째 실행은 settings.json을 다시 쓰지 않아야 한다.
            second = self.run_install(home)
            self.assertNotIn(str(settings_path), second.stdout)

    def test_migrates_only_missing_legacy_statusline(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            directory = home / ".gemini" / "antigravity-cli"
            directory.mkdir(parents=True)
            script = directory / "statusline.py"
            settings = directory / "settings.json"
            original = {"command": f"python3 {script}", "enabled": False, "stack_with_default": False}
            settings.write_text(json.dumps({"statusLine": original}))
            script.touch()
            self.run_install(home)
            self.assertEqual(json.loads(settings.read_text())["statusLine"], original)

            script.unlink()
            self.run_install(home)
            expected = dict(original, command="python3 $HOME/.config/coding-harness/agy/statusline.py")
            self.assertEqual(json.loads(settings.read_text())["statusLine"], expected)
            self.assertTrue(script.is_symlink())
            self.assertTrue(script.samefile(SCRIPT))
            migrated = settings.read_bytes()
            self.run_install(home)
            self.assertEqual(settings.read_bytes(), migrated)

    def test_preserves_custom_usage_indicators_and_statusline_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            agy_dir = home / ".gemini" / "antigravity-cli"
            agy_dir.mkdir(parents=True)
            settings_path = agy_dir / "settings.json"
            initial = {
                "usageIndicators": ["context"],
                "statusLine": {
                    "type": "command",
                    "command": "/custom/status.sh",
                    "enabled": False,
                    "stack_with_default": False,
                },
            }
            settings_path.write_text(json.dumps(initial, indent=2) + "\n")

            self.run_install(home)
            merged = json.loads(settings_path.read_text())
            self.assertEqual(merged["usageIndicators"], ["context"])
            self.assertEqual(merged["statusLine"], initial["statusLine"])
            self.assertNotIn("permissions", merged)

    def test_skips_invalid_json_without_overwriting(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            agy_dir = home / ".gemini" / "antigravity-cli"
            agy_dir.mkdir(parents=True)
            settings_path = agy_dir / "settings.json"
            broken = "{not valid json\n"
            settings_path.write_text(broken)

            result = self.run_install(home)
            self.assertIn("건너뜀:", result.stderr)
            self.assertEqual(settings_path.read_text(), broken)


if __name__ == "__main__":
    unittest.main()
