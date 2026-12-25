"""OpenAI 兼容双模型客户端与运行时配置装配模块。

职责：
1. 封装统一异步 LLM 调用客户端 `AIService`，支持非流式补全、SSE 流式补全、模型列表拉取及连通性测速。
2. 实现双模型分级路由（`primary` 重推理模型 / `fast` 快速轻量模型）与指数退避重试机制。
3. 对网络异常与上游 HTTP 错误中的敏感凭据（API Key、Bearer Token）进行脱敏清洗，避免泄漏到前端或日志。
4. 提供从数据库读取已加密配置或结合前端未保存表单参数构造临时客户端的工厂函数。

上下游调用关系：
- 上游：`app.core.router`、`app.resume`、`app.interview`、`app.boss` 等业务模块通过 `build_ai_service` / `build_ephemeral_ai_service` 发起大模型请求。
- 下游：通过 `httpx.AsyncClient` 访问 OpenAI 兼容接口，并依赖 `app.core.crypto.SecretBox` 解密持久化密钥。
"""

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

# 仅针对上游限流(429)与网关/服务临时不可用(5xx)触发重试，4xx 客户端参数/鉴权错误直接失败
RETRYABLE_STATUS_CODES = {429, 502, 503, 504}
_KNOWN_ENDPOINT_SUFFIXES = ("/chat/completions", "/models")
_BEARER_TOKEN_RE = re.compile(r"(?i)\bBearer\s+\S+")
_SK_TOKEN_RE = re.compile(r"\bsk-[A-Za-z0-9._*-]{6,}")


def normalize_base_url(base_url: str) -> str:
    """规范化 OpenAI 兼容中转站 Base URL：去除首尾空格、末尾斜杠及误填的接口后缀。"""
    url = (base_url or "").strip().rstrip("/")
    lowered = url.lower()
    # 兼容用户直接粘贴完整 `/v1/chat/completions` 或 `/v1/models` 地址的常见误操作
    for suffix in _KNOWN_ENDPOINT_SUFFIXES:
        if lowered.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
            break
    return url


@dataclass
class RuntimeAIConfig:
    """运行期明文 AI 配置载体（仅存内存，不直接落盘）。"""

    base_url: str
    api_key: str
    primary_model: str
    fast_model: str


class AIServiceError(RuntimeError):
    """AI 服务调用失败的统一业务异常，携带已脱敏的可读错误信息。"""

    pass


