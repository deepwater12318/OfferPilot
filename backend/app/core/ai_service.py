from collections.abc import AsyncIterator
from dataclasses import dataclass
import asyncio
import json
import re
import time
from typing import Literal
import httpx
from sqlalchemy.orm import Session

from app.core.crypto import SecretBox
from app.core.models import AIProviderConfig

RETRYABLE_STATUS_CODES = {429, 502, 503, 504}
_KNOWN_ENDPOINT_SUFFIXES = ("/chat/completions", "/models")
_BEARER_TOKEN_RE = re.compile(r"(?i)\bBearer\s+\S+")
_SK_TOKEN_RE = re.compile(r"\bsk-[A-Za-z0-9._*-]{6,}")


def normalize_base_url(base_url: str) -> str:
    """Normalize an OpenAI-compatible base URL by stripping whitespace, slashes, and endpoint suffixes."""
    url = (base_url or "").strip().rstrip("/")
    lowered = url.lower()
    for suffix in _KNOWN_ENDPOINT_SUFFIXES:
        if lowered.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
            break
    return url


@dataclass
class RuntimeAIConfig:
    base_url: str
    api_key: str
    primary_model: str
    fast_model: str


class AIServiceError(RuntimeError):
    pass


class AIService:
    """OpenAI-compatible dual-model client with exponential backoff retry."""

    def __init__(
        self,
        config: RuntimeAIConfig,
        transport: httpx.AsyncBaseTransport | None = None,
        retry_base_delay: float = 0.6,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.config = config
        self._transport = transport
        self._retry_base_delay = retry_base_delay
        self._timeout = httpx.Timeout(timeout_seconds, read=120.0)

    def _normalized_base_url(self) -> str:
        return normalize_base_url(self.config.base_url)

    def _endpoint(self) -> str:
        return f"{self._normalized_base_url()}/chat/completions"

    def _models_endpoint(self) -> str:
        return f"{self._normalized_base_url()}/models"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        api_key = (self.config.api_key or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def _models_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        api_key = (self.config.api_key or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    @staticmethod
    def _sanitize_error_text(text: str, secret_key: str = "") -> str:
        cleaned = " ".join(text.split()).strip()
        trimmed_key = (secret_key or "").strip()
        if len(trimmed_key) >= 4:
            cleaned = cleaned.replace(trimmed_key, "***")
        cleaned = _BEARER_TOKEN_RE.sub("Bearer ***", cleaned)
        cleaned = _SK_TOKEN_RE.sub("***", cleaned)
        if len(cleaned) > 200:
            cleaned = cleaned[:197] + "..."
        return cleaned

    @classmethod
    def _extract_error_detail(cls, resp: httpx.Response, secret_key: str = "") -> str:
        detail = ""
        try:
            data = resp.json()
            if isinstance(data, dict):
                err = data.get("error")
                if isinstance(err, dict):
                    for key in ("message", "detail", "msg", "code"):
                        val = err.get(key)
                        if isinstance(val, str) and val.strip():
                            detail = val
                            break
                elif isinstance(err, str) and err.strip():
                    detail = err

                if not detail:
                    for key in ("message", "detail", "msg"):
                        val = data.get(key)
                        if isinstance(val, str) and val.strip():
                            detail = val
                            break
                        if isinstance(val, dict):
                            nested = val.get("message") or val.get("detail")
                            if isinstance(nested, str) and nested.strip():
                                detail = nested
                                break
        except (ValueError, httpx.ResponseNotRead, UnicodeDecodeError):
            pass

        if not detail:
            try:
                raw_text = resp.text.strip()
                if raw_text and not raw_text.lower().startswith(("<!doctype", "<html")):
                    if raw_text not in ("{}", "[]"):
                        detail = raw_text
            except (httpx.ResponseNotRead, UnicodeDecodeError):
                pass

        return cls._sanitize_error_text(detail, secret_key) if detail else ""

    def _format_http_error(self, prefix: str, resp: httpx.Response) -> str:
        detail = self._extract_error_detail(resp, self.config.api_key)
        if detail:
            return f"{prefix}: HTTP {resp.status_code} ({detail})"
        return f"{prefix}: HTTP {resp.status_code}"

    @staticmethod
    def _extract_model_ids(payload: object) -> list[str] | None:
        items: list | None = None
        if isinstance(payload, dict):
            data_field = payload.get("data")
            models_field = payload.get("models")
            if isinstance(data_field, list) and (data_field or not isinstance(models_field, list)):
                items = data_field
            elif isinstance(models_field, list):
                items = models_field
        elif isinstance(payload, list):
            items = payload

        if items is None:
            return None

        seen: set[str] = set()
        for item in items:
            candidate = ""
            if isinstance(item, str):
                candidate = item.strip()
            elif isinstance(item, dict):
                for key in ("id", "name", "model"):
                    val = item.get(key)
                    if isinstance(val, str) and val.strip():
                        candidate = val.strip()
                        break
            if candidate:
                seen.add(candidate)
        return sorted(seen)

    def _pick_model(self, tier: Literal["primary", "fast"]) -> str:
        primary = (self.config.primary_model or "").strip()
        fast = (self.config.fast_model or "").strip()
        model = (primary or fast) if tier == "primary" else (fast or primary)
        if not model:
            raise AIServiceError("未配置可用的 AI 模型（primary_model 与 fast_model 均为空）")
        return model

    @staticmethod
    def _extract_chat_content(resp: httpx.Response) -> str:
        try:
            data = resp.json()
            if not isinstance(data, dict):
                raise TypeError("response JSON must be an object")
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                raise ValueError("missing choices")
            message = choices[0].get("message")
            if not isinstance(message, dict):
                raise TypeError("missing message object")
            content = message.get("content")
            if not isinstance(content, str):
                raise TypeError("message content must be a string")
            return content
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise AIServiceError(f"LLM 响应格式无效: {exc}") from exc

    @staticmethod
    def _extract_stream_delta(raw: str) -> str:
        try:
            chunk = json.loads(raw)
            if not isinstance(chunk, dict):
                return ""
            choices = chunk.get("choices")
            if not isinstance(choices, list) or not choices:
                return ""
            choice = choices[0]
            if not isinstance(choice, dict):
                return ""
            delta = (choice.get("delta") or {}).get("content")
            return delta if isinstance(delta, str) else ""
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError):
            return ""

    async def chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        tier: Literal["primary", "fast"] = "primary",
        temperature: float = 0.3,
        response_format: dict | None = None,
    ) -> str:
        if not self._normalized_base_url():
            raise AIServiceError("LLM 请求失败: 未配置 Base URL")
        model = self._pick_model(tier)
        body: dict = {"model": model, "messages": messages, "temperature": temperature}
        if response_format is not None:
            body["response_format"] = response_format

        last_err: Exception | None = None
        async with httpx.AsyncClient(transport=self._transport, timeout=self._timeout) as client:
            for attempt in range(3):
                try:
                    resp = await client.post(self._endpoint(), headers=self._headers(), json=body)
                    if resp.status_code in RETRYABLE_STATUS_CODES and attempt < 2:
                        await asyncio.sleep(self._retry_base_delay * (2**attempt))
                        continue
                    resp.raise_for_status()
                    return self._extract_chat_content(resp)
                except httpx.InvalidURL as exc:
                    raise AIServiceError(f"LLM 请求失败: 无效的请求地址 ({exc})") from exc
                except httpx.HTTPStatusError as exc:
                    last_err = exc
                    if exc.response.status_code in RETRYABLE_STATUS_CODES and attempt < 2:
                        await asyncio.sleep(self._retry_base_delay * (2**attempt))
                        continue
                    raise AIServiceError(self._format_http_error("LLM 请求失败", exc.response)) from exc
                except (httpx.TimeoutException, httpx.RequestError) as exc:
                    last_err = exc
                    if attempt < 2:
                        await asyncio.sleep(self._retry_base_delay * (2**attempt))
                        continue
                    safe_exc = self._sanitize_error_text(str(exc), self.config.api_key)
                    raise AIServiceError(f"LLM 请求失败: {safe_exc}") from exc
        raise AIServiceError(f"LLM 请求失败: {last_err}")

    async def stream_chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        tier: Literal["primary", "fast"] = "primary",
        temperature: float = 0.3,
    ) -> AsyncIterator[str]:
        if not self._normalized_base_url():
            raise AIServiceError("LLM 流式请求失败: 未配置 Base URL")
        model = self._pick_model(tier)
        body = {"model": model, "messages": messages, "temperature": temperature, "stream": True}
        last_err: Exception | None = None
        async with httpx.AsyncClient(transport=self._transport, timeout=self._timeout) as client:
            for attempt in range(3):
                yielded_any = False
                should_retry = False
                try:
                    async with client.stream("POST", self._endpoint(), headers=self._headers(), json=body) as resp:
                        if resp.status_code in RETRYABLE_STATUS_CODES and attempt < 2:
                            should_retry = True
                        else:
                            if resp.status_code >= 400:
                                await resp.aread()
                            resp.raise_for_status()
                            async for line in resp.aiter_lines():
                                if not line or not line.startswith("data:"):
                                    continue
                                raw = line[5:].strip()
                                if raw == "[DONE]":
                                    return
                                delta = self._extract_stream_delta(raw)
                                if delta:
                                    yielded_any = True
                                    yield delta
                            return
                except httpx.InvalidURL as exc:
                    raise AIServiceError(f"LLM 流式请求失败: 无效的请求地址 ({exc})") from exc
                except httpx.HTTPStatusError as exc:
                    last_err = exc
                    if exc.response.status_code in RETRYABLE_STATUS_CODES and attempt < 2:
                        should_retry = True
                    else:
                        raise AIServiceError(
                            self._format_http_error("LLM 流式请求失败", exc.response)
                        ) from exc
                except (httpx.TimeoutException, httpx.RequestError) as exc:
                    last_err = exc
                    if not yielded_any and attempt < 2:
                        should_retry = True
                    else:
                        safe_exc = self._sanitize_error_text(str(exc), self.config.api_key)
                        raise AIServiceError(f"LLM 流式请求失败: {safe_exc}") from exc

                if should_retry:
                    await asyncio.sleep(self._retry_base_delay * (2**attempt))
                    continue
        raise AIServiceError(f"LLM 流式请求失败: {last_err}")

    async def list_models(self) -> tuple[bool, list[str], str]:
        if not self._normalized_base_url():
            return False, [], "获取模型列表失败: 请先填写有效的 Base URL"
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(15.0),
            ) as client:
                resp = await client.get(self._models_endpoint(), headers=self._models_headers())
                resp.raise_for_status()
                payload = resp.json()
        except httpx.InvalidURL as exc:
            return False, [], f"获取模型列表失败: 无效的请求地址 ({exc})"
        except httpx.HTTPStatusError as exc:
            return False, [], self._format_http_error("获取模型列表失败", exc.response)
        except httpx.TimeoutException:
            return False, [], "获取模型列表失败: 请求超时（15s），请检查 Base URL 或网络连通性"
        except httpx.RequestError as exc:
            safe_exc = self._sanitize_error_text(str(exc), self.config.api_key)
            return False, [], f"获取模型列表失败: {safe_exc}"
        except ValueError:
            return False, [], "获取模型列表失败: 上游返回的不是有效的 JSON 响应"

        models = self._extract_model_ids(payload)
        if models is None:
            return False, [], "获取模型列表失败: 响应中未包含可识别的模型列表字段"
        if not models:
            return False, [], "未从中转站获取到任何可用模型，请检查权限或手动填写模型名"
        return True, models, f"成功获取 {len(models)} 个可用模型"

    async def test_connection(self) -> tuple[bool, int, str, str]:
        start = time.perf_counter()
        model = ""
        try:
            model = self._pick_model("fast")
            await self.chat_completion(
                [{"role": "user", "content": "请回复 OK"}],
                tier="fast",
                temperature=0.0,
            )
            ms = int((time.perf_counter() - start) * 1000)
            return True, ms, model, "连接成功"
        except Exception as exc:  # noqa: BLE001
            ms = int((time.perf_counter() - start) * 1000)
            return False, ms, model, str(exc)


