"""
BUILD subgraph helpers — shared utilities for all sub-nodes.
Refactored from build.py, seed_data.py, verify.py.
"""

import os
import re
import shlex
import subprocess
import yaml
from pathlib import Path
from typing import Optional

# Binary allowlist + shell-metacharacter grammar shared with the VERIFY
# acceptance-test runner (single source of truth for "what may reach a
# shell" in this package).
from .verify_acceptance import _ALLOWED_CHECK_BINARIES, _SHELL_META_RE


def _is_safe_relative_path(path: str) -> bool:
    """Return True if *path* is a clean, bounded relative path.

    Guards against LLM-captured garbage: absolute or home paths, Windows
    drive prefixes, control characters, ``..`` or ``.`` components,
    over-long components, and marker/backtick bleed from the ``=== FILE:``
    format (the D1 defect that produced on-disk ``path/to/`` garbage).
    """
    p = path.strip()
    if not p or p != path:
        # Empty, or padded with whitespace that was part of the capture.
        return False
    # Control characters anywhere (NUL, newline, CR, tab, VT, FF).
    if any(ord(c) < 0x20 for c in p):
        return False
    # Backslash: Windows absolute/drive paths are never valid here.
    if "\\" in p:
        return False
    if p.startswith(("/", "~")):
        return False
    # Windows drive prefix (C:\, C:).
    if len(p) >= 2 and p[0].isalpha() and p[1] == ":":
        return False
    # Marker / backtick bleed from the === FILE: ... === capture.
    if "===" in p or "`" in p:
        return False
    parts = p.split("/")
    if ".." in parts or "." in parts:
        return False
    if any(len(c) > 150 for c in parts):
        return False
    return True


# ── Build-command validation (LLM-output hardening) ──────────────
# Commands parsed out of LLM output (parse_llm_output COMMAND blocks and
# bash fences) are executed via ``run_command`` with shell=True. Without
# validation that is an RCE surface: a prompt-injected spec can emit
# ``=== COMMAND: ... ===`` blocks containing arbitrary shell. The same
# grammar as the VERIFY acceptance checks applies (binary allowlist + no
# shell metacharacters), plus ``&&``/``||`` chains, which are validated
# segment by segment. A rejected command is never executed.
_CHAIN_SPLIT_RE = re.compile(r"&&|\|\|")


def validate_build_command(cmd: str) -> tuple[bool, str]:
    """Return ``(True, "")`` when *cmd* is safe to hand to the shell.

    Returns ``(False, reason)`` when the command contains shell
    metacharacters, an unparseable quoting, an empty chain segment, or an
    argv[0] binary outside ``_ALLOWED_CHECK_BINARIES``.
    """
    if not cmd or not cmd.strip():
        return False, "rejected: empty command"
    for segment in _CHAIN_SPLIT_RE.split(cmd):
        segment = segment.strip()
        if not segment:
            return False, "rejected: empty chain segment"
        if _SHELL_META_RE.search(segment):
            return False, "rejected: shell metacharacters in command"
        try:
            argv = shlex.split(segment)
        except ValueError as e:
            return False, f"rejected: unparseable command ({e})"
        if not argv:
            return False, "rejected: empty command"
        base = argv[0].rsplit("/", 1)[-1]
        if base not in _ALLOWED_CHECK_BINARIES:
            return False, f"rejected: binary '{base}' not in allowlist"
    return True, ""


# Compose service names are interpolated into shell commands
# (``docker compose build/up/logs {_svc}``); only names that are safe
# shell tokens may be returned by resolve_app_service.
_SAFE_SERVICE_NAME_RE = re.compile(r"[A-Za-z0-9_-]+")


def parse_llm_output(
    text: str,
) -> tuple[list[tuple[str, str]], list[tuple[str, str]], dict]:
    """Parse LLM output for file content and shell commands."""
    files, commands = [], []
    total_code_blocks = len(re.findall(r"```", text)) // 2
    malformed_dropped = 0

    # Structured FILE blocks
    for m in re.finditer(
        r"===\s*FILE:\s*(.+?)\s*===\s*\n\s*```(\w+)?\s*\n(.*?)```",
        text,
        re.DOTALL,
    ):
        path, code = m.group(1).strip(), m.group(3).rstrip()
        if not (code and path):
            continue
        if not _is_safe_relative_path(path):
            malformed_dropped += 1
            continue
        files.append((path, code))

    # Structured COMMAND blocks
    for m in re.finditer(
        r"===\s*COMMAND:\s*(.+?)\s*===\s*\n\s*```(\w+)?\s*\n(.*?)```",
        text,
        re.DOTALL,
    ):
        desc, cmd = m.group(1).strip(), m.group(3).strip()
        if cmd:
            commands.append((desc, cmd))

    # Bare code blocks
    bare_blocks = 0
    for m in re.finditer(r"```(\w+)?\s*\n(.*?)```", text, re.DOTALL):
        lang, code = (m.group(1) or "").strip().lower(), m.group(2).rstrip()
        if m.start() in [
            fm.start() for fm in re.finditer(r"===\s*(?:FILE|COMMAND):", text)
        ]:
            continue
        bare_blocks += 1
        if lang in ("bash", "shell"):
            commands.append(("auto-detected", code))
        elif lang in (
            "python",
            "html",
            "jinja",
            "javascript",
            "css",
            "sql",
            "yaml",
            "json",
            "dockerfile",
        ):
            first_line = code.split("\n")[0].strip()
            if first_line.startswith("#") and "path:" in first_line.lower():
                inferred = first_line.split("path:")[1].strip()
                if "/" in inferred or "." in inferred:
                    if not _is_safe_relative_path(inferred):
                        malformed_dropped += 1
                        continue
                    files.append((inferred, code))
                    continue

    return (
        files,
        commands,
        {
            "markers_found": len(files) + len(commands),
            "bare_blocks": bare_blocks,
            "total_code_blocks": total_code_blocks,
            "malformed_dropped": malformed_dropped,
        },
    )


