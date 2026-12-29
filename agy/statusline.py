#!/usr/bin/env python3
"""Antigravity CLI statusLine 렌더러.

agy가 stdin으로 전달하는 세션 상태 JSON에서 경로, 승인 모드, 모델/에포트,
5시간·주간 한도, 컨텍스트 잔여량을 한 줄로 조합해 출력한다.
"""

import json
import os
import re
import sys

MODE_LABELS = {
    "": "Ask",
    "default": "Ask",
    "accept-edits": "Accept edits",
    "auto": "Auto",
    "plan": "Plan",
}


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def format_cwd(data, home):
    workspace = data.get("workspace")
    path = ""
    if isinstance(workspace, dict):
        path = workspace.get("current_dir") or ""
    if not path:
        path = data.get("cwd") or ""
    if not isinstance(path, str):
        return None
    path = path.strip()
    if not path:
        return None
    if len(path) > 1:
        path = path.rstrip("/")
    home = home.rstrip("/") if home else ""
    if home:
        if path == home:
            return "~"
        if path.startswith(home + "/"):
            return "~" + path[len(home):]
    return path


def format_mode(data):
    raw = data.get("cycle_mode")
    # 기본 Ask 모드에서는 agy가 cycle_mode 키를 생략하므로 인증 완료 이후의 생략은 Ask로 본다.
    if raw is None and data.get("agent_state") == "authenticating":
        return None
    key = raw.strip() if isinstance(raw, str) else ""
    return MODE_LABELS.get(key, key)


def format_model(model):
    if not isinstance(model, dict):
        return None
    name = (model.get("display_name") or model.get("id") or "").strip()
    if not name:
        return None
    effort = model.get("effort")
    if isinstance(effort, dict):
        effort = effort.get("level")
    if isinstance(effort, str) and effort.strip():
        effort_label = effort.strip().lower()
        # agy의 display_name은 "Gemini Neon (High)"처럼 괄호로 effort를 포함하므로 중복 표기를 제거한다.
        suffix = re.compile(rf"\s*\({re.escape(effort_label)}\)\s*$", re.IGNORECASE)
        base = suffix.sub("", name).strip()
        return f"{base} {effort_label}"
    return name


def preferred_quota_prefixes(model):
    if isinstance(model, dict):
        text = f"{model.get('id') or ''} {model.get('display_name') or ''}".lower()
        if "claude" in text or "gpt" in text:
            return ("3p", "gemini")
    return ("gemini", "3p")


def extract_fraction(bucket):
    if not isinstance(bucket, dict) or bucket.get("disabled"):
        return None
    fraction = bucket.get("remaining_fraction")
    if not is_number(fraction):
        return None
    return max(0.0, min(1.0, float(fraction)))


def pick_quota_fraction(quota, prefixes, suffixes):
    for prefix in prefixes:
        for suffix in suffixes:
            fraction = extract_fraction(quota.get(f"{prefix}-{suffix}"))
            if fraction is not None:
                return fraction
    for key, bucket in quota.items():
        if isinstance(key, str) and any(key.endswith(f"-{suffix}") for suffix in suffixes):
            fraction = extract_fraction(bucket)
            if fraction is not None:
                return fraction
    return None


def format_quota(data):
    quota = data.get("quota")
    if not isinstance(quota, dict) or not quota:
        return []
    prefixes = preferred_quota_prefixes(data.get("model"))
    parts = []
    for label, suffixes in (("5h", ("5h",)), ("weekly", ("weekly", "7d"))):
        fraction = pick_quota_fraction(quota, prefixes, suffixes)
        if fraction is not None:
            parts.append(f"{label} {round(fraction * 100)}% left")
    return parts


def format_context(data):
    window = data.get("context_window")
    if not isinstance(window, dict):
        return None
    # 모델 로드 전 초기 프레임은 context_window_size=0, remaining_percentage=0으로 오므로 표시하지 않는다.
    if "context_window_size" in window:
        size = window.get("context_window_size")
        if not is_number(size) or size <= 0:
            return None
    remaining = window.get("remaining_percentage")
    if is_number(remaining):
        pct = round(max(0.0, min(100.0, float(remaining))))
        return f"ctx {pct}% left"
    used = window.get("used_percentage")
    if is_number(used):
        pct = round(max(0.0, min(100.0, 100.0 - float(used))))
        return f"ctx {pct}% left"
    return None


def render(data, home=None):
    if not isinstance(data, dict):
        return ""
    if home is None:
        home = os.path.expanduser("~")
    parts = []
    cwd = format_cwd(data, home)
    if cwd:
        parts.append(cwd)
    mode = format_mode(data)
    if mode:
        parts.append(mode)
    model = format_model(data.get("model"))
    if model:
        parts.append(model)
    parts.extend(format_quota(data))
    context = format_context(data)
    if context:
        parts.append(context)
    return " · ".join(parts)


def main():
    raw = sys.stdin.read().strip()
    if not raw:
        return 0
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return 0
    line = render(data)
    if line:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
