import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).with_name("pane-role.py").resolve()
spec = importlib.util.spec_from_file_location("pane_role", SCRIPT)
pane = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pane)


def tabs(status="running", command="-"):
    return ("TAB     TITLE       WORKSPACE  STATUS   AGENT  COMMAND\n"
            "#6 *    main        작업         running  idle   codex\n"
            f"#38     테스트 탭       작업         {status:<7}  idle   {command}\n")


class PaneTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp).resolve() / "작업 ' $(literal)"
        self.root.mkdir()
        self.output = self.root / "docs/agent-worklog/search/review-1"
        self.brief = self.root / "brief.md"
        self.brief.write_text("범위와 검증 로그만 검토\n두 번째 줄\n")
        self.enterContext(patch.dict(os.environ, {"MAST": "1", "MAST_TAB": "6", "OPENCODE_CONFIG_CONTENT": "{}"}))
        self.binary = self.enterContext(patch.object(pane, "binary", side_effect=lambda name: name))
        self.ls = self.enterContext(patch.object(subprocess, "check_output", return_value=tabs()))
        self.send = self.enterContext(patch.object(subprocess, "run"))

    def start(self, *flags):
        args = [str(SCRIPT), "--role", "review", "--target-tab", "#38", "--model", "codex:top",
                "--workdir", str(self.root), "--brief", str(self.brief), "--output-dir", str(self.output)]
        with patch.object(sys, "argv", args + list(flags)), patch("builtins.print"):
            pane.main()

    def test_start_sends_one_shell_command_and_only_copies_the_brief(self):
        self.start("--effort", "xhigh")
        self.ls.assert_called_once_with(["mast", "ls"], text=True)
        self.send.assert_called_once()
        *prefix, line = self.send.call_args.args[0]
        self.assertEqual(prefix, ["mast", "send", "#38"])
        self.assertTrue(line.isprintable())
        self.assertNotIn("범위", line)
        self.assertEqual(list(self.output.iterdir()), [self.output / "brief.md"])
        self.assertEqual((self.output / "brief.md").read_bytes(), self.brief.read_bytes())

        python, *argv = shlex.split(line)
        self.assertEqual((python, argv[0]), (sys.executable, str(SCRIPT)))
        with patch.dict(os.environ, MAST_TAB="38"), patch.object(sys, "argv", argv), patch.object(pane, "launch") as run:
            pane.main()
        args, tab = run.call_args.args
        self.assertEqual((args.reply_tab, args.target_tab, tab), ("6", "38", "38"))
        self.assertEqual((args.workdir, args.output_dir), (self.root, self.output))
        self.assertEqual(args.model, pane.MODELS["codex"]["top"]["model"])
        self.assertEqual(args.effort, "xhigh")
        self.send.assert_called_once()
        with self.assertRaises(FileExistsError):
            self.start()
        self.send.assert_called_once()

    def test_only_another_running_empty_shell_is_eligible(self):
        for listing in [tabs("viewer"), tabs("exited"), tabs(command="codex"), tabs(command="?"),
                        tabs().replace("#38 ", "#39 "), "잘못된 헤더\n"]:
            self.ls.return_value = listing
            with self.subTest(listing=listing), self.assertRaises(ValueError):
                self.start()
        with self.assertRaises(ValueError):
            self.start("--target-tab", "6")
        self.send.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_invalid_request_does_not_create_a_stage_or_send_anything(self):
        for flags in [("--model", "codex:missing"), ("--cli", "agy"), ("--model", "unqualified"),
                      ("--model", "claude:top", "--effort", "minimal"), ("--model", "agy:top", "--effort", "minimal"),
                      ("--output-dir", str(self.root / "src/review")), ("--output-dir", str(self.output) + "\nls")]:
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                self.start(*flags)
        self.brief.write_text(" \n")
        with self.assertRaises(ValueError):
            self.start()
        self.assertFalse(self.output.exists())
        self.send.assert_not_called()

    def test_send_failure_is_visible_and_keeps_brief_without_retrying(self):
        self.send.side_effect = subprocess.CalledProcessError(1, "mast")
        with self.assertRaises(subprocess.CalledProcessError):
            self.start()
        self.send.assert_called_once()
        self.assertEqual((self.output / "brief.md").read_text(), self.brief.read_text())

    def options(self, cli="codex", role="review"):
        return SimpleNamespace(role=role, cli=cli, model="provider/model", effort="high",
                               target_tab="38", reply_tab="6", workdir=self.root, output_dir=self.output)

    def test_launch_requires_the_right_interactive_tab_and_a_new_stage(self):
        args = self.options()
        with self.assertRaisesRegex(ValueError, "대상 탭"):
            pane.launch(args, "7")
        with patch.object(sys.stdin, "isatty", return_value=False), self.assertRaisesRegex(ValueError, "대화형"):
            pane.launch(args, "38")
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True):
            with self.assertRaisesRegex(ValueError, "브리프"):
                pane.launch(args, "38")
            self.start()
            (self.output / "result.md").touch()
            with self.assertRaisesRegex(ValueError, "브리프"):
                pane.launch(args, "38")

    def test_all_roles_get_direct_reply_instructions_in_a_fresh_interactive_cli(self):
        for cli in pane.CLIS:
            for role, name in pane.ROLE_FILES.items():
                with self.subTest(cli=cli, role=role):
                    command, env, cwd = pane.launch_command(self.options(cli, role))
                    worker = role == "worker"
                    self.assertEqual(command[0], cli)
                    self.assertEqual(cwd, str(self.root if worker else self.output))
                    self.assertFalse(set(command) & {"exec", "resume", "--resume", "--continue", "-p", "--print"})
                    prompt = next(arg for arg in command if "mast send" in arg)
                    self.assertIn((SCRIPT.parents[1] / "roles" / name).read_text(), prompt)
                    self.assertIn(str(self.output / "brief.md"), prompt)
                    self.assertIn(str(self.output / "result.md"), prompt)
                    self.assertIn("search/review-1", prompt)
                    self.assertIn("mast send --agent '#6' '[#38 ", prompt)
                    self.assertIn("mast send -l '#6'", prompt)
                    self.assertNotIn("pane-role.py", prompt)
                    if cli == "opencode":
                        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
                        agent = config["agent"][config["default_agent"]]
                        permissions = agent["permission"]
                        self.assertEqual((agent["model"], agent["variant"]), ("provider/model", "high"))
                        self.assertEqual(permissions["skill"], {"*": "deny", "mast": "allow"})
                        self.assertEqual(permissions["task"], "deny")
                        self.assertEqual(permissions["bash"]["*"], "allow" if worker else "ask")
                        self.assertEqual(permissions["external_directory"], {"*": "ask", str(self.output) + "/*": "allow"})
                        self.assertIn("--standalone", command)
                        self.assertEqual("--auto" in command, worker)
                    else:
                        self.assertEqual(command[command.index("--add-dir") + 1], str(self.output if worker else self.root))
                        self.assertIn("provider/model", command)
                    if cli == "codex":
                        self.assertIn('model_reasoning_effort="high"', command)
                        self.assertIn("features.multi_agent=false", command)
                    if cli in ("claude", "agy"):
                        self.assertEqual(command[command.index("--effort") + 1], "high")
                    if cli == "claude":
                        self.assertIn("WebFetch", command[command.index("--tools") + 1])
                    if cli == "agy":
                        self.assertEqual(command[command.index("--mode") + 1], "auto")
                        settings = json.loads(command[command.index("--settings") + 1])
                        self.assertEqual(settings.get("permissions", {}).get("allow", []),
                                         [] if worker else [f"write_file({self.output})"])

    def test_model_resolution_and_missing_binary_do_not_silently_substitute(self):
        with patch.object(pane, "MODELS", {"codex": {"test": {"model": "gpt-test", "effort": "max"}}}):
            self.assertEqual(pane.model_selection("codex:test"), ("codex", "gpt-test", "max"))
            self.assertEqual(pane.model_selection("gpt-test", "codex"), ("codex", "gpt-test", "max"))
            self.assertEqual(pane.model_selection("custom", "codex"), ("codex", "custom", None))
        self.binary.side_effect = ValueError("missing")
        with self.assertRaisesRegex(ValueError, "missing"):
            pane.launch_command(self.options())
        self.binary.assert_called_once_with("codex")
    def test_codex_trust_is_added_for_session_and_removed_after(self):
        config = self.root / "config.toml"
        original = 'model = "m"\n\n[projects."/other"]\ntrust_level = "trusted"\n'
        config.write_text(original)
        config.chmod(0o600)
        output = str(self.root / "docs" / "agent-worklog" / "t1" / "스케치 review")
        with patch.dict(os.environ, {"CODEX_HOME": str(self.root)}):
            with pane.codex_trust(output):
                self.assertEqual(tomllib.loads(config.read_text())["projects"][output]["trust_level"], "trusted")
                with config.open("a") as file:
                    file.write('\n[tui]\nstatus_line_use_colors = true\n')
        self.assertEqual(config.read_text(), original + '\n[tui]\nstatus_line_use_colors = true\n')
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