def get_or_create_ai_config(db: Session) -> AIProviderConfig:
    cfg = db.query(AIProviderConfig).filter(AIProviderConfig.is_active.is_(True)).first()
    if cfg is None:
        cfg = AIProviderConfig(is_active=True)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def build_ai_service(db: Session, secret_box: SecretBox) -> AIService:
    cfg = get_or_create_ai_config(db)
    runtime = RuntimeAIConfig(
        base_url=normalize_base_url(cfg.base_url),
        api_key=secret_box.safe_decrypt(cfg.api_key_encrypted),
        primary_model=cfg.primary_model,
        fast_model=cfg.fast_model,
    )
    return AIService(runtime)


def build_ephemeral_ai_service(
    db: Session,
    secret_box: SecretBox,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    primary_model: str | None = None,
    fast_model: str | None = None,
) -> AIService:
    """Build an AIService preferring non-empty unsaved form inputs, falling back to saved DB config."""
    cfg = get_or_create_ai_config(db)
    saved_key = secret_box.safe_decrypt(cfg.api_key_encrypted)
    resolved_base_url = (base_url or "").strip() or cfg.base_url
    resolved_api_key = (api_key or "").strip() or saved_key
    resolved_primary = (primary_model or "").strip() or cfg.primary_model
    resolved_fast = (fast_model or "").strip() or cfg.fast_model
    runtime = RuntimeAIConfig(
        base_url=normalize_base_url(resolved_base_url),
        api_key=resolved_api_key,
        primary_model=resolved_primary,
        fast_model=resolved_fast,
    )
    return AIService(runtime)
