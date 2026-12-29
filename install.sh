#!/usr/bin/env bash
# personal-harness를 이 컴퓨터의 에이전트 CLI에 연결한다. 여러 번 실행해도 결과가 같다.
# macOS 기본 bash 3.2와 BSD 도구에서도 돌아야 하므로 GNU 전용 옵션과 bash 4 문법을 쓰지 않는다.
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd -P)"
HARNESS="$HOME/.config/coding-harness"

link() {
	local target="$1" path="$2"
	if [ -L "$path" ]; then
		if [ "$(readlink "$path")" = "$target" ]; then return 0; fi
		rm "$path"
	elif [ -e "$path" ]; then
		printf '건너뜀: %s 이(가) 링크가 아닌 파일로 있습니다. 확인해 옮긴 뒤 다시 실행하세요.\n' "$path" >&2
		return 0
	fi
	mkdir -p "$(dirname "$path")"
	ln -s "$target" "$path"
	printf '링크: %s -> %s\n' "$path" "$target"
}

link_skills() {
	local source="$1" dir="$2" skill path
	for skill in "$REPO/$source"/*/; do
		link "$HARNESS/$source/$(basename "$skill")" "$dir/$(basename "$skill")"
	done
	# 레포에서 지운 스킬의 링크는 끊긴 채 남으므로 하네스를 가리키는 것만 정리한다.
	for path in "$dir"/*; do
		if [ -L "$path" ] && [ ! -e "$path" ]; then
			case "$(readlink "$path")" in
			"$HARNESS"/*) rm "$path" && printf '삭제: 끊긴 링크 %s\n' "$path" ;;
			esac
		fi
	done
}

# mast가 관리 블록을 덧붙이면서 링크를 일반 파일로 바꾸므로 Codex 지침은 복사본으로 두고 블록을 보존한다.
sync_codex_agents() {
	local file="$HOME/.codex/AGENTS.md" block=""
	if [ -f "$file" ] && [ ! -L "$file" ]; then
		block="$(sed -n '/^<!-- >>> mast integration/,$p' "$file")"
	fi
	{
		cat "$HARNESS/AGENTS.md"
		if [ -n "$block" ]; then printf '\n%s\n' "$block"; fi
	} >"$file.tmp"
	if [ -f "$file" ] && [ ! -L "$file" ] && cmp -s "$file.tmp" "$file"; then
		rm "$file.tmp"
		return 0
	fi
	rm -f "$file"
	mv "$file.tmp" "$file"
	printf '갱신: %s\n' "$file"
}

# Codex sandbox에서는 mast가 터미널을 열지 못해 [HARNESS-DONE] 회신이 사라지므로 finish만 sandbox 밖에서 자동 실행한다.
# request.json의 helper는 pane-role.py의 실제 경로라서 링크 대신 이 워크트리 경로로 규칙 파일을 만든다.
# default.rules는 Codex가 "항상 허용" 승인을 기록하는 파일이라 건드리지 않는다.
sync_codex_rules() {
	local file="$HOME/.codex/rules/personal-harness.rules"
	mkdir -p "$(dirname "$file")"
	printf 'prefix_rule(pattern=["python3", "%s", "finish"], decision="allow")\n' "$REPO/pane/pane-role.py" >"$file.tmp"
	if [ -f "$file" ] && cmp -s "$file.tmp" "$file"; then
		rm "$file.tmp"
		return 0
	fi
	mv "$file.tmp" "$file"
	printf '갱신: %s\n' "$file"
}

# OpenCode는 disable-model-invocation을 모르므로, 명시 호출 전용 스킬은 skill 권한을 ask로 두어 자동 호출을 막는다.
sync_opencode_skill_permissions() {
	python3 - "$REPO/skills" "$HOME/.config/opencode" <<'PY'
import json
import re
import sys
from pathlib import Path

skills, config_dir = Path(sys.argv[1]), Path(sys.argv[2])
explicit = sorted(p.parent.name for p in skills.glob("*/SKILL.md")
                  if re.search(r"^disable-model-invocation:\s*true\s*$", p.read_text().split("\n---", 1)[0], re.M))
path = next((config_dir / name for name in ("opencode.jsonc", "opencode.json") if (config_dir / name).is_file()),
            config_dir / "opencode.jsonc")
wanted = {"permission": {"skill": {name: "ask" for name in explicit}}}
try:
    config = json.loads(path.read_text()) if path.is_file() else {}
except json.JSONDecodeError:
    config = None
permission = config.setdefault("permission", {}) if isinstance(config, dict) else None
if not isinstance(permission, dict):
    print(f"건너뜀: {path}을(를) 자동으로 고칠 수 없습니다(주석 등). 다음 설정을 직접 넣으세요.\n  {json.dumps(wanted)}",
          file=sys.stderr)
    sys.exit(0)
skill = permission.get("skill", {})
if isinstance(skill, str):
    skill = {"*": skill}
missing = [name for name in explicit if name not in skill]
if missing:
    skill.update({name: "ask" for name in missing})
    permission["skill"] = skill
    path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n")
    print(f"갱신: {path} (skill 권한 ask: {', '.join(missing)})")
PY
}

