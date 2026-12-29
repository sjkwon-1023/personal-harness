# personal-harness

Claude Code, Codex, OpenCode, Antigravity CLI가 함께 쓰는 개인 전역 지침·스킬·역할·서브에이전트 설정이다.

| 경로 | 내용 |
|---|---|
| `AGENTS.md` | 전역 지침 |
| `skills/` | 모든 CLI 공용 스킬 |
| `claude/rules/` | Claude Code에만 주는 전역 규칙. `~/.claude/rules/`로 링크한다 |
| `agy/rules/` | Antigravity CLI에만 주는 전역 규칙. `~/.gemini/config/rules/`로 링크한다 |
| `agy/statusline.py` | Antigravity CLI `statusLine`용 Python 3 표준 라이브러리 상태줄 스크립트. 설치 시 `~/.gemini/antigravity-cli/statusline.py`가 없으면 이 파일로 연결한다 |
| `roles/` | 위임 세션에 주입하는 역할 지침 |
| `models.json` | CLI별 등급(`mini`/`light`/`standard`/`top`)의 모델 ID와 effort. 모델을 바꿀 때는 이 파일만 고친다 |
| `pane/` | Mast 대화 규칙, 대화형 세션 시작기, 난이도별 역할 조합(`routing.json`) |
| `agents/` | 서브에이전트 본문, CLI별 모델(`agents.json`), 생성 스크립트 |
| `bin/new-worktree` | 베어 워크트리 컨테이너용 워크트리 생성 명령 |

## 설치

필요한 것: git, python3 3.9 이상(macOS는 Xcode Command Line Tools), 쓰려는 CLI의 설치와 로그인.

```bash
mkdir -p ~/code/personal-harness && cd ~/code/personal-harness
git clone --bare https://github.com/sjkwon-1023/personal-harness.git .bare
printf 'gitdir: ./.bare\n' > .git
git -C .bare config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'
git -C .bare fetch origin
git -C .bare remote set-head origin -a
git -C .bare worktree add ../main main
./main/install.sh
```

`install.sh`는 다음을 한다. 링크가 아닌 파일이 이미 있으면 덮어쓰지 않고 알린다.

- `~/.config/coding-harness`를 이 워크트리로 링크한다. 지침과 스킬은 이 경로를 기준으로 서로를 가리킨다.
- 설치된 CLI마다 전역 지침 파일과 스킬 폴더를 링크한다. Claude Code에는 `claude/rules/`, Antigravity CLI에는 `agy/rules/`의 규칙 파일도 링크한다.
- `~/.codex/AGENTS.md`는 mast 관리 블록을 유지한 복사본으로 갱신한다.
- 이전 설치기가 Codex와 Antigravity CLI에 만든 `pane-role.py`의 `ack`·`finish` 허용 규칙만 정리한다. `mast send`를 자동 승인하는 규칙은 추가하지 않는다.
- `agents/sync.py`로 CLI별 서브에이전트 파일을 만든다.
- OpenCode는 `disable-model-invocation`을 지키지 않으므로, 이 값이 `true`인 스킬을 OpenCode 설정의 `permission.skill`에 `ask`로 넣는다.
- `~/.gemini/antigravity-cli`가 있으면 기존 `settings.json`을 보존하면서 기본 `usageIndicators`(`context`, `quota`, `reset`), 상태줄 설정을 병합한다. `statusLine.command`가 비어 있거나 이전 경로인 `~/.gemini/antigravity-cli/statusline.py`의 파일이 사라졌으면 하네스의 `agy/statusline.py`를 사용한다.
- `~/.local/bin/new-worktree`를 링크하고 PATH와 CLI 설치 여부를 확인한다.

## Mast에서 위임하기

`dispatch-plan`은 [새 세션 시작](pane/PANE.md)에만 `pane-role.py`를 쓴다. 이후 질문·답변·완료 보고는 같은 탭끼리 [직접 전송](pane/PROTOCOL.md)한다. Codex에는 `mast send --agent '#42' '검토를 마쳤습니다.'`처럼 보낸다. 구버전의 전송 방법도 같은 규칙에 있다.

단계별로 `brief.md`, `result.md`와 필요한 검증 로그를 남기고 메인이 `progress.md`에 인수 여부를 기록한다. 진행 중인 기존 위임은 마친 뒤 업데이트한다.

## 업데이트

`main` 워크트리에서 `git pull`하면 링크된 지침과 스킬은 바로 반영된다. `AGENTS.md`, `models.json`, `agents/`, 스킬·규칙 목록이 바뀌었으면
`./install.sh`를 다시 실행한다. 수정은 `new-worktree`로 만든 기능 워크트리에서 하고 PR로 머지한다.

## 레포에 두지 않는 것

인증 정보, `~/.claude/settings.json`·`~/.codex/config.toml` 같은 컴퓨터별 설정, mast가 설치하는 스킬과 훅,
claude.ai에서 동기화되는 스킬, 실행 기록(각 워크트리의 `docs/agent-worklog/`).
