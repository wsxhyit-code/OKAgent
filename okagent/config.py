import sys
from pathlib import Path

import yaml

from okagent.types import AppConfig

_TEMPLATE = """\
# OKAgent configuration
# Copy this file to okagent.yaml and fill in your credentials

protocol: "anthropic"          # "anthropic" or "openai"
model: "claude-sonnet-4-6"     # model ID
base_url: "https://api.anthropic.com"  # API base URL
api_key: "your-api-key-here"   # your API key

# Optional: Claude Extended Thinking
# thinking_enabled: true
# thinking_budget: 4000

# Optional: Context management
# context:
#   max_tokens: 64000
#   keep_recent_tokens: 32000
#   max_compress_failures: 3
"""


def load_config(path: str | None = None) -> AppConfig:
    config_path = Path(path) if path else Path("okagent.yaml")
    if not config_path.exists():
        print(f"Config file not found: {config_path}")
        print("Create an okagent.yaml with the following template:\n")
        print(_TEMPLATE)
        sys.exit(1)

    with open(config_path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    if raw is None:
        print(f"Config file is empty: {config_path}")
        print("Fill it in using this template:\n")
        print(_TEMPLATE)
        sys.exit(1)

    _validate(raw, config_path)

    ctx = raw.get("context", {})
    return AppConfig(
        protocol=raw["protocol"],
        model=raw["model"],
        base_url=raw["base_url"].rstrip("/"),
        api_key=raw["api_key"],
        thinking_enabled=raw.get("thinking_enabled", False),
        thinking_budget=raw.get("thinking_budget", 4000),
        context_max_tokens=ctx.get("max_tokens", 64000),
        context_keep_recent_tokens=ctx.get("keep_recent_tokens", 32000),
        context_max_failures=ctx.get("max_compress_failures", 3),
    )


def _validate(raw: dict, path: Path) -> None:
    missing = []
    for field in ("protocol", "model", "base_url", "api_key"):
        if field not in raw:
            missing.append(field)
    if missing:
        print(f"Missing required fields in {path}: {', '.join(missing)}")
        sys.exit(1)

    protocol = raw["protocol"]
    if protocol not in ("anthropic", "openai"):
        print(f"Unknown protocol: {protocol} (expected 'anthropic' or 'openai')")
        sys.exit(1)