def write_files_to_project(
    files: list[tuple[str, str]], project_path: str
) -> tuple[list[str], list[str]]:
    """Write parsed files to disk.

    Returns ``(written, rejected)`` where ``rejected`` lists paths that
    failed safety checks so the caller can record them in
    ``state["errors"]`` instead of silently skipping.

    Safety: captured paths are first validated by :func:`_is_safe_relative_path`
    (D1b defense-in-depth), then resolved via realpath before the escape check
    so symlink chains are caught.
    """
    written, rejected = [], []
    proj = os.path.realpath(project_path)
    for path, content in files:
        if not _is_safe_relative_path(path):
            rejected.append(path)
            continue
        # Resolve realpath BEFORE the escape check so symlink chains are caught
        target = os.path.realpath(os.path.join(proj, path))
        if not target.startswith(proj + os.sep) and target != proj:
            rejected.append(path)
            continue
        parent = os.path.dirname(target)
        if parent:  # Guard: dirname("") returns "" which makedirs("") silently fails
            os.makedirs(parent, exist_ok=True)
        with open(target, "w") as f:
            f.write(content)
        written.append(path)
    return written, rejected


def run_command(
    cmd: str, timeout: int = 180, workdir: Optional[str] = None
) -> tuple[int, str, str]:
    """Run a shell command. Returns (exit_code, stdout, stderr)."""
    try:
        result = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=workdir,
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return -1, "", f"Command timed out after {timeout}s: {cmd}"
    except Exception as e:
        return -1, "", f"Execution error: {e}"


def docker_daemon_available(timeout: int = 5) -> bool:
    """Return True if a Docker daemon is reachable in this environment.

    The local BUILD subgraph's UNIT_TEST/INT_TEST gates run
    ``docker compose build`` / ``docker compose up``. In sandboxed
    environments (e.g. the loop-orchestrator container without a mounted
    Docker socket) the ``docker`` CLI is present but no daemon is reachable,
    so every Docker command fails with "cannot connect to the Docker
    daemon". When that is the *only* reason a build/container step fails,
    the caller should degrade gracefully (treat the step as "not verified",
    advisory) rather than a hard BUILD failure — the VERIFY gate owns the
    pass/fail verdict.

    Detection: the Docker socket must exist AND a trivial ``docker``
    probe must connect. A missing socket or a daemon connection error
    both mean "not available".
    """
    # Honor an explicit DOCKER_HOST (tcp://, unix://, ...) when set.
    docker_host = os.environ.get("DOCKER_HOST", "")
    socket_candidates = [docker_host] if docker_host else []
    if not socket_candidates:
        socket_candidates = [
            "/var/run/docker.sock",
            os.path.expanduser("~/.docker/run/docker.sock"),
        ]
        # Pick the first that exists; if none exists the daemon is not
        # reachable via the standard local socket.
        socket_candidates = [c for c in socket_candidates if os.path.exists(c)]
        if not socket_candidates:
            return False

    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        return False
    except Exception:
        return False


def find_docker_project(project_path: str) -> str:
    """Find directory containing docker-compose.yml."""
    from config.loader import config as _cfg

    output_subdir = _cfg.paths.output_subdir
    for candidate in [project_path, os.path.join(project_path, output_subdir)]:
        for pattern in [
            "docker-compose.yml",
            "docker-compose.yaml",
            "compose.yml",
            "compose.yaml",
        ]:
            if os.path.exists(os.path.join(candidate, pattern)):
                return candidate
    return project_path


