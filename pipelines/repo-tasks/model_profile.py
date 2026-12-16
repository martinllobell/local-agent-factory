"""One file per local model: where its server is, how to call it, and how long to wait for it.

The profile is the only place with model settings. run_task.py writes Pi's configuration from it and checks, before
any attempt, that the server accepts exactly what the coder is going to send.
"""
from __future__ import annotations

import json
import os
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

PROVIDER = "local"  # the name Pi knows this server by
PROBE_TIMEOUT = 300  # seconds: a server that is still loading the model may answer late


class ConfigError(Exception):
    """The configuration, a task file or the model profile is wrong: nothing ran, no attempt was spent."""


class ModelDown(Exception):
    """The model server doesn't answer: the attempt says nothing about the model's work."""


@dataclass
class Profile:
    path: Path
    base_url: str
    model: str
    api_key_env: str
    context_tokens: int
    max_output_tokens: int
    thinking: str
    thinking_levels: dict[str, str]
    time_limit_s: int
    attempts: int


def load_profile(path: Path) -> Profile:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"model profile {path}: {e}") from e
    try:
        p = Profile(
            path=path, base_url=str(raw["base_url"]).rstrip("/"), model=raw["model"],
            api_key_env=raw.get("api_key_env", ""), context_tokens=int(raw["context_tokens"]),
            max_output_tokens=int(raw["max_output_tokens"]), thinking=raw["thinking"],
            thinking_levels=dict(raw["thinking_levels"]), time_limit_s=int(raw["time_limit_s"]),
            attempts=int(raw["attempts"]),
        )
    except KeyError as e:
        raise ConfigError(f"model profile {path}: missing {e}") from e
    if p.thinking not in p.thinking_levels:
        raise ConfigError(f"model profile {path}: thinking = {p.thinking!r} is not in [thinking_levels]")
    if p.attempts < 1 or p.time_limit_s < 1:
        raise ConfigError(f"model profile {path}: attempts and time_limit_s must be at least 1")
    if p.max_output_tokens >= p.context_tokens:
        raise ConfigError(f"model profile {path}: max_output_tokens must be smaller than context_tokens")
    return p


def probe(p: Profile, timeout: int = PROBE_TIMEOUT) -> None:
    """Call the model once, for one token, with the thinking level the coder will use.

    A refusal (HTTP 4xx) is a configuration problem: without this check every attempt would die at once and be
    counted as the model failing the task. No connection, a timeout, 408, 429 or a 5xx mean the server isn't ready.
    """
    sent = p.thinking_levels[p.thinking]
    body = json.dumps({"model": p.model, "messages": [{"role": "user", "content": "Reply with OK."}],
                       "max_tokens": 1, "reasoning_effort": sent}).encode()
    headers = {"Content-Type": "application/json"}
    if p.api_key_env and os.environ.get(p.api_key_env):
        headers["Authorization"] = f"Bearer {os.environ[p.api_key_env]}"
    request = urllib.request.Request(f"{p.base_url}/chat/completions", body, headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            if not json.load(r).get("choices"):
                raise ModelDown(f"{p.base_url} answered without generating anything")
    except urllib.error.HTTPError as e:
        detail = " ".join(e.read().decode(errors="replace").split())[:300]
        if 400 <= e.code < 500 and e.code not in (408, 429):
            raise ConfigError(f"the model server refused the start check with HTTP {e.code} (model {p.model!r}, thinking "
                              f"{p.thinking!r} sent as {sent!r}): {detail}. Fix the model profile {p.path}") from e
        raise ModelDown(f"{p.base_url} answered HTTP {e.code}: {detail}") from e
    except (OSError, ValueError) as e:  # URLError and timeouts are OSError; a body that isn't JSON is ValueError
        raise ModelDown(f"{p.base_url} doesn't answer ({e})") from e


def write_pi_config(p: Profile, folder: Path) -> Path:
    """Pi's configuration, in a folder of its own (PI_CODING_AGENT_DIR): your own Pi settings are never touched."""
    folder.mkdir(parents=True, exist_ok=True)
    models = {"providers": {PROVIDER: {
        "baseUrl": p.base_url, "api": "openai-completions", "apiKey": p.api_key_env or "not-needed",
        "compat": {"supportsDeveloperRole": False, "supportsReasoningEffort": True, "maxTokensField": "max_tokens"},
        "models": [{"id": p.model, "name": p.model, "reasoning": True, "contextWindow": p.context_tokens,
                    "maxTokens": p.max_output_tokens,
                    # Pi silently sends a level it has no mapping for as another one: every level is spelled out.
                    "thinkingLevelMap": {k: p.thinking_levels.get(k)
                                         for k in ("off", "minimal", "low", "medium", "high", "xhigh")}}],
    }}}
    settings = {"defaultProvider": PROVIDER, "defaultModel": p.model, "defaultThinkingLevel": p.thinking,
                "quietStartup": True, "enableInstallTelemetry": False}
    (folder / "models.json").write_text(json.dumps(models, indent=1) + "\n", encoding="utf-8")
    (folder / "settings.json").write_text(json.dumps(settings, indent=1) + "\n", encoding="utf-8")
    return folder
