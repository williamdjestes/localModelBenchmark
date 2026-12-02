#!/usr/bin/env python3
"""Run tool-driven local coding-context benchmarks against LM Studio."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
TASK_FILE = ROOT / "benchmarks" / "tasks.json"
WORKSPACE_ROOT = ROOT / "benchmark_workspaces"
RESULT_ROOT = ROOT / "benchmark_results"
DEFAULT_API_BASE = os.environ.get("LMSTUDIO_API_BASE", "http://localhost:1234/v1").rstrip("/")
DEFAULT_SHARED_CONTEXT_LENGTH = 32_768
DEFAULT_SOURCES = {
    "stellarLasers": ROOT.parent / "stellarLasers",
    "quantumFirmware": ROOT.parent / "QuantumFirmware",
    "openrepairhub": ROOT.parent / "openrepairhub",
}

SKIP_DIRS = {
    ".git",
    ".next",
    ".venv",
    "node_modules",
    "target",
    "dist",
    "__pycache__",
    ".pytest_cache",
}
SKIP_FILES = {
    ".env",
    ".env.local",
    ".env.production",
    "repairs.db",
    "Database.parts.sqlite",
}
BLOCKED_PARTS = {".git", ".env", ".env.local", ".env.production"}
BLOCKED_SUFFIXES = {
    ".db",
    ".sqlite",
    ".sqlite3",
    ".key",
    ".pem",
    ".p12",
    ".pfx",
}
SAFE_COMMANDS = (
    "git status",
    "git diff",
    "git log",
    "npm test",
    "npm run test",
    "npm run build",
    "node --test",
    "mvn test",
    "gradle test",
    "make",
    "python -m pytest",
    "python -m unittest",
)


def build_repository_context(root: Path, max_chars: int = 60_000) -> str:
    """Build a bounded text-only context from a disposable repository copy."""
    sections: list[str] = []
    total = 0
    for path in iter_files(root):
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:4096]:
            continue
        text = data.decode("utf-8", errors="replace")
        if not text.strip():
            continue
        relative = str(path.relative_to(root)).replace(os.sep, "/")
        section = f"--- {relative} ---\n{text[:8_000]}\n"
        if total + len(section) > max_chars:
            remaining = max_chars - total
            if remaining > 200:
                sections.append(section[:remaining])
            break
        sections.append(section)
        total += len(section)
    return "\n".join(sections)


def speed_test_cases(repository_context: str | None = None, repository_label: str = "local repo") -> list[dict[str, Any]]:
    """Return deterministic prompts whose context grows without testing quality."""
    def context(records: int) -> str:
        return "\n".join(
            f"record-{index:03d}: component=module_{index % 11}; state=ready; checksum={index * 7919 % 100000:05d}; note=synthetic benchmark context"
            for index in range(records)
        )

    cases = [
        {
            "id": "medium",
            "label": "Medium context",
            "prompt": "Read the synthetic context below, then respond with exactly 64 space-separated copies of the token SPEED. Do not explain.\n\n" + context(40),
            "context_chars": len(context(40)),
        },
        {
            "id": "long",
            "label": "Long context",
            "prompt": "Read the synthetic context below, then respond with exactly 64 space-separated copies of the token SPEED. Do not explain.\n\n" + context(160),
            "context_chars": len(context(160)),
        },
    ]
    if repository_context:
        cases.append({
            "id": "repository",
            "label": f"Repository context ({repository_label})",
            "prompt": "Read the repository context below, then respond with exactly 64 space-separated copies of the token SPEED. Do not explain.\n\n" + repository_context,
            "context_chars": len(repository_context),
        })
    return cases


class BenchmarkError(RuntimeError):
    pass


def load_tasks() -> list[dict[str, Any]]:
    with TASK_FILE.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def should_skip(name: str, is_dir: bool = False) -> bool:
    if is_dir:
        return name in SKIP_DIRS
    lower_name = name.lower()
    return (
        name in SKIP_FILES
        or lower_name.startswith(".env")
        or lower_name.endswith((".db", ".sqlite", ".sqlite3", ".hex", ".jar", ".zip"))
    )


def copy_repo(source: Path, destination: Path) -> None:
    source = source.resolve()
    if not source.is_dir():
        raise BenchmarkError(f"Source repository does not exist: {source}")
    if destination.exists():
        shutil.rmtree(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    def ignore(path: str, names: list[str]) -> set[str]:
        ignored: set[str] = set()
        for name in names:
            full = Path(path) / name
            if should_skip(name, full.is_dir()):
                ignored.add(name)
        return ignored

    shutil.copytree(source, destination, ignore=ignore)


def prepare_repositories(sources: dict[str, Path], names: list[str] | None = None) -> None:
    selected = names or list(sources)
    for name in selected:
        if name not in sources:
            raise BenchmarkError(f"Unknown repository: {name}")
        destination = WORKSPACE_ROOT / name
        print(f"Copying {name}: {sources[name]} -> {destination}")
        copy_repo(sources[name], destination)


def parse_source_overrides(values: list[str]) -> dict[str, Path]:
    sources = dict(DEFAULT_SOURCES)
    for value in values:
        if "=" not in value:
            raise BenchmarkError("--source must be NAME=PATH")
        name, raw_path = value.split("=", 1)
        sources[name] = Path(raw_path).expanduser().resolve()
    return sources


def relative_path(root: Path, raw_path: str) -> Path:
    candidate = Path(raw_path)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise BenchmarkError("Path must be relative to the benchmark workspace")
    resolved_root = root.resolve()
    resolved = (root / candidate).resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise BenchmarkError("Path escapes the benchmark workspace")
    if any(part in BLOCKED_PARTS for part in candidate.parts):
        raise BenchmarkError("Access to secrets and git metadata is blocked")
    if candidate.suffix.lower() in BLOCKED_SUFFIXES:
        raise BenchmarkError("Access to secret/database files is blocked")
    return candidate


def iter_files(root: Path):
    if not root.exists():
        return
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if not should_skip(name, True))
        for name in sorted(files):
            if not should_skip(name):
                yield Path(current) / name


def tree_listing(root: Path, raw_path: str, depth: int) -> list[str]:
    base = root / relative_path(root, raw_path)
    if not base.exists():
        raise BenchmarkError(f"Path does not exist: {raw_path}")
    if base.is_file():
        return [raw_path]
    results: list[str] = []
    base_depth = len(base.parts)
    for current, dirs, files in os.walk(base):
        dirs[:] = sorted(name for name in dirs if not should_skip(name, True))
        current_path = Path(current)
        if len(current_path.parts) - base_depth >= max(0, depth):
            dirs[:] = []
        for name in sorted(dirs):
            results.append(str((current_path / name).relative_to(root)).replace(os.sep, "/") + "/")
        for name in sorted(files):
            if not should_skip(name):
                results.append(str((current_path / name).relative_to(root)).replace(os.sep, "/"))
        if len(results) >= 500:
            break
    return results[:500]


def read_workspace_file(root: Path, raw_path: str, max_chars: int = 12000) -> str:
    path = root / relative_path(root, raw_path)
    if not path.is_file():
        raise BenchmarkError(f"File does not exist: {raw_path}")
    data = path.read_bytes()
    if b"\x00" in data[:4096]:
        raise BenchmarkError("Binary files are not readable through the benchmark tool")
    text = data.decode("utf-8", errors="replace")
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n[truncated at {max_chars} characters]"
    return text


def write_workspace_file(root: Path, raw_path: str, content: str) -> str:
    path = root / relative_path(root, raw_path)
    if path.suffix.lower() in BLOCKED_SUFFIXES:
        raise BenchmarkError("Writing secret/database files is blocked")
    if len(content) > 100_000:
        raise BenchmarkError("A single model write is limited to 100000 characters")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    return str(path.relative_to(root)).replace(os.sep, "/")


def run_workspace_command(root: Path, command: str) -> dict[str, Any]:
    normalized = command.strip().lower()
    if len(command) > 240 or any(char in command for char in "&|;><`$\n\r"):
        raise BenchmarkError("Command contains unsupported shell syntax")
    if not any(normalized == allowed or normalized.startswith(allowed + " ") for allowed in SAFE_COMMANDS):
        raise BenchmarkError("Command is not on the benchmark allowlist")
    completed = subprocess.run(
        command,
        cwd=root,
        shell=True,
        capture_output=True,
        text=True,
        timeout=120,
        errors="replace",
    )
    return {
        "command": command,
        "returncode": completed.returncode,
        "stdout": completed.stdout[-12000:],
        "stderr": completed.stderr[-12000:],
    }


def snapshot(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in iter_files(root):
        relative = str(path.relative_to(root)).replace(os.sep, "/")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        result[relative] = digest.hexdigest()
    return result


def extract_json(text: str) -> dict[str, Any] | None:
    candidates = [text]
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        candidates.insert(0, fenced.group(1))
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


class LMStudioClient:
    def __init__(self, base_url: str, model: str, max_tokens: int, timeout: int = 180):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.max_tokens = max_tokens
        self.timeout = timeout

    @property
    def native_base_url(self) -> str:
        if self.base_url.endswith("/v1"):
            return self.base_url[:-3] + "/api/v1"
        return self.base_url + "/api/v1"

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        request = Request(
            self.base_url + "/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise BenchmarkError(f"LM Studio HTTP {error.code}: {detail[:500]}") from error
        except URLError as error:
            raise BenchmarkError(f"Could not reach LM Studio at {self.base_url}: {error.reason}") from error

    def _stream_request(self, payload: dict[str, Any], on_delta: Callable[[str], None]) -> tuple[str, dict[str, Any]]:
        body = json.dumps(payload).encode("utf-8")
        request = Request(
            self.base_url + "/chat/completions",
            data=body,
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            method="POST",
        )
        parts: list[str] = []
        usage: dict[str, Any] = {}
        try:
            with urlopen(request, timeout=self.timeout) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    for choice in chunk.get("choices", []):
                        delta = choice.get("delta") or {}
                        text = delta.get("content") or delta.get("reasoning_content") or ""
                        if text:
                            parts.append(text)
                            on_delta(text)
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise BenchmarkError(f"LM Studio streaming HTTP {error.code}: {detail[:500]}") from error
        except URLError as error:
            raise BenchmarkError(f"Could not reach LM Studio streaming API at {self.base_url}: {error.reason}") from error
        return "".join(parts), usage

    def _native_request(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        request = Request(
            self.native_base_url + path,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise BenchmarkError(f"LM Studio native API HTTP {error.code}: {detail[:500]}") from error
        except URLError as error:
            raise BenchmarkError(f"Could not reach LM Studio native API at {self.native_base_url}: {error.reason}") from error

    def _native_stream_request(self, payload: dict[str, Any], on_delta: Callable[[str], None]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        request = Request(
            self.native_base_url + "/chat",
            data=body,
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            method="POST",
        )
        result: dict[str, Any] = {}
        event_name = ""
        try:
            with urlopen(request, timeout=self.timeout) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if line.startswith("event:"):
                        event_name = line[6:].strip()
                        continue
                    if not line.startswith("data:"):
                        continue
                    try:
                        data = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    event_type = data.get("type", event_name)
                    if event_type == "error":
                        error = data.get("error") or {}
                        raise BenchmarkError(error.get("message", "LM Studio native stream error"))
                    if event_type in {"message.delta", "reasoning.delta"} and data.get("content"):
                        on_delta(data["content"])
                    if event_type == "chat.end":
                        result = data.get("result") or {}
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise BenchmarkError(f"LM Studio native streaming HTTP {error.code}: {detail[:500]}") from error
        except URLError as error:
            raise BenchmarkError(f"Could not reach LM Studio native streaming API at {self.native_base_url}: {error.reason}") from error
        return result

    def native_models(self) -> list[dict[str, Any]]:
        request = Request(self.native_base_url + "/models", method="GET")
        try:
            with urlopen(request, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, json.JSONDecodeError) as error:
            raise BenchmarkError(f"Could not list LM Studio native model metadata: {error}") from error
        return [model for model in data.get("models", []) if model.get("type") == "llm"]

    def shared_context_length(self, model_ids: list[str]) -> tuple[int, dict[str, Any]]:
        """Choose one safe context length that every selected model can support."""
        try:
            metadata = self.native_models()
        except BenchmarkError as error:
            return DEFAULT_SHARED_CONTEXT_LENGTH, {"source": "fallback", "reason": str(error), "limits": {}}
        selected: dict[str, int] = {}
        for model in metadata:
            identifiers = {model.get("key"), model.get("selected_variant")}
            identifiers.update(instance.get("id") for instance in model.get("loaded_instances", []))
            if not identifiers.intersection(model_ids):
                continue
            maximum = model.get("max_context_length")
            if isinstance(maximum, (int, float)) and maximum > 0:
                selected[next(identifier for identifier in identifiers if identifier in model_ids)] = int(maximum)
        limits = list(selected.values())
        shared = min([DEFAULT_SHARED_CONTEXT_LENGTH, *limits]) if limits else DEFAULT_SHARED_CONTEXT_LENGTH
        return max(1024, shared), {"source": "native_metadata" if limits else "fallback", "limits": selected}

    def complete(self, messages: list[dict[str, str]], structured: bool = True, on_delta: Callable[[str], None] | None = None) -> tuple[str, dict[str, Any]]:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": self.max_tokens,
            "stream": on_delta is not None,
        }
        if structured:
            payload["response_format"] = {"type": "json_object"}
        try:
            if on_delta is not None:
                return self._stream_request(payload, on_delta)
            response = self._request(payload)
        except BenchmarkError as error:
            if not structured or "response_format" not in str(error):
                raise
            payload.pop("response_format")
            if on_delta is not None:
                return self._stream_request(payload, on_delta)
            response = self._request(payload)
        choices = response.get("choices") or []
        if not choices:
            raise BenchmarkError(f"LM Studio returned no choices: {json.dumps(response)[:500]}")
        message = choices[0].get("message") or {}
        return message.get("content", ""), response.get("usage", {})

    def native_complete(self, messages: list[dict[str, str]], context_length: int, on_delta: Callable[[str], None] | None = None) -> tuple[str, dict[str, Any]]:
        system_messages = [message["content"] for message in messages if message.get("role") == "system"]
        user_messages = [message["content"] for message in messages if message.get("role") != "system"]
        payload = {
            "model": self.model,
            "system_prompt": "\n\n".join(system_messages),
            "input": "\n\n".join(user_messages),
            "temperature": 0.1,
            "max_output_tokens": self.max_tokens,
            "context_length": context_length,
            "stream": on_delta is not None,
            "store": False,
        }
        response = self._native_stream_request(payload, on_delta) if on_delta is not None else self._native_request("/chat", payload)
        content = ""
        for item in response.get("output", []):
            if item.get("type") == "message":
                value = item.get("content", "")
                content = value if isinstance(value, str) else json.dumps(value)
                break
        stats = response.get("stats") or {}
        usage: dict[str, Any] = {
            "prompt_tokens": stats.get("input_tokens", 0),
            "completion_tokens": stats.get("total_output_tokens", 0),
            "native_tokens_per_second": stats.get("tokens_per_second"),
            "time_to_first_token_seconds": stats.get("time_to_first_token_seconds"),
            "model_load_time_seconds": stats.get("model_load_time_seconds", 0),
        }
        if usage["time_to_first_token_seconds"] is not None:
            processing_seconds = max(
                float(usage["time_to_first_token_seconds"]) - float(usage["model_load_time_seconds"] or 0),
                0.001,
            )
            usage["prompt_processing_seconds"] = processing_seconds
            usage["prompt_tokens_per_second"] = round(usage["prompt_tokens"] / processing_seconds, 2)
        return content, usage

    def models(self) -> list[str]:
        request = Request(self.base_url + "/models", method="GET")
        try:
            with urlopen(request, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, json.JSONDecodeError) as error:
            raise BenchmarkError(f"Could not list LM Studio models: {error}") from error
        return [item["id"] for item in data.get("data", []) if item.get("id")]


def task_prompt(task: dict[str, Any], workspace: Path) -> str:
    manifest = tree_listing(workspace, ".", 3)
    return (
        f"Repository workspace: {workspace.name}\n"
        "You are completing a controlled benchmark task in a disposable copy.\n\n"
        f"TASK:\n{task['prompt']}\n\n"
        "AVAILABLE TOOLS (return exactly one JSON action per response):\n"
        '{"action":"list_tree","path":".","depth":2}\n'
        '{"action":"read_file","path":"relative/file","max_chars":12000}\n'
        '{"action":"write_file","path":"benchmark_artifacts/assessment.json","content":"..."}\n'
        '{"action":"run_command","command":"npm test"}\n'
        '{"action":"finish","summary":"...","confidence":0.0,"evidence":["path: fact"]}\n\n'
        "Use paths relative to the workspace. Do not access .git, environment files, databases, or binaries. "
        "Do not invent facts: read the smallest relevant files and cite them in the artifact. "
        "Do not finish until the requested artifact exists and is valid.\n\n"
        "Initial repository manifest (directories ending in /):\n"
        + "\n".join(manifest)
    )


def execute_tool(workspace: Path, request: dict[str, Any]) -> dict[str, Any]:
    action = request.get("action")
    if action == "list_tree":
        return {"ok": True, "files": tree_listing(workspace, request.get("path", "."), int(request.get("depth", 2)))}
    if action == "read_file":
        return {"ok": True, "path": request["path"], "content": read_workspace_file(workspace, request["path"], int(request.get("max_chars", 12000)))}
    if action == "write_file":
        path = write_workspace_file(workspace, request["path"], request.get("content", ""))
        return {"ok": True, "written": path}
    if action == "run_command":
        return {"ok": True, **run_workspace_command(workspace, request["command"])}
    raise BenchmarkError("Unknown action. Use list_tree, read_file, write_file, run_command, or finish.")


def check_task(task: dict[str, Any], workspace: Path) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    for check in task.get("checks", []):
        path = workspace / relative_path(workspace, check["path"])
        exists = path.is_file()
        text = path.read_text(encoding="utf-8", errors="replace") if exists else ""
        missing = [term for term in check.get("contains", []) if term.casefold() not in text.casefold()]
        invalid_json = False
        missing_fields: list[str] = []
        if exists and check.get("json_fields"):
            try:
                parsed = json.loads(text)
                if not isinstance(parsed, dict):
                    invalid_json = True
                else:
                    missing_fields = [field for field in check["json_fields"] if field not in parsed]
            except json.JSONDecodeError:
                invalid_json = True
        checks.append({
            "path": check["path"],
            "exists": exists,
            "missing_terms": missing,
            "missing_fields": missing_fields,
            "invalid_json": invalid_json,
            "passed": exists and not missing and not missing_fields and not invalid_json,
        })
    return {"passed": all(item["passed"] for item in checks), "checks": checks}


def run_task(
    client: LMStudioClient,
    task: dict[str, Any],
    workspace: Path,
    max_turns: int,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    on_delta: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    before = snapshot(workspace)
    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": (
                "You are a careful software engineer. Follow the benchmark protocol exactly. "
                "Return only one JSON object per turn; never wrap it in prose. "
                "Use tools to inspect evidence before writing conclusions."
            ),
        },
        {"role": "user", "content": task_prompt(task, workspace)},
    ]
    started = time.perf_counter()
    started_at = datetime.now(timezone.utc).isoformat()
    turns: list[dict[str, Any]] = []
    final: dict[str, Any] | None = None
    total_usage: dict[str, int] = {}
    error: str | None = None

    for turn_number in range(1, max_turns + 1):
        try:
            delta_seen = False

            def receive_delta(delta: str) -> None:
                nonlocal delta_seen
                delta_seen = True
                if on_delta:
                    on_delta(delta)

            content, usage = client.complete(messages, on_delta=receive_delta if on_delta else None)
            for key, value in usage.items():
                if isinstance(value, int):
                    total_usage[key] = total_usage.get(key, 0) + value
            parsed = extract_json(content)
            turns.append({"turn": turn_number, "response": content, "parsed": parsed})
            if on_event:
                on_event({"type": "turn", "turn": turn_number, "action": parsed.get("action") if parsed else None, "content": content, "usage": usage, "streamed": delta_seen})
            if parsed is None:
                messages.extend([
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": '{"ok":false,"error":"Response was not valid JSON. Return one JSON action object."}'},
                ])
                continue
            if parsed.get("action") == "finish":
                final = parsed
                break
            messages.append({"role": "assistant", "content": content})
            try:
                result = execute_tool(workspace, parsed)
            except (BenchmarkError, KeyError, TypeError, ValueError) as tool_error:
                result = {"ok": False, "error": str(tool_error)}
            messages.append({"role": "user", "content": json.dumps(result)})
        except BenchmarkError as run_error:
            error = str(run_error)
            break

    after = snapshot(workspace)
    finished_at = datetime.now(timezone.utc).isoformat()
    elapsed_seconds = time.perf_counter() - started
    reported_completion_tokens = total_usage.get("completion_tokens", 0)
    estimated_completion_tokens = sum(max(1, round(len(turn["response"]) / 4)) for turn in turns)
    completion_tokens = reported_completion_tokens or estimated_completion_tokens
    changed = sorted(path for path in set(before) | set(after) if before.get(path) != after.get(path))
    return {
        "task_id": task["id"],
        "repo": task["repo"],
        "model": client.model,
        "started_at": started_at,
        "finished_at": finished_at,
        "elapsed_seconds": round(elapsed_seconds, 3),
        "turns_used": len(turns),
        "max_turns": max_turns,
        "usage": total_usage,
        "speed": {
            "completion_tokens": completion_tokens,
            "token_source": "reported" if reported_completion_tokens else "estimated",
            "completion_tokens_per_second": round(completion_tokens / elapsed_seconds, 2) if elapsed_seconds else 0,
        },
        "finished": final is not None,
        "final": final,
        "error": error,
        "changed_files": changed,
        "rubric": check_task(task, workspace),
        "turns": turns,
    }


def run_speed_test(
    client: LMStudioClient,
    repository_context: str | None = None,
    repository_label: str = "local repo",
    context_length: int | None = None,
    case_ids: list[str] | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Measure completion latency and token rate without judging the response."""
    tests: list[dict[str, Any]] = []
    selected_cases = set(case_ids) if case_ids else None
    use_native = context_length is not None
    native_fallback_reason: str | None = None
    warmup_started = time.perf_counter()
    warmup_messages = [
        {"role": "system", "content": "Warm up the local inference server. Reply with WARM."},
        {"role": "user", "content": "Reply with WARM and nothing else."},
    ]
    if use_native:
        try:
            client.native_complete(warmup_messages, context_length or DEFAULT_SHARED_CONTEXT_LENGTH)
        except BenchmarkError as error:
            use_native = False
            native_fallback_reason = str(error)
            client.complete(warmup_messages, structured=False)
    else:
        client.complete(warmup_messages, structured=False)
    warmup_elapsed_seconds = time.perf_counter() - warmup_started
    for case in speed_test_cases(repository_context, repository_label):
        if selected_cases is not None and case["id"] not in selected_cases:
            continue
        request_prompt = case["prompt"]
        context_retry_count = 0
        while True:
            started = time.perf_counter()
            started_at = datetime.now(timezone.utc).isoformat()
            messages = [
                {"role": "system", "content": "You are a latency test endpoint. Follow the output-length instruction exactly."},
                {"role": "user", "content": request_prompt},
            ]
            delta_callback = None
            delta_seen = False
            if on_event:
                def receive_speed_delta(delta: str, case_id: str = case["id"]) -> None:
                    nonlocal delta_seen
                    delta_seen = True
                    on_event({"type": "speed_delta", "test_id": case_id, "content": delta})

                delta_callback = receive_speed_delta
            try:
                if use_native:
                    content, usage = client.native_complete(messages, context_length or DEFAULT_SHARED_CONTEXT_LENGTH, on_delta=delta_callback)
                else:
                    content, usage = client.complete(messages, structured=False, on_delta=delta_callback)
                break
            except BenchmarkError as error:
                error_text = str(error).casefold()
                can_trim = case["id"] == "repository" and use_native and context_retry_count < 3 and "context" in error_text and ("exceeds" in error_text or "available" in error_text)
                if not can_trim:
                    raise
                context_retry_count += 1
                request_prompt = request_prompt[: int(len(request_prompt) * 0.72)] + "\n[repository context trimmed to fit the requested context length]"
        elapsed_seconds = time.perf_counter() - started
        finished_at = datetime.now(timezone.utc).isoformat()
        reported_completion_tokens = usage.get("completion_tokens", 0)
        completion_tokens = reported_completion_tokens or max(1, round(len(content) / 4))
        prompt_tokens = usage.get("prompt_tokens", 0) or max(1, round((len(request_prompt) + 80) / 4))
        generation_tokens_per_second = usage.get("native_tokens_per_second") or (completion_tokens / elapsed_seconds if elapsed_seconds else 0)
        result = {
            "id": case["id"],
            "label": case["label"],
            "context_chars": len(request_prompt) if case["id"] == "repository" else case["context_chars"],
            "context_tokens_estimate": max(1, round((len(request_prompt) if case["id"] == "repository" else case["context_chars"]) / 4)),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "token_source": "reported" if reported_completion_tokens else "estimated",
            "elapsed_seconds": round(elapsed_seconds, 3),
            "prompt_processing_seconds": usage.get("prompt_processing_seconds"),
            "prompt_tokens_per_second": usage.get("prompt_tokens_per_second"),
            "generation_tokens_per_second": round(float(generation_tokens_per_second), 2),
            "completion_tokens_per_second": round(float(generation_tokens_per_second), 2),
            "context_length_requested": context_length,
            "context_override_applied": use_native,
            "context_retry_count": context_retry_count,
            "streamed": delta_seen,
            "started_at": started_at,
            "finished_at": finished_at,
            "response_chars": len(content),
        }
        tests.append(result)
        if on_event:
            on_event({"type": "speed", "test": result, "content": content, "usage": usage, "streamed": delta_seen})
    return {
        "model": client.model,
        "warmup_elapsed_seconds": round(warmup_elapsed_seconds, 3),
        "warmup_used_native": context_length is not None and native_fallback_reason is None,
        "context_length_requested": context_length,
        "context_override_applied": use_native,
        "native_fallback_reason": native_fallback_reason,
        "tests": tests,
    }