def resolve_app_service(docker_proj: str) -> str:
    """Discover the app/primary service name from the project's docker-compose file.

    Looks for the service that has `build: .` or `build:` (i.e. the service built
    from the project source).  Falls back to common names: ``app``, ``api``, ``web``.
    """
    for pattern in [
        "docker-compose.yml",
        "docker-compose.yaml",
        "compose.yml",
        "compose.yaml",
    ]:
        compose_path = os.path.join(docker_proj, pattern)
        if os.path.exists(compose_path):
            try:
                with open(compose_path) as f:
                    dc = yaml.safe_load(f) or {}
                # Service names from a generated compose file are
                # interpolated into shell commands downstream — keep only
                # names that are safe shell tokens.
                services = {
                    k: v
                    for k, v in (dc.get("services") or {}).items()
                    if isinstance(k, str) and _SAFE_SERVICE_NAME_RE.fullmatch(k)
                }
                # Priority 1: service with build: . or build: ./
                for svc_name, svc_conf in services.items():
                    if isinstance(svc_conf, dict):
                        build_val = svc_conf.get("build", "")
                        if build_val in (".", "./", "", None) or (
                            isinstance(build_val, str) and build_val.startswith(".")
                        ):
                            return svc_name
                # Priority 2: service with a 'ports' mapping that includes common app ports
                for svc_name, svc_conf in services.items():
                    if isinstance(svc_conf, dict) and svc_conf.get("ports"):
                        return svc_name
                # Priority 3: first non-db/non-infra service
                skip = {
                    "db",
                    "database",
                    "redis",
                    "nginx",
                    "postgres",
                    "mongodb",
                    "mysql",
                }
                for svc_name in services:
                    if svc_name not in skip:
                        return svc_name
            except Exception:
                pass
    return "app"  # default fallback


def parse_tasks_to_backlog(tasks_text: str, spec_text: str = "") -> list[dict]:
    """Parse task list into backlog items."""
    items, task_num = [], 0
    for line in tasks_text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("- [") or re.match(r"^\d+\.", stripped):
            task_num += 1
            desc = re.sub(r"^-\s*\[\s*\]\s*", "", stripped)
            desc = re.sub(r"^\d+\.\s*", "", desc)
            items.append(
                {"id": task_num, "description": desc.strip(), "status": "pending"}
            )
    if not items:
        # Robustness (2026-10-12 glo-digital-transform run): a vague
        # "Implement feature" placeholder causes the local LLM to hallucinate
        # an agent-tool preamble instead of === FILE: === blocks. Derive
        # concrete backlog lines from the spec instead.
        spec_lines = [
            ln.strip()
            for ln in spec_text.splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        if spec_lines:
            for i, ln in enumerate(spec_lines[:5], start=1):
                items.append({"id": i, "description": ln[:100], "status": "pending"})
        else:
            items.append(
                {"id": 1, "description": "Implement feature", "status": "pending"}
            )
    return items


def generate_backlog_md(items: list[dict], project_folder: str) -> str:
    """Generate backlog.md markdown."""
    lines = ["# Implementation Backlog", "", f"Project: {project_folder}", ""]
    lines.append("| ID | Description | Status |")
    lines.append("|----|-------------|--------|")
    for item in items:
        lines.append(
            f"| {item['id']} | {item['description'][:60]} | {item['status']} |"
        )
    lines.extend(["", "---", "*Generated by Loop Engineering BUILD phase*"])
    return "\n".join(lines)


def extract_data_models(docker_proj: str) -> list[dict]:
    """Extract data models from project code."""
    models: list[dict] = []
    p = Path(docker_proj) / "app" / "models"
    if not p.exists():
        return models
    for pyfile in p.glob("*.py"):
        if pyfile.name.startswith("_"):
            continue
        text = pyfile.read_text(errors="replace")
        for match in re.finditer(
            r"class\s+(\w+)\s*\([^)]*(?:Base|Model|DeclarativeBase)[^)]*\)",
            text,
        ):
            model_name = match.group(1)
            fields = re.findall(
                rf"(?:class\s+{model_name}\s*\([^)]*\)[^:]*:|class\s+{model_name}.*?)(.*?)(\n\nclass|\Z)",
                text,
                re.DOTALL,
            )
            field_list = []
            for _, block in fields:
                for fname, ftype in re.findall(r"(\w+)\s*:\s*(\w+)", block):
                    field_list.append({"name": fname, "type": ftype})
            models.append(
                {
                    "name": model_name,
                    "file": str(pyfile.relative_to(Path(docker_proj))),
                    "fields": field_list,
                }
            )
    return models


def extract_api_specs(docker_proj: str) -> list[dict]:
    """Extract API specs from route files."""
    specs = []
    p = Path(docker_proj)
    for router_dir in [p / "app" / "api", p / "app" / "routers"]:
        if not router_dir.exists():
            continue
        for pyfile in router_dir.glob("*.py"):
            if pyfile.name.startswith("_"):
                continue
            for method, path in re.findall(
                r'@\w+\.(get|post|put|delete|patch)\s*\(\s*["\']([^"\']+)["\']',
                pyfile.read_text(errors="replace"),
            ):
                specs.append(
                    {
                        "method": method.upper(),
                        "path": path,
                        "file": str(pyfile.relative_to(p)),
                    }
                )
    return specs
