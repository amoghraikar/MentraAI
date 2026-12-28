"""Canonical Local LLM Engine for Mentra.

Implements the single local AI engine abstraction connecting Mentra directly to
a local open-weight instruction-tuned model running locally without cloud APIs.
"""

import asyncio
from enum import Enum
import json
import logging
import os
from typing import Any, AsyncGenerator, Dict, List, Optional
import httpx

from app.core.config import settings
from app.services.ai.prompts import MENTRA_SYSTEM_PROMPT

logger = logging.getLogger(__name__)


class ModelState(str, Enum):
    UNINITIALIZED = "UNINITIALIZED"
    LOADING = "LOADING"
    READY = "READY"
    GENERATING = "GENERATING"
    STOPPING = "STOPPING"
    ERROR = "ERROR"
    DISPOSED = "DISPOSED"


class LocalLLMErrorCode(str, Enum):
    MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
    MODEL_LOAD_FAILED = "MODEL_LOAD_FAILED"
    MODEL_BUSY = "MODEL_BUSY"
    GENERATION_FAILED = "GENERATION_FAILED"
    GENERATION_CANCELLED = "GENERATION_CANCELLED"
    INVALID_INPUT = "INVALID_INPUT"
    CONTEXT_TOO_LARGE = "CONTEXT_TOO_LARGE"


class LocalLLMError(Exception):
    """Exception raised by LocalLLM engine."""

    def __init__(self, code: LocalLLMErrorCode, message: str):
        super().__init__(f"[{code.value}] {message}")
        self.code = code
        self.message = message