def save_speed_results(api_base: str, results: list[dict[str, Any]]) -> Path:
    RESULT_ROOT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = RESULT_ROOT / f"speed_{stamp}.json"
    output.write_text(json.dumps({"api_base": api_base, "speed_tests": results}, indent=2), encoding="utf-8")
    return output


def save_results(api_base: str, results: list[dict[str, Any]]) -> Path:
    RESULT_ROOT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = RESULT_ROOT / f"benchmark_{stamp}.json"
    output.write_text(json.dumps({"api_base": api_base, "results": results}, indent=2), encoding="utf-8")
    return output


def cmd_models(args: argparse.Namespace) -> int:
    client = LMStudioClient(args.api_base, "unused", 1)
    for model in client.models():
        print(model)
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    sources = parse_source_overrides(args.source)
    prepare_repositories(sources, args.repo)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    tasks = load_tasks()
    selected_ids = set(args.task or [task["id"] for task in tasks])
    selected_tasks = [task for task in tasks if task["id"] in selected_ids]
    unknown = selected_ids - {task["id"] for task in tasks}
    if unknown:
        raise BenchmarkError(f"Unknown task(s): {', '.join(sorted(unknown))}")
    sources = parse_source_overrides(args.source)
    models = args.model or [os.environ.get("LMSTUDIO_MODEL", "")]
    if not models or not models[0]:
        models = LMStudioClient(args.api_base, "unused", 1).models()[:1]
    if not models:
        raise BenchmarkError("No model supplied and LM Studio reported no models")

    all_results: list[dict[str, Any]] = []
    for model in models:
        client = LMStudioClient(args.api_base, model, args.max_tokens)
        for task in selected_tasks:
            if task["repo"] not in sources:
                raise BenchmarkError(f"No source configured for {task['repo']}")
            prepare_repositories(sources, [task["repo"]])
            workspace = WORKSPACE_ROOT / task["repo"]
            print(f"Running {task['id']} with {model}")
            result = run_task(client, task, workspace, args.max_turns)
            all_results.append(result)
            print(f"  rubric={'PASS' if result['rubric']['passed'] else 'FAIL'} turns={result['turns_used']} time={result['elapsed_seconds']}s")
    output = save_results(args.api_base, all_results)
    print(f"Results: {output}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base", default=DEFAULT_API_BASE, help="LM Studio OpenAI-compatible base URL")
    subparsers = parser.add_subparsers(dest="command", required=True)

    models = subparsers.add_parser("models", help="List model IDs visible to LM Studio")
    models.set_defaults(function=cmd_models)

    prepare = subparsers.add_parser("prepare", help="Create disposable copies of the configured repositories")
    prepare.add_argument("--repo", action="append", choices=list(DEFAULT_SOURCES), help="Only prepare this repository; repeatable")
    prepare.add_argument("--source", action="append", default=[], help="Override source as NAME=PATH; repeatable")
    prepare.set_defaults(function=cmd_prepare)

    run = subparsers.add_parser("run", help="Run benchmark tasks against one or more LM Studio models")
    run.add_argument("--model", action="append", help="Exact LM Studio model ID; repeatable")
    run.add_argument("--task", action="append", help="Task ID; repeatable (default: all tasks)")
    run.add_argument("--max-turns", type=int, default=16)
    run.add_argument("--max-tokens", type=int, default=2048)
    run.add_argument("--source", action="append", default=[], help="Override source as NAME=PATH; repeatable")
    run.set_defaults(function=cmd_run)
    return parser


def main() -> int:
    try:
        args = build_parser().parse_args()
        return args.function(args)
    except BenchmarkError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
