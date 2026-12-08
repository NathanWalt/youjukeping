"""Configuration shared by the model client and public-literature retriever."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[1]
DEEPSEEK_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-flash"


@dataclass(frozen=True)
class EngineConfig:
    api_key: str = field(default="", repr=False)
    base_url: str = DEEPSEEK_URL
    model: str = DEEPSEEK_MODEL
    s2_api_key: str = field(default="", repr=False)
    timeout: float = 12.0
    retries: int = 1
    cache_dir: Path = field(default_factory=lambda: Path.home() / ".cache" / "youjukeping")
    offline: bool = False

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
        return cls(
            api_key=key or (env.get("DEEPSEEK_API_KEY") or "").strip(),
            base_url=DEEPSEEK_URL if provider_key else (env.get("LLM_BASE_URL") or DEEPSEEK_URL),
            model=(env.get("DEEPSEEK_MODEL") or DEEPSEEK_MODEL) if provider_key
            else (env.get("LLM_MODEL") or DEEPSEEK_MODEL),
            s2_api_key=env.get("S2_API_KEY") or "",
            timeout=max(0.1, float(env.get("ENGINE_TIMEOUT_SECONDS") or 12)),
            retries=min(3, max(0, int(env.get("ENGINE_RETRIES") or 1))),
            cache_dir=Path(env.get("ENGINE_CACHE_DIR") or Path.home() / ".cache" / "youjukeping"),
            offline="PYTEST_CURRENT_TEST" in env or
            (env.get("ENGINE_OFFLINE") or "").lower() in {"1", "true", "yes"},
        )
