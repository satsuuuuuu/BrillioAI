import json
import os
import time
import httpx


def _build_options(
    temperature: float,
    num_ctx: int = 4096,
    num_predict: int = 2048,
    num_gpu_override: int | None = None,
) -> dict:
    force_cpu = os.getenv("OLLAMA_FORCE_CPU", "1").strip().lower() in {"1", "true", "yes", "on"}
    opts: dict = {
        "temperature": temperature,
        "num_ctx": num_ctx,
        "num_predict": num_predict,
    }
    if num_gpu_override is not None:
        opts["num_gpu"] = num_gpu_override
    elif force_cpu:
        opts["num_gpu"] = 0
    return opts


def _extract_usage(data: dict, elapsed_sec: float) -> dict:
    prompt_tokens = int(data.get("prompt_eval_count") or 0)
    completion_tokens = int(data.get("eval_count") or 0)
    total_ns = data.get("total_duration")
    total_ms = round(float(total_ns) / 1_000_000, 1) if total_ns else round(elapsed_sec * 1000, 1)
    eval_ns = data.get("eval_duration")
    eval_sec = (float(eval_ns) / 1_000_000_000) if eval_ns else max(elapsed_sec, 0.001)
    tok_per_sec = round(completion_tokens / eval_sec, 2) if completion_tokens > 0 else 0.0
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "duration_ms": total_ms,
        "tokens_per_sec": tok_per_sec,
    }


async def get_embedding(text_input: str) -> list[float]:
    embed_model = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
    base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    url = f"{base_url}/api/embeddings"

    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(url, json={"model": embed_model, "prompt": text_input})
        if resp.status_code >= 400:
            raise RuntimeError(f"Ollama Embeddings HTTP {resp.status_code} ({embed_model}): {resp.text}")
        data = resp.json()
        return data["embedding"]


async def generate_chat_with_usage(
    messages: list[dict[str, str]],
    temperature: float = 0.1,
    response_format: str | None = None,
    model_override: str | None = None,
    num_ctx: int = 4096,
    num_predict: int = 2048,
    num_gpu_override: int | None = None,
) -> dict:
    model_name = model_override or os.getenv("OLLAMA_CHAT_MODEL", "brillio-ai")
    base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    url = f"{base_url}/api/chat"

    payload: dict = {
        "model": model_name,
        "messages": messages,
        "stream": False,
        "think": False,
        "options": _build_options(temperature=temperature, num_ctx=num_ctx, num_predict=num_predict, num_gpu_override=num_gpu_override),
    }
    if isinstance(response_format, dict):
        payload["format"] = response_format
    elif response_format == "json":
        payload["format"] = "json"

    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=httpx.Timeout(connect=30.0, read=600.0, write=60.0, pool=30.0)) as client:
        resp = await client.post(url, json=payload)
        elapsed = time.perf_counter() - t0
        if resp.status_code >= 400:
            raise RuntimeError(f"Ollama Chat HTTP {resp.status_code} ({model_name}): {resp.text}")
        data = resp.json()
        content = (data.get("message") or {}).get("content", "")
        return {
            "model": model_name,
            "content": content,
            "usage": _extract_usage(data, elapsed),
        }


async def generate_chat_response(
    messages: list[dict[str, str]],
    temperature: float = 0.1,
    response_format: str | None = None,
    model_override: str | None = None,
    num_ctx: int = 4096,
    num_predict: int = 2048,
) -> str:
    res = await generate_chat_with_usage(
        messages=messages,
        temperature=temperature,
        response_format=response_format,
        model_override=model_override,
        num_ctx=num_ctx,
        num_predict=num_predict,
    )
    return res["content"]


async def stream_chat_response(
    messages: list[dict[str, str]],
    temperature: float = 0.1,
    think: bool = False,
    model_override: str | None = None,
    num_ctx: int = 4096,
    num_predict: int = 2048,
):
    model_name = model_override or os.getenv("OLLAMA_CHAT_MODEL", "brillio-ai")
    base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    url = f"{base_url}/api/chat"

    payload: dict = {
        "model": model_name,
        "messages": messages,
        "stream": True,
        "think": False,
        "think": think,
        "options": _build_options(temperature=temperature, num_ctx=num_ctx, num_predict=num_predict),
    }

    t0 = time.perf_counter()
    last_data: dict = {}
    async with httpx.AsyncClient(timeout=300.0) as client:
        async with client.stream("POST", url, json=payload) as resp:
            if resp.status_code >= 400:
                err_body = (await resp.aread()).decode("utf-8", errors="replace")
                raise RuntimeError(f"Ollama HTTP {resp.status_code} ({model_name}): {err_body}")

            async for line in resp.aiter_lines():
                if not line.strip():
                    continue
                data = json.loads(line)
                last_data = data
                msg = data.get("message") or {}
                t_chunk = msg.get("thinking")
                if t_chunk:
                    yield {"type": "thinking", "text": t_chunk}
                c_chunk = msg.get("content")
                if c_chunk:
                    yield {"type": "content", "text": c_chunk}

    elapsed = time.perf_counter() - t0
    yield {"type": "usage", "usage": _extract_usage(last_data, elapsed)}
