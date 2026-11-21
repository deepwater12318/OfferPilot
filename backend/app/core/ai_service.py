from collections.abc import AsyncIterator
from dataclasses import dataclass
import asyncio
import json
import time
from typing import Literal
import httpx
from sqlalchemy.orm import Session

from app.core.crypto import SecretBox
from app.core.models import AIProviderConfig

RETRYABLE_STATUS_CODES = {429, 502, 503, 504}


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

    def _endpoint(self) -> str:
        return f"{self.config.base_url.rstrip('/')}/chat/completions"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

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
                    raise AIServiceError(f"LLM 请求失败: HTTP {exc.response.status_code}") from exc
                except (httpx.TimeoutException, httpx.RequestError) as exc:
                    last_err = exc
                    if attempt < 2:
                        await asyncio.sleep(self._retry_base_delay * (2**attempt))
                        continue
                    raise AIServiceError(f"LLM 请求失败: {exc}") from exc
        raise AIServiceError(f"LLM 请求失败: {last_err}")

    async def stream_chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        tier: Literal["primary", "fast"] = "primary",
        temperature: float = 0.3,
    ) -> AsyncIterator[str]:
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
                        raise AIServiceError(f"LLM 流式请求失败: HTTP {exc.response.status_code}") from exc
                except (httpx.TimeoutException, httpx.RequestError) as exc:
                    last_err = exc
                    if not yielded_any and attempt < 2:
                        should_retry = True
                    else:
                        raise AIServiceError(f"LLM 流式请求失败: {exc}") from exc

                if should_retry:
                    await asyncio.sleep(self._retry_base_delay * (2**attempt))
                    continue
        raise AIServiceError(f"LLM 流式请求失败: {last_err}")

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
        base_url=cfg.base_url,
        api_key=secret_box.safe_decrypt(cfg.api_key_encrypted),
        primary_model=cfg.primary_model,
        fast_model=cfg.fast_model,
    )
    return AIService(runtime)
