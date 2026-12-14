#!/usr/bin/env python3
"""Antigravity CLI 커스텀 상태줄 렌더러.

agy가 stdin으로 전달하는 세션 상태 JSON에서 모델·경로·실행 모드·쿼터(5h/weekly)를
한 줄로 조합해 출력한다.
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
        # agy display_name에 "Gemini 4 Neon (High)"처럼 괄호로 effort가 붙어 있어 중복 표기를 피한다.
        suffix = re.compile(rf"\s*\({re.escape(effort_label)}\)\s*$", re.IGNORECASE)
        base = suffix.sub("", name).strip()
        return f"{base} {effort_label}"
    return name


def format_cwd(data, home):
    workspace = data.get("workspace")
    path = ""
    if isinstance(workspace, dict):
        path = workspace.get("current_dir") or ""
    if not path:
        path = data.get("cwd") or ""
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
    key = raw.strip() if isinstance(raw, str) else ""
    return MODE_LABELS.get(key, key)


def preferred_quota_prefixes(model):
    if isinstance(model, dict):
        text = f"{model.get('id') or ''} {model.get('display_name') or ''}".lower()
        if "claude" in text or "gpt" in text:
            return ("3p", "gemini")
    return ("gemini", "3p")


def pick_quota_fraction(quota, prefixes, suffixes):
    candidates = [f"{prefix}-{suffix}" for prefix in prefixes for suffix in suffixes]
    for key in candidates:
        bucket = quota.get(key)
        fraction = extract_fraction(bucket)
        if fraction is not None:
            return fraction
    for key, bucket in quota.items():
        if any(key.endswith(f"-{suffix}") for suffix in suffixes):
            fraction = extract_fraction(bucket)
            if fraction is not None:
                return fraction
    return None


def extract_fraction(bucket):
    if not isinstance(bucket, dict) or bucket.get("disabled"):
        return None
    fraction = bucket.get("remaining_fraction")
    if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
        return None
    return max(0.0, min(1.0, float(fraction)))


def format_quota(data):
    quota = data.get("quota")
    if not isinstance(quota, dict) or not quota:
        return []
    prefixes = preferred_quota_prefixes(data.get("model"))
    parts = []
    for label, suffixes in (("5h", ("5h",)), ("weekly", ("weekly", "7d"))):
        fraction = pick_quota_fraction(quota, prefixes, suffixes)
        if fraction is not None:
            pct = round(fraction * 100)
            parts.append(f"{label} {pct}% left")
    return parts


def render(data, home=None):
    if not isinstance(data, dict):
        return ""
    if home is None:
        home = os.path.expanduser("~")
    parts = []
    model = format_model(data.get("model"))
    if model:
        parts.append(model)
    cwd = format_cwd(data, home)
    if cwd:
        parts.append(cwd)
    parts.append(format_mode(data))
    parts.extend(format_quota(data))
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
