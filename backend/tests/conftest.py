"""Isolate backend runtime directories and literature cache before app import."""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault("RUNTIME_SANDBOX_DIR", tempfile.mkdtemp(prefix="youjukeping_backend_runtime_"))
os.environ.setdefault("ENGINE_CACHE_DIR", tempfile.mkdtemp(prefix="youjukeping_backend_cache_"))