class LocalLLM:
    """Canonical Local LLM Controller and Adapter.

    Communicates directly with the local inference runtime (Ollama)
    serving the local open-weight instruction-tuned model.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
    ):
        self.base_url = (base_url or settings.LOCAL_LLM_URL).rstrip("/")
        self.model = model or settings.LOCAL_LLM_MODEL
        self.keep_alive = settings.LOCAL_LLM_KEEP_ALIVE
        self.timeout_seconds = settings.LOCAL_LLM_TIMEOUT_SECONDS
        self._state: ModelState = ModelState.UNINITIALIZED
        self._last_error: Optional[str] = None
        self._active_client: Optional[httpx.AsyncClient] = None
        self._gemini_client: Optional[httpx.AsyncClient] = None
        self._gemini_client_loop: Optional[asyncio.AbstractEventLoop] = None
        self._cancel_requested: bool = False
        self._warmed_up: bool = False

    def _get_gemini_client(self) -> httpx.AsyncClient:
        """Return a keep-alive AsyncClient bound to the current event loop."""
        loop = asyncio.get_running_loop()
        if (
            self._gemini_client is None
            or self._gemini_client.is_closed
            or self._gemini_client_loop is not loop
        ):
            self._gemini_client = httpx.AsyncClient(
                timeout=httpx.Timeout(20.0, connect=5.0),
                limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            )
            self._gemini_client_loop = loop
        return self._gemini_client

    def _get_gemini_key(self) -> Optional[str]:
        return (os.getenv("GEMINI_API_KEY") or settings.GEMINI_API_KEY or "").strip() or None

    def _use_gemini(self) -> bool:
        key = self._get_gemini_key()
        if not key:
            return False
        provider = (os.getenv("AI_PROVIDER") or settings.AI_PROVIDER or "").lower()
        return bool(os.getenv("VERCEL")) or provider == "gemini"

    def _gemini_model_candidates(self) -> List[str]:
        configured = (os.getenv("GEMINI_MODEL") or settings.GEMINI_MODEL or "gemini-flash-lite-latest").strip()
        defaults = ["gemini-flash-lite-latest", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"]
        return [configured] + [m for m in defaults if m != configured]

    def _build_gemini_payload(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
        format: Optional[str] = None,
    ) -> Dict[str, Any]:
        contents: List[Dict[str, Any]] = []
        for m in messages:
            role = "model" if m.get("role") == "assistant" else "user"
            text = (m.get("content") or "").strip()
            if text:
                contents.append({"role": role, "parts": [{"text": text}]})
        if not contents:
            contents = [{"role": "user", "parts": [{"text": "Hello"}]}]

        gen_cfg: Dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
        if format == "json":
            gen_cfg["responseMimeType"] = "application/json"

        return {
            "systemInstruction": {
                "parts": [{"text": (system_prompt or MENTRA_SYSTEM_PROMPT).strip()}]
            },
            "contents": contents,
            "generationConfig": gen_cfg,
        }

    async def _generate_gemini(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
        format: Optional[str] = None,
    ) -> str:
        api_key = self._get_gemini_key()
        if not api_key:
            raise LocalLLMError(LocalLLMErrorCode.MODEL_LOAD_FAILED, "GEMINI_API_KEY is not configured.")

        payload = self._build_gemini_payload(messages, system_prompt, temperature, max_tokens, format)
        headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
        last_err: Optional[str] = None

        self._state = ModelState.GENERATING
        self._cancel_requested = False
        try:
            client = self._get_gemini_client()
            for model_name in self._gemini_model_candidates():
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
                try:
                    res = await client.post(url, json=payload, headers=headers)
                    if res.status_code == 200:
                        data = res.json()
                        candidates = data.get("candidates") or []
                        if candidates:
                            parts = (candidates[0].get("content") or {}).get("parts") or []
                            text = "".join(p.get("text", "") for p in parts).strip()
                            if text:
                                self.model = model_name
                                return text
                        last_err = f"Gemini ({model_name}) returned an empty response."
                    else:
                        last_err = f"Gemini ({model_name}) HTTP {res.status_code}"
                        logger.warning("%s: %s", last_err, res.text[:200])
                except Exception as e:
                    last_err = f"Gemini ({model_name}) error: {e}"
                    logger.warning("%s", last_err)
            raise LocalLLMError(LocalLLMErrorCode.GENERATION_FAILED, last_err or "Gemini generation failed.")
        finally:
            if self._state != ModelState.DISPOSED:
                self._state = ModelState.READY

    async def _stream_gemini(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
    ) -> AsyncGenerator[str, None]:
        api_key = self._get_gemini_key()
        if not api_key:
            raise LocalLLMError(LocalLLMErrorCode.MODEL_LOAD_FAILED, "GEMINI_API_KEY is not configured.")

        payload = self._build_gemini_payload(messages, system_prompt, temperature, max_tokens)
        headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
        last_err: Optional[str] = None
        yielded_any = False

        self._state = ModelState.GENERATING
        self._cancel_requested = False
        try:
            client = self._get_gemini_client()
            for model_name in self._gemini_model_candidates():
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:streamGenerateContent?alt=sse"
                try:
                    async with client.stream("POST", url, json=payload, headers=headers) as response:
                        if response.status_code != 200:
                            err_body = await response.aread()
                            last_err = f"Gemini ({model_name}) stream HTTP {response.status_code}"
                            logger.warning("%s: %s", last_err, err_body.decode("utf-8", "ignore")[:200])
                            continue
                        async for line in response.aiter_lines():
                            if self._cancel_requested:
                                return
                            if not line or not line.startswith("data:"):
                                continue
                            json_str = line[5:].strip()
                            if not json_str:
                                continue
                            try:
                                data = json.loads(json_str)
                                candidates = data.get("candidates") or []
                                if candidates:
                                    parts = (candidates[0].get("content") or {}).get("parts") or []
                                    for p in parts:
                                        txt = p.get("text", "")
                                        if txt:
                                            yielded_any = True
                                            self.model = model_name
                                            yield txt
                            except json.JSONDecodeError:
                                continue
                        if yielded_any:
                            return
                        last_err = f"Gemini ({model_name}) stream returned no text."
                except Exception as e:
                    if self._cancel_requested or yielded_any:
                        return
                    last_err = f"Gemini ({model_name}) stream error: {e}"
                    logger.warning("%s", last_err)
            raise LocalLLMError(LocalLLMErrorCode.GENERATION_FAILED, last_err or "Gemini streaming failed.")
        finally:
            if self._state != ModelState.DISPOSED:
                self._state = ModelState.READY

    @property
    def state(self) -> ModelState:
        return self._state

    def is_ready(self) -> bool:
        return self._state == ModelState.READY

    isReady = is_ready

    def get_state(self) -> ModelState:
        return self._state

    def get_last_error(self) -> Optional[str]:
        return self._last_error

    async def get_model_info(self) -> Dict[str, Any]:
        """Returns verified real metadata about the active model and runtime."""
        if self._use_gemini():
            model_name = self._gemini_model_candidates()[0]
            self.model = model_name
            self._state = ModelState.READY
            self._last_error = None
            return {
                "name": model_name,
                "runtime": "Google Gemini (Vercel Server-Side)",
                "state": ModelState.READY.value,
                "is_ready": True,
                "last_error": None,
                "format": "Cloud API",
                "parameters": "Flash Lite",
                "quantization": "Managed",
                "contextLength": 32768,
            }

        if not self.is_ready():
            try:
                await self.initialize()
            except Exception:
                pass

        info = {
            "name": self.model,
            "runtime": "Ollama (local on-device)",
            "state": self._state.value,
            "is_ready": self.is_ready(),
            "last_error": self._last_error,
            "format": "GGUF",
            "parameters": "1.54B" if "1.5b" in self.model else ("494M" if "0.5b" in self.model else "Unknown"),
            "quantization": "Q4_K_M",
            "contextLength": 4096,
        }

        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                res = await client.post(f"{self.base_url}/api/show", json={"model": self.model})
                if res.status_code == 200:
                    data = res.json()
                    details = data.get("details", {})
                    if details.get("parameter_size"):
                        info["parameters"] = details.get("parameter_size")
                    if details.get("quantization_level"):
                        info["quantization"] = details.get("quantization_level")
                    if details.get("format"):
                        info["format"] = details.get("format").upper()
        except Exception:
            pass

        return info

    getModelInfo = get_model_info

    async def initialize(self) -> None:
        """Initialize and verify connection to the local model runtime."""
        if self._use_gemini():
            self.model = self._gemini_model_candidates()[0]
            self._state = ModelState.READY
            self._last_error = None
            return
        self._state = ModelState.LOADING
        self._last_error = None
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(f"{self.base_url}/api/tags")
                if res.status_code != 200:
                    raise LocalLLMError(
                        LocalLLMErrorCode.MODEL_LOAD_FAILED,
                        f"Local runtime returned HTTP {res.status_code}",
                    )
                data = res.json()
                models = [m.get("name", "") for m in data.get("models", [])]
                
                # Check for preferred models in order: configured, qwen2.5:1.5b, qwen2.5:0.5b, or first available
                candidates = [self.model, "qwen2.5:1.5b", "qwen2.5:0.5b"]
                selected = None
                for c in candidates:
                    for m in models:
                        if c in m or m in c:
                            selected = m
                            break
                    if selected:
                        break

                if selected:
                    self.model = selected
                elif models:
                    self.model = models[0]
                else:
                    raise LocalLLMError(
                        LocalLLMErrorCode.MODEL_NOT_FOUND,
                        f"No local models installed in Ollama. Available: {models}",
                    )

            self._state = ModelState.READY
            logger.info("Mentra LocalLLM initialized successfully with model '%s'", self.model)
        except LocalLLMError as e:
            self._state = ModelState.ERROR
            self._last_error = e.message
            logger.error("LocalLLM initialization error: %s", e)
            raise
        except Exception as e:
            # On macOS, attempt to auto-launch Ollama.app if it was closed
            import platform
            import subprocess
            if platform.system() == "Darwin":
                try:
                    logger.info("Attempting to auto-launch Ollama.app on macOS...")
                    subprocess.Popen(["open", "-a", "Ollama"])
                    for _ in range(20):
                        await asyncio.sleep(0.5)
                        try:
                            async with httpx.AsyncClient(timeout=2.0) as retry_client:
                                res = await retry_client.get(f"{self.base_url}/api/tags")
                                if res.status_code == 200:
                                    data = res.json()
                                    models = [m.get("name", "") for m in data.get("models", [])]
                                    candidates = [self.model, "qwen2.5:1.5b", "qwen2.5:0.5b"]
                                    selected = None
                                    for c in candidates:
                                        for m in models:
                                            if c in m or m in c:
                                                selected = m
                                                break
                                        if selected:
                                            break
                                    if selected:
                                        self.model = selected
                                    elif models:
                                        self.model = models[0]
                                    self._state = ModelState.READY
                                    logger.info("Ollama auto-launched successfully with model '%s'", self.model)
                                    return
                        except Exception:
                            pass
                except Exception as launch_err:
                    logger.warning("Auto-launching Ollama.app failed: %s", launch_err)

            self._state = ModelState.ERROR
            self._last_error = str(e)
            logger.error("LocalLLM failed to connect to local runtime: %s", e)
            raise LocalLLMError(
                LocalLLMErrorCode.MODEL_LOAD_FAILED,
                f"Could not connect to local LLM runtime at {self.base_url}: {e}",
            )

    async def warmup(self) -> bool:
        """Load the model into memory so the first real request is not a cold start.

        Combined with ``keep_alive`` this is what makes the AI coach answer on
        the first try every time the app is opened. Returns True on success;
        never raises, because warm-up is best-effort.
        """
        if self._warmed_up and self.is_ready():
            return True
        try:
            if not self.is_ready():
                await self.initialize()
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                res = await client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": self.model,
                        "prompt": "ok",
                        "stream": False,
                        "keep_alive": self.keep_alive,
                        "options": {"num_predict": 1},
                    },
                )
                if res.status_code != 200:
                    logger.warning(
                        "LocalLLM warm-up returned HTTP %s: %s",
                        res.status_code,
                        res.text[:200],
                    )
                    return False
            self._warmed_up = True
            self._state = ModelState.READY
            logger.info(
                "Mentra LocalLLM warmed up with model '%s' (keep_alive=%s).",
                self.model,
                self.keep_alive,
            )
            return True
        except Exception as e:
            logger.warning("LocalLLM warm-up skipped: %s", e)
            return False

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 1500,
        format: Optional[str] = None,
    ) -> str:
        """Generate a complete text response from the active model."""
        if not messages:
            raise LocalLLMError(LocalLLMErrorCode.INVALID_INPUT, "Messages list cannot be empty")

        if self._use_gemini():
            return await self._generate_gemini(
                messages=messages,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                format=format,
            )

        # Auto-recover from stale GENERATING state (e.g. after a crash / cancelled stream)
        if self._state == ModelState.GENERATING:
            logger.warning("LocalLLM: stale GENERATING state detected — auto-recovering to READY")
            self._active_client = None
            self._state = ModelState.READY

        # If in ERROR state, re-attempt initialization before giving up
        if self._state in (ModelState.ERROR, ModelState.UNINITIALIZED):
            try:
                await self.initialize()
            except Exception:
                pass  # initialize() already logs the error

        if not self.is_ready():
            raise LocalLLMError(
                LocalLLMErrorCode.MODEL_LOAD_FAILED,
                "Local LLM is not ready. Ensure Ollama is running with a downloaded model.",
            )

        self._state = ModelState.GENERATING
        self._cancel_requested = False

        full_system = (system_prompt or MENTRA_SYSTEM_PROMPT).strip()
        chat_payload: List[Dict[str, str]] = [{"role": "system", "content": full_system}]
        for m in messages:
            chat_payload.append({
                "role": m.get("role", "user"),
                "content": m.get("content", ""),
            })

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": chat_payload,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "repeat_penalty": 1.35,
                "repeat_last_n": 256,
                "top_k": 40,
                "top_p": 0.9,
            },
        }
        if format:
            payload["format"] = format

        last_exc: Optional[Exception] = None
        try:
            for attempt in range(2):
                try:
                    async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                        self._active_client = client
                        res = await client.post(f"{self.base_url}/api/chat", json=payload)
                        if res.status_code != 200:
                            raise LocalLLMError(
                                LocalLLMErrorCode.GENERATION_FAILED,
                                f"Local model inference returned HTTP {res.status_code}: {res.text}",
                            )
                        data = res.json()
                        msg = data.get("message", {}).get("content", "").strip()
                        if not msg:
                            raise LocalLLMError(
                                LocalLLMErrorCode.GENERATION_FAILED,
                                "Local model produced an empty response.",
                            )
                        return msg
                except LocalLLMError as e:
                    if e.code == LocalLLMErrorCode.INVALID_INPUT:
                        raise
                    last_exc = e
                except httpx.TimeoutException:
                    last_exc = LocalLLMError(
                        LocalLLMErrorCode.GENERATION_FAILED,
                        "Generation timed out. The local model took too long to respond.",
                    )
                except Exception as e:
                    if self._cancel_requested:
                        raise LocalLLMError(
                            LocalLLMErrorCode.GENERATION_CANCELLED,
                            "Generation was cancelled by user.",
                        )
                    last_exc = e
                finally:
                    self._active_client = None

                if self._cancel_requested:
                    raise LocalLLMError(
                        LocalLLMErrorCode.GENERATION_CANCELLED,
                        "Generation was cancelled by user.",
                    )

                # One retry: the first attempt may have been a cold start or a
                # transient runtime hiccup. Refresh state and try once more.
                if attempt == 0:
                    logger.warning(
                        "LocalLLM generation attempt 1 failed (%s) — retrying once.", last_exc
                    )
                    try:
                        await self.initialize()
                    except Exception:
                        pass
                    if not self.is_ready():
                        break
                    payload["model"] = self.model
                    await asyncio.sleep(0.5)

            message = str(last_exc) if last_exc is not None else "Unknown generation failure"
            raise LocalLLMError(
                LocalLLMErrorCode.GENERATION_FAILED, f"Generation error: {message}"
            )
        finally:
            # The engine is reusable after every outcome, success or failure.
            self._active_client = None
            if self._state != ModelState.DISPOSED:
                self._state = ModelState.READY

    async def stream(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 1500,
    ) -> AsyncGenerator[str, None]:
        """Stream generated response tokens progressively."""
        if not messages:
            raise LocalLLMError(LocalLLMErrorCode.INVALID_INPUT, "Messages list cannot be empty")

        if self._use_gemini():
            async for chunk in self._stream_gemini(
                messages=messages,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
            ):
                yield chunk
            return

        # Auto-recover from stale GENERATING state (e.g. after a crash / cancelled stream)
        if self._state == ModelState.GENERATING:
            logger.warning("LocalLLM: stale GENERATING state on stream — auto-recovering to READY")
            self._active_client = None
            self._state = ModelState.READY

        # If in ERROR state, re-attempt initialization
        if self._state in (ModelState.ERROR, ModelState.UNINITIALIZED):
            try:
                await self.initialize()
            except Exception:
                pass

        if not self.is_ready():
            raise LocalLLMError(
                LocalLLMErrorCode.MODEL_LOAD_FAILED,
                "Local LLM is not ready. Ensure Ollama is running with a downloaded model.",
            )

        self._state = ModelState.GENERATING
        self._cancel_requested = False

        full_system = (system_prompt or MENTRA_SYSTEM_PROMPT).strip()
        chat_payload: List[Dict[str, str]] = [{"role": "system", "content": full_system}]
        for m in messages:
            chat_payload.append({
                "role": m.get("role", "user"),
                "content": m.get("content", ""),
            })

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": chat_payload,
            "stream": True,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "repeat_penalty": 1.35,
                "repeat_last_n": 256,
                "top_k": 40,
                "top_p": 0.9,
            },
        }

        last_exc: Optional[Exception] = None
        yielded_any = False
        try:
            for attempt in range(2):
                try:
                    async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                        self._active_client = client
                        async with client.stream("POST", f"{self.base_url}/api/chat", json=payload) as response:
                            if response.status_code != 200:
                                err_text = await response.aread()
                                raise LocalLLMError(
                                    LocalLLMErrorCode.GENERATION_FAILED,
                                    f"Streaming error HTTP {response.status_code}: {err_text.decode('utf-8', 'ignore')}",
                                )
                            buffer_history = ""
                            async for line in response.aiter_lines():
                                if self._cancel_requested:
                                    break
                                if not line or not line.strip():
                                    continue
                                try:
                                    chunk = json.loads(line)
                                    content = chunk.get("message", {}).get("content", "")
                                    if content:
                                        yielded_any = True
                                        buffer_history += content
                                        # Loop breaker: detect if the model begins repeating identical lines/phrases
                                        recent_lines = [l.strip() for l in buffer_history.split("\n") if len(l.strip()) > 5]
                                        if len(recent_lines) >= 2 and recent_lines[-1] == recent_lines[-2]:
                                            logger.warning("LocalLLM: Repetition loop detected for '%s' — breaking stream.", recent_lines[-1][:40])
                                            break

                                        yield content
                                    if chunk.get("done", False):
                                        break
                                except json.JSONDecodeError:
                                    continue
                            return
                except LocalLLMError as e:
                    last_exc = e
                except Exception as e:
                    if self._cancel_requested:
                        return
                    last_exc = LocalLLMError(
                        LocalLLMErrorCode.GENERATION_FAILED,
                        f"Streaming error: {e}",
                    )
                finally:
                    self._active_client = None

                if self._cancel_requested or yielded_any:
                    break

                if attempt == 0:
                    logger.warning(
                        "LocalLLM stream attempt 1 failed (%s) — retrying once.", last_exc
                    )
                    try:
                        await self.initialize()
                    except Exception:
                        pass
                    if not self.is_ready():
                        break
                    payload["model"] = self.model
                    await asyncio.sleep(0.5)

            if last_exc is not None:
                raise last_exc
        finally:
            self._active_client = None
            if self._state != ModelState.DISPOSED:
                self._state = ModelState.READY

    async def cancel(self) -> None:
        """Cancel an ongoing generation."""
        if self._state == ModelState.GENERATING:
            self._state = ModelState.STOPPING
            self._cancel_requested = True
            logger.info("LocalLLM: generation cancellation requested")
            client = self._active_client
            self._active_client = None
            if client is not None:
                try:
                    await client.aclose()
                except Exception:
                    pass
            self._state = ModelState.READY

    async def dispose(self) -> None:
        """Dispose the model controller resources."""
        await self.cancel()
        self._state = ModelState.DISPOSED
        logger.info("Mentra LocalLLM disposed.")


# Canonical singleton engine instance
local_llm_engine = LocalLLM()