# Antigravity CLI 기존 사용자 설정을 보존하면서 위임 helper 권한·사용량 표시·상태줄 기본값을 병합한다.
sync_agy_settings() {
	python3 - "$REPO/pane/pane-role.py" "$HOME/.gemini/antigravity-cli/settings.json" <<'PY'
import json
import shutil
import sys
from pathlib import Path

helper, path = sys.argv[1], Path(sys.argv[2])
try:
    config = json.loads(path.read_text()) if path.is_file() else {}
except json.JSONDecodeError:
    config = None
if not isinstance(config, dict):
    print(f"건너뜀: {path}을(를) 자동으로 고칠 수 없습니다(JSON 형식을 확인하세요).", file=sys.stderr)
    sys.exit(0)

changes = []

allow_rules = [
    f"command(python3 {helper} ack)",
    f"command(python3 {helper} finish)",
]
permissions = config.get("permissions")
if permissions is None:
    permissions = {}
    config["permissions"] = permissions
if isinstance(permissions, dict):
    allow = permissions.get("allow")
    if allow is None:
        allow = []
        permissions["allow"] = allow
    if isinstance(allow, list):
        missing = [rule for rule in allow_rules if rule not in allow]
        if missing:
            allow.extend(missing)
            changes.append("permissions.allow")
    else:
        print(f"건너뜀: {path}의 permissions.allow가 배열이 아니어서 권한 규칙을 추가하지 않았습니다.", file=sys.stderr)
else:
    print(f"건너뜀: {path}의 permissions가 객체가 아니어서 권한 규칙을 추가하지 않았습니다.", file=sys.stderr)

indicators = config.get("usageIndicators")
if indicators is None or indicators == []:
    config["usageIndicators"] = ["context", "quota", "reset"]
    changes.append("usageIndicators")

status_line = config.get("statusLine")
if status_line is None:
    status_line = {}
    config["statusLine"] = status_line
if isinstance(status_line, dict):
    command = status_line.get("command")
    default_command = "python3 $HOME/.config/coding-harness/agy/statusline.py"
    legacy_script = path.with_name("statusline.py")
    if not isinstance(command, str) or not command.strip():
        status_line["type"] = "command"
        status_line["command"] = default_command
        status_line["enabled"] = True
        status_line["stack_with_default"] = True
        changes.append("statusLine")
    elif command.strip() in (f"python3 {legacy_script}", "python3 $HOME/.gemini/antigravity-cli/statusline.py",
                              "python3 ~/.gemini/antigravity-cli/statusline.py") and not legacy_script.exists():
        status_line["command"] = default_command
        changes.append("statusLine.command")
else:
    print(f"건너뜀: {path}의 statusLine이 객체가 아니어서 상태줄을 설정하지 않았습니다.", file=sys.stderr)

if changes:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n")
    if path.is_file():
        shutil.copymode(path, tmp)
    tmp.replace(path)
    print(f"갱신: {path} ({', '.join(changes)})")
PY
}

for tool in git python3; do
	if ! command -v "$tool" >/dev/null 2>&1; then
		printf '필수 도구가 없습니다: %s\n' "$tool" >&2
		exit 1
	fi
done

link "$REPO" "$HARNESS"

if [ -d "$HOME/.claude" ]; then
	link "$HARNESS/AGENTS.md" "$HOME/.claude/CLAUDE.md"
	link_skills skills "$HOME/.claude/skills"
	for rule in "$REPO"/claude/rules/*.md; do
		link "$HARNESS/claude/rules/$(basename "$rule")" "$HOME/.claude/rules/$(basename "$rule")"
	done
fi
if [ -d "$HOME/.codex" ]; then
	sync_codex_agents
	sync_codex_rules
	link_skills skills "$HOME/.codex/skills"
fi
if [ -d "$HOME/.config/opencode" ]; then
	link "$HARNESS/AGENTS.md" "$HOME/.config/opencode/AGENTS.md"
	link_skills skills "$HOME/.config/opencode/skills"
	sync_opencode_skill_permissions
fi
if [ -d "$HOME/.gemini/antigravity-cli" ]; then
	link "$HARNESS/AGENTS.md" "$HOME/.gemini/GEMINI.md"
	link_skills skills "$HOME/.gemini/antigravity-cli/skills"
	for rule in "$REPO"/agy/rules/*.md; do
		link "$HARNESS/agy/rules/$(basename "$rule")" "$HOME/.gemini/config/rules/$(basename "$rule")"
	done
	sync_agy_settings
	legacy_script="$HOME/.gemini/antigravity-cli/statusline.py"
	if [ ! -e "$legacy_script" ] && [ ! -L "$legacy_script" ]; then
		link "$HARNESS/agy/statusline.py" "$legacy_script"
	fi
fi
link_skills skills "$HOME/.agents/skills"

python3 "$REPO/agents/sync.py"

link "$HARNESS/bin/new-worktree" "$HOME/.local/bin/new-worktree"
case ":$PATH:" in
*":$HOME/.local/bin:"*) ;;
*) printf '알림: ~/.local/bin이 PATH에 없습니다. 셸 설정(zsh는 ~/.zshrc)에 다음 줄을 추가하세요.\n  export PATH="$HOME/.local/bin:$PATH"\n' ;;
esac

missing=""
for cli in claude codex opencode agy gh mast; do
	if command -v "$cli" >/dev/null 2>&1; then continue; fi
	if [ "$cli" = opencode ] && [ -x "$HOME/.opencode/bin/opencode" ]; then continue; fi
	missing="$missing $cli"
done
if [ -n "$missing" ]; then
	printf '알림: 없는 명령:%s — 쓰려는 CLI는 설치 후 로그인하세요.\n' "$missing"
fi
