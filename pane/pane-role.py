#!/usr/bin/env python3
import argparse
import contextlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys


HERE = Path(__file__).resolve().parent
MODELS = json.loads((HERE.parent / "models.json").read_text())
CLIS = ("claude", "codex", "opencode", "agy")
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
UNSUPPORTED_EFFORTS = {"claude": ("none", "minimal"), "agy": ("minimal",)}
ROLE_FILES = {"worker": "implementer.md", "plan": "planner.md", "research": "researcher.md",
              "plan-review": "reviewer.md", "review": "reviewer.md"}


def model_selection(model, cli=None):
    """(cli, 모델 ID, models.json에 정한 effort 또는 None)을 돌려준다."""
    tier_cli, _, tier = model.partition(":")
    if tier and tier_cli in CLIS:
        if tier not in MODELS.get(tier_cli, {}):
            raise ValueError(f"models.json에 {tier_cli}의 {tier} 등급이 없습니다")
        if cli and cli != tier_cli:
            raise ValueError("등급 지정의 CLI와 --cli가 다릅니다")
        entry = MODELS[tier_cli][tier]
        return tier_cli, entry["model"], entry.get("effort")
    if cli not in CLIS or not model or model.startswith("-") or any(c.isspace() for c in model):
        raise ValueError("--model에는 <cli>:<등급> 또는 --cli와 함께 공백 없는 정확한 모델 ID가 필요합니다")
    entry = next((e for e in MODELS.get(cli, {}).values() if e["model"] == model), {})
    return cli, model, entry.get("effort")


def binary(name):
    found = shutil.which(name)
    if found:
        return found
    path = Path.home() / (".opencode/bin/opencode" if name == "opencode" else f".local/bin/{name}")
    if path.is_file() and os.access(path, os.X_OK):
        return str(path)
    raise ValueError(f"실행 파일이 없습니다: {name}")


def tab(value):
    value = str(value).removeprefix("#")
    if not re.fullmatch(r"[1-9][0-9]*", value):
        raise ValueError("pane은 mast ls의 숫자 ID로 지정해야 합니다")
    return value


def current_tab():
    if not os.environ.get("MAST"):
        raise ValueError("mast pane 안에서 실행해야 합니다")
    return tab(os.environ.get("MAST_TAB", ""))


def empty_shell(target):
    lines = subprocess.check_output([binary("mast"), "ls"], text=True).splitlines()
    if not lines or lines[0].split()[-3:] != ["STATUS", "AGENT", "COMMAND"]:
        raise ValueError("mast ls 응답 형식을 확인할 수 없습니다")
    status, agent, command = (lines[0].index(key) for key in ("STATUS", "AGENT", "COMMAND"))
    # 뷰어와 종료된 탭도 COMMAND가 "-"다.
    return any(line.startswith(f"#{target} ") and line[status:agent].strip() == "running"
               and line[command:].strip() == "-" for line in lines[1:])


def replace_text(path, text):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text)
    shutil.copymode(path, temporary)
    temporary.replace(path)


