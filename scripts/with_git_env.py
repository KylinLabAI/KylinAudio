#!/usr/bin/env python3
"""Run a command with a process-scoped non-interactive Git credential env."""
import os
import re
import subprocess
import sys


def non_interactive_git_env(env=None, allow_gui_cred=None):
    base = dict(os.environ if env is None else env)
    base["GIT_TERMINAL_PROMPT"] = "0"
    if allow_gui_cred is None:
        allow_gui_cred = base.get("KYLIN_ALLOW_GUI_CRED") == "1"
    if allow_gui_cred:
        try:
            count = int(base.get("GIT_CONFIG_COUNT", "0") or 0)
        except ValueError:
            count = 0
        kept = []
        for i in range(count):
            key = base.get("GIT_CONFIG_KEY_%d" % i)
            value = base.get("GIT_CONFIG_VALUE_%d" % i, "")
            if key == "credential.helper" and value == "":
                continue
            kept.append((key, value))
        for i in range(count):
            base.pop("GIT_CONFIG_KEY_%d" % i, None)
            base.pop("GIT_CONFIG_VALUE_%d" % i, None)
        for i, (key, value) in enumerate(kept):
            base["GIT_CONFIG_KEY_%d" % i] = key
            base["GIT_CONFIG_VALUE_%d" % i] = value
        base["GIT_CONFIG_COUNT"] = str(len(kept))
        return base
    try:
        n = int(base.get("GIT_CONFIG_COUNT", "0") or 0)
    except ValueError:
        n = 0
    base["GIT_CONFIG_KEY_%d" % n] = "credential.helper"
    base["GIT_CONFIG_VALUE_%d" % n] = ""
    base["GIT_CONFIG_COUNT"] = str(n + 1)
    return base


def redact_process_output(text, limit=400):
    """Remove URL credentials and secret-shaped values before logging a child."""
    value = str(text or "")
    value = re.sub(r"(https?://)[^/\s:@]+:[^@/\s]+@", r"\1***@", value)
    value = re.sub(
        r"(?i)([\"']?)([A-Z0-9_]*(?:AUTH(?:ORIZATION)?|TOKEN|PASSWORD|"
        r"SECRET|API_?KEY)[A-Z0-9_]*)\1(\s*[:=]\s*)([\"']?)"
        r"(?:(?:Bearer|Basic|token|oauth)\s+)?([^\s,;\"']+)\4",
        lambda match: "%s%s%s%s%s***%s" % (
            match.group(1), match.group(2), match.group(1),
            match.group(3), match.group(4), match.group(4)),
        value,
    )
    return value[-limit:]


def main():
    argv = sys.argv[1:]
    if not argv:
        sys.exit("usage: with_git_env.py <command> [args...]")
    sys.exit(subprocess.run(argv, check=False, env=non_interactive_git_env()).returncode)


if __name__ == "__main__":
    main()