class AIService:
    """支持主/快双模型路由与指数退避重试的 OpenAI 兼容异步客户端。"""

    def __init__(
        self,
        config: RuntimeAIConfig,
        transport: httpx.AsyncBaseTransport | None = None,
        retry_base_delay: float = 0.6,
        timeout_seconds: float = 30.0,
    ) -> None:
        """初始化 AI 客户端。

        参数：
            config: 运行时模型与鉴权配置。
            transport: 可选自定义 HTTP Transport（主要用于单元测试注入 MockTransport）。
            retry_base_delay: 指数退避基础等待秒数（第 k 次重试等待 `base * 2**k`）。
            timeout_seconds: 连接与默认超时时间，读取流/长响应超时固定放宽至 120s。
        """
        self.config = config
        self._transport = transport
        self._retry_base_delay = retry_base_delay
        # 推理生成阶段首字/整包等待往往较久，因此单独把 read 超时设为 120s
        self._timeout = httpx.Timeout(timeout_seconds, read=120.0)

    def _normalized_base_url(self) -> str:
        """返回去除多余后缀与斜杠后的规范化 Base URL。"""
        return normalize_base_url(self.config.base_url)

    def _endpoint(self) -> str:
        """拼接对话补全接口 URL。"""
        return f"{self._normalized_base_url()}/chat/completions"

    def _models_endpoint(self) -> str:
        """拼接模型列表查询接口 URL。"""
        return f"{self._normalized_base_url()}/models"

    def _headers(self) -> dict[str, str]:
        """构造对话补全请求头（含可选 Bearer 鉴权）。"""
        headers = {"Content-Type": "application/json"}
        api_key = (self.config.api_key or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def _models_headers(self) -> dict[str, str]:
        """构造模型列表 GET 请求头（不强制带 Content-Type）。"""
        headers: dict[str, str] = {}
        api_key = (self.config.api_key or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    @staticmethod
    def _sanitize_error_text(text: str, secret_key: str = "") -> str:
        """清洗并截断异常文本，防止 API Key、Bearer Token 或超长 HTML 透传到调用方。"""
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
        """兼容多种中转站错误 JSON 结构提取可读错误描述，并做脱敏处理。"""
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
                # 过滤网关（如 Cloudflare/Nginx）返回的 HTML 错误页，避免把整页 HTML 展示给用户
                if raw_text and not raw_text.lower().startswith(("<!doctype", "<html")):
                    if raw_text not in ("{}", "[]"):
                        detail = raw_text
            except (httpx.ResponseNotRead, UnicodeDecodeError):
                pass

        return cls._sanitize_error_text(detail, secret_key) if detail else ""

    def _format_http_error(self, prefix: str, resp: httpx.Response) -> str:
        """将 HTTP 响应状态码与提取出的错误详情格式化为统一提示文案。"""
        detail = self._extract_error_detail(resp, self.config.api_key)
        if detail:
            return f"{prefix}: HTTP {resp.status_code} ({detail})"
        return f"{prefix}: HTTP {resp.status_code}"

    @staticmethod
    def _extract_model_ids(payload: object) -> list[str] | None:
        """从不同厂商 `/models` 返回结构（`data`/`models`/裸列表）中提取去重排序后的模型 ID 列表。"""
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
        """双模型路由：按任务档位选择主模型或快速模型，并在单一档位留空时自动互为兜底。"""
        primary = (self.config.primary_model or "").strip()
        fast = (self.config.fast_model or "").strip()
        # primary 用于复杂简历诊断/面试追问，fast 用于连通性测试/轻量打分；若仅配了一个则自动降级复用
        model = (primary or fast) if tier == "primary" else (fast or primary)
        if not model:
            raise AIServiceError("未配置可用的 AI 模型（primary_model 与 fast_model 均为空）")
        return model

    @staticmethod
    def _extract_chat_content(resp: httpx.Response) -> str:
        """严格校验并提取非流式响应中的 `choices[0].message.content` 字符串。"""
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
        """解析单条 SSE `data:` JSON 块并提取 `choices[0].delta.content` 增量文本。"""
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
        """发起非流式对话补全请求，遇到可重试错误时按指数退避最多重试 2 次（共 3 次尝试）。

        参数：
            messages: OpenAI 格式消息列表 `[{"role": ..., "content": ...}]`。
            tier: 模型路由档位（`"primary"` 或 `"fast"`）。
            temperature: 采样温度。
            response_format: 可选结构化输出约束（如 `{"type": "json_object"}`）。
        返回：
            模型生成的完整文本内容。
        """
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
        """发起 SSE 流式对话补全请求，逐段产出模型文本增量。

        参数：
            messages: OpenAI 格式消息列表。
            tier: 模型路由档位（`"primary"` 或 `"fast"`）。
            temperature: 采样温度。
        产出：
            模型逐 token/chunk 返回的文本增量字符串。
        """
        if not self._normalized_base_url():
            raise AIServiceError("LLM 流式请求失败: 未配置 Base URL")
        model = self._pick_model(tier)
        body = {"model": model, "messages": messages, "temperature": temperature, "stream": True}
        last_err: Exception | None = None
        async with httpx.AsyncClient(transport=self._transport, timeout=self._timeout) as client:
            for attempt in range(3):
                # 标记本轮流式连接是否已经向下游产出了任何有效文本块
                yielded_any = False
                should_retry = False
                try:
                    async with client.stream("POST", self._endpoint(), headers=self._headers(), json=body) as resp:
                        if resp.status_code in RETRYABLE_STATUS_CODES and attempt < 2:
                            should_retry = True
                        else:
                            if resp.status_code >= 400:
                                # 流式模式下错误体默认未读取，必须先 aread() 才能从 resp.text/json() 解析出上游报错详情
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
                    # 流式防重连保护：只有尚未向前端吐出任何字符时才允许重连，否则会导致半截输出被从头重复拼接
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
        """请求上游 `/models` 接口拉取可用模型列表，用于前端配置页自动填充下拉框。

        返回：
            `(ok, models, message)` 三元组。
        """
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
        """使用 `fast` 档位模型发送最小探活对话，测量延迟与可用性。

        返回：
            `(ok, latency_ms, model_used, message)` 四元组。
        """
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
    """获取当前激活的 AI 服务商配置记录；首次使用时自动插入默认 DeepSeek 配置行。"""
    cfg = db.query(AIProviderConfig).filter(AIProviderConfig.is_active.is_(True)).first()
    if cfg is None:
        cfg = AIProviderConfig(is_active=True)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def build_ai_service(db: Session, secret_box: SecretBox) -> AIService:
    """从数据库持久化配置与密钥盒构建常规 `AIService` 客户端实例。"""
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
    """构建临时 `AIService` 客户端：优先采用前端未保存表单的非空覆盖字段，其余字段回退到数据库已存配置。

    典型场景：用户在设置页修改了 Base URL 或模型名但尚未点击“保存”，直接点击“测试连接”或“拉取模型列表”。
    """
    cfg = get_or_create_ai_config(db)
    saved_key = secret_box.safe_decrypt(cfg.api_key_encrypted)
    # 表单仅传入非空字段时覆盖，空字符串或 None 一律回退到持久化配置（支持不重填 API Key 测试其他参数）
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
