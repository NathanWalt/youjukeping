"""Configuration shared by the model client and public-literature retriever."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[1]
DEEPSEEK_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-v4-pro"


@dataclass(frozen=True)
class EngineConfig:
    api_key: str = field(default="", repr=False)
    base_url: str = DEEPSEEK_URL
    model: str = DEEPSEEK_MODEL
    s2_api_key: str = field(default="", repr=False)
    timeout: float = 15.0
    llm_timeout: float = 240.0
    max_tokens: int = 32768
    thinking_mode: str | None = None
    retries: int = 1
    cache_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("ENGINE_CACHE_DIR") or (Path.home() / ".cache" / "youjukeping"))
    )
    offline: bool = False

    def __post_init__(self):
        if self.thinking_mode not in {None, "enabled", "disabled"}:
            raise ValueError("LLM_THINKING_MODE must be enabled or disabled")

    @property
    def online(self) -> bool:
        return bool(self.api_key) and not self.offline

    @classmethod
    def from_env(cls, env_file: Path = ROOT / ".env") -> "EngineConfig":
        env = {**dotenv_values(env_file), **os.environ}
        key = (env.get("LLM_API_KEY") or "").strip()
        if key.lower() in {"your_api_key_here", "your-api-key", "changeme"}:
            key = ""
        # A provider-specific key belongs to its provider, even beside a copied .env.example.
        provider_key = not key and bool(env.get("DEEPSEEK_API_KEY"))
        resolved_base_url = DEEPSEEK_URL if provider_key else (env.get("LLM_BASE_URL") or DEEPSEEK_URL)
        resolved_model = (
            (env.get("DEEPSEEK_MODEL") or DEEPSEEK_MODEL)
            if provider_key
            else (env.get("LLM_MODEL") or DEEPSEEK_MODEL)
        )
        is_deepseek = "deepseek" in resolved_base_url.lower() or "deepseek" in resolved_model.lower()
        default_max_tokens = 32768 if is_deepseek else 16384
        return cls(
            api_key=key or (env.get("DEEPSEEK_API_KEY") or "").strip(),
            base_url=resolved_base_url,
            model=resolved_model,
            s2_api_key=env.get("S2_API_KEY") or "",
            timeout=max(0.1, float(env.get("ENGINE_TIMEOUT_SECONDS") or 12)),
            llm_timeout=max(0.1, float(env.get("LLM_TIMEOUT_SECONDS") or 240)),
            max_tokens=max(1, int(env.get("LLM_MAX_TOKENS") or default_max_tokens)),
            thinking_mode=env.get("LLM_THINKING_MODE") or None,
            retries=min(3, max(0, int(env.get("ENGINE_RETRIES") or 1))),
            cache_dir=Path(env.get("ENGINE_CACHE_DIR") or Path.home() / ".cache" / "youjukeping"),
            offline="PYTEST_CURRENT_TEST" in env or
            (env.get("ENGINE_OFFLINE") or "").lower() in {"1", "true", "yes"},
        )