@contextlib.contextmanager
def codex_trust(path):
    # Codex는 처음 여는 폴더마다 trust를 묻고, 상위 폴더 trust나 -c projects 오버라이드로는 이를 건너뛰지 않는다.
    config = (Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml").resolve(strict=True)
    block = ["\n", f"[projects.{json.dumps(path, ensure_ascii=False)}]\n", "trust_level = \"trusted\"\n"]
    replace_text(config, config.read_text().rstrip("\n") + "\n" + "".join(block))
    try:
        yield
    finally:
        lines = config.read_text().splitlines(keepends=True)
        for start in range(len(lines) - 2):
            if lines[start:start + 3] == block:
                replace_text(config, "".join(lines[:start] + lines[start + 3:]))
                break


def start(args, sender):
    if args.target_tab == sender or not empty_shell(args.target_tab):
        raise ValueError("같은 워크스페이스의 다른 빈 shell 탭을 지정하세요")
    brief = args.brief.read_text()
    if not brief.strip():
        raise ValueError("비어 있지 않은 브리프가 필요합니다")
    command = [sys.executable, str(Path(__file__).resolve()), "--target-tab", args.target_tab,
               "--reply-tab", sender, "--role", args.role, "--cli", args.cli, "--model", args.model,
               "--workdir", str(args.workdir), "--output-dir", str(args.output_dir)]
    if args.effort:
        command.extend(["--effort", args.effort])
    line = shlex.join(command)
    if not line.isprintable() or len(line.encode()) > 24 * 1024:
        raise ValueError("시작 명령은 제어 문자 없이 24 KiB 이하여야 합니다")
    args.output_dir.mkdir(parents=True, exist_ok=False, mode=0o700)
    (args.output_dir / "brief.md").write_text(brief)
    subprocess.run([binary("mast"), "send", f"#{args.target_tab}", line], check=True)
    print(f"#{args.target_tab}에 {args.role} 시작을 요청했습니다. 수신 여부는 확인되지 않았습니다.")


def launch_command(args):
    role = (HERE.parent / "roles" / ROLE_FILES[args.role]).read_text()
    protocol = (HERE / "PROTOCOL.md").read_text()
    protocol = protocol.replace("#<상대>", "#" + args.reply_tab).replace("#<내탭>", "#" + args.target_tab)
    prompt = (f"{role}\n{protocol}\n"
              f"담당 역할 {args.role}, 내 탭 #{args.target_tab}, 메인 탭 #{args.reply_tab}\n"
              f"작업/단계 {args.output_dir.parent.name}/{args.output_dir.name}\n"
              f"작업 디렉터리 {args.workdir}\n브리프 {args.output_dir / 'brief.md'}\n"
              f"결과 {args.output_dir / 'result.md'}")
    environment = os.environ.copy()
    worker = args.role == "worker"
    workdir, output = str(args.workdir), str(args.output_dir)
    cwd, added_dir = (workdir, output) if worker else (output, workdir)
    cli, model, effort = args.cli, args.model, args.effort
    if cli == "opencode":
        config = json.loads(environment.get("OPENCODE_CONFIG_CONTENT", "{}"))
        if not isinstance(config, dict) or not isinstance(config.get("agent", {}), dict):
            raise ValueError("OPENCODE_CONFIG_CONTENT와 agent는 객체여야 합니다")
        agent = json.loads((HERE / "worker-config.json").read_text())["agent"]["chunk-worker"]
        agent["model"] = model
        if effort:
            agent["variant"] = effort
        agent["prompt"] = role
        agent["permission"]["external_directory"] = {"*": "ask", output + "/*": "allow"}
        if not worker:
            agent["permission"]["bash"]["*"] = "ask"
        # OpenCode v2 TUI는 모델과 역할을 전용 서버의 설정으로 받는다.
        config["model"] = config["small_model"] = model
        config["default_agent"] = "chunk-worker"
        config.setdefault("agent", {})["chunk-worker"] = agent
        environment["OPENCODE_CONFIG_CONTENT"] = json.dumps(config, ensure_ascii=False)
        command = [binary(cli), cwd, "--standalone", "--prompt", prompt]
        if worker:
            command.append("--auto")
    elif cli == "codex":
        command = [binary(cli), "--model", model, "--cd", cwd, "--add-dir", added_dir,
                   "--sandbox", "workspace-write", "-c", "features.multi_agent=false", "-c", "notify=[]"]
        if effort:
            command.extend(["-c", "model_reasoning_effort=" + json.dumps(effort)])
        command.append(prompt)
    elif cli == "claude":
        command = [binary(cli), "--model", model, "--add-dir", added_dir,
                   "--tools", "Bash,Read,Write,Edit,Grep,Glob,WebSearch,WebFetch"]
        if effort:
            command.extend(["--effort", effort])
        command.extend(["--", prompt])
    elif cli == "agy":
        settings = {"trustedWorkspaces": [cwd, added_dir]}
        if not worker:
            settings["permissions"] = {"allow": [f"write_file({cwd})"]}
        command = [binary(cli), "--model", model, "--mode", "auto", "--add-dir", added_dir,
                   "--settings", json.dumps(settings, ensure_ascii=False)]
        if effort:
            command.extend(["--effort", effort])
        command.extend(["--prompt-interactive", prompt])
    return command, environment, cwd


def launch(args, receiver):
    if args.target_tab != receiver or args.reply_tab == receiver:
        raise ValueError("지정한 대상 탭에서만 실행할 수 있습니다")
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("화면에 보이는 대화형 pane에서만 실행할 수 있습니다")
    if not (args.output_dir / "brief.md").is_file() or (args.output_dir / "result.md").exists():
        raise ValueError("새 브리프가 있는 단계 폴더에서만 시작할 수 있습니다")
    command, environment, cwd = launch_command(args)
    if args.cli != "codex" or args.role == "worker":
        os.chdir(cwd)
        os.execvpe(command[0], command, environment)

    # Codex의 임시 trust를 회수할 때만 부모 프로세스를 남긴다.
    with codex_trust(cwd), subprocess.Popen(command, cwd=cwd, env=environment) as process:
        previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            return process.wait()
        finally:
            signal.signal(signal.SIGINT, previous)


def main():
    parser = argparse.ArgumentParser(description="빈 mast 탭에서 새 대화형 AI 세션을 시작합니다")
    parser.add_argument("--target-tab", required=True, type=tab)
    parser.add_argument("--role", choices=ROLE_FILES, required=True)
    parser.add_argument("--model", required=True, help="<cli>:<등급> 또는 --cli와 함께 쓸 모델 ID")
    parser.add_argument("--cli", choices=CLIS)
    parser.add_argument("--effort", choices=EFFORTS)
    parser.add_argument("--workdir", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--brief", type=Path)
    source.add_argument("--reply-tab", type=tab, help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.cli, args.model, default_effort = model_selection(args.model, args.cli)
    args.effort = args.effort or default_effort
    if args.effort in UNSUPPORTED_EFFORTS.get(args.cli, ()):
        raise ValueError(f"{args.cli}에서 지원하지 않는 effort입니다: {args.effort}")
    args.workdir = args.workdir.resolve(strict=True)
    args.output_dir = args.output_dir.resolve()
    if not args.workdir.is_dir():
        raise ValueError("작업 디렉터리가 필요합니다")
    if args.role != "worker" and args.output_dir.is_relative_to(args.workdir):
        if args.output_dir.parent.parent != args.workdir / "docs" / "agent-worklog":
            raise ValueError("프로젝트 내 계획·검수 결과는 docs/agent-worklog/<task-id>/<단계>에만 저장할 수 있습니다")
    here = current_tab()
    if args.reply_tab:
        return launch(args, here)
    start(args, here)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError, KeyboardInterrupt) as error:
        print(str(error) or type(error).__name__, file=sys.stderr)
        sys.exit(1)
