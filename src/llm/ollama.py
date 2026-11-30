"""llm/ollama.py — minimal Ollama client (standard library only).

Talks to a local Ollama server (default http://localhost:11434). Uses
/api/chat with `format` set to a JSON schema, so the model is constrained
to return JSON in the expected shape (Ollama structured outputs).
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path


class OllamaError(RuntimeError):
    pass


def host() -> str:
    h = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
    if "://" not in h:                      # Ollama also accepts a bare "host:port"
        h = "http://" + h
    # On Windows "localhost" tries IPv6 (::1) first; Ollama listens on IPv4 only,
    # so every request waited ~2 s for the fallback. Use the IPv4 address directly.
    return h.replace("://localhost", "://127.0.0.1")


def default_model() -> str:
    return os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")


def _request(path: str, body: dict | None = None, timeout: float = 300) -> dict:
    url = host() + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise OllamaError(f"Ollama returned {e.code} for {path}: {detail}") from e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise OllamaError(f"cannot reach Ollama at {host()} ({e}). Is `ollama serve` running?") from e


def list_models() -> list[str]:
    return [m["name"] for m in _request("/api/tags", timeout=10).get("models", [])]


def status() -> dict:
    try:
        models = list_models()
    except OllamaError as e:
        return {"reachable": False, "host": host(), "error": str(e), "model": default_model()}
    return {"reachable": True, "host": host(), "models": models, "model": default_model(),
            "model_available": default_model() in models or f"{default_model()}:latest" in models}


def num_ctx() -> int:
    # 4096 keeps a 7B Q4 model fully on a 6 GB GPU; raise it on bigger cards
    return int(os.environ.get("OLLAMA_NUM_CTX", "4096"))


def chat_json(model: str, messages: list[dict], schema: dict, ctx: int | None = None,
              timeout: float = 300, retries: int = 2) -> tuple[dict, str]:
    """Send a chat; return (parsed JSON, raw text).

    Server-side failures (HTTP 5xx, e.g. the runner crashing while loading)
    are retried; they say nothing about the model's answer.
    """
    body = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": schema,
        "options": {"temperature": 0, "num_ctx": ctx or num_ctx()},
        "keep_alive": "10m",
    }
    for i in range(retries + 1):
        try:
            resp = _request("/api/chat", body, timeout=timeout)
            break
        except OllamaError as e:
            transient = "returned 5" in str(e)
            if not transient or i == retries:
                raise
            time.sleep(3 * (i + 1))
    raw = (resp.get("message") or {}).get("content", "")
    try:
        return json.loads(raw), raw
    except json.JSONDecodeError as e:
        raise OllamaError(f"model returned invalid JSON: {raw[:200]!r}") from e


def load_prompt(name: str) -> str:
    """Read src/prompts/<name>, dropping the leading <!-- ... --> note for editors."""
    text = (Path(__file__).resolve().parents[1] / "prompts" / name).read_text(encoding="utf-8")
    return re.sub(r"\A\s*<!--.*?-->\s*", "", text, flags=re.S).strip()
