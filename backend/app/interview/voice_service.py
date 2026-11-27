import re
import httpx
from sqlalchemy.orm import Session

from app.core.ai_service import get_or_create_ai_config, normalize_base_url


class VoiceServiceError(RuntimeError):
    """Raised when TTS or STT synthesis fails cleanly."""


def strip_markdown_for_speech(text: str) -> str:
    cleaned = re.sub(r"\[ref:\d+\]", "", text or "")
    cleaned = re.sub(r"```[\s\S]*?```", " 代码片段省略 ", cleaned)
    cleaned = re.sub(r"[#*_`>|~]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:1500]


async def synthesize_tts_audio(
    db: Session,
    secret_box,
    text: str,
    *,
    voice_override: str | None = None,
) -> tuple[bytes, str]:
    """Synthesize spoken Chinese audio via Edge-TTS (default) or OpenAI-compatible TTS."""
    clean_text = strip_markdown_for_speech(text)
    if not clean_text:
        raise VoiceServiceError("待播报文本为空")

    cfg = get_or_create_ai_config(db)
    provider = cfg.tts_provider or "edge_tts"
    voice = (voice_override or cfg.tts_voice or "zh-CN-YunxiNeural").strip()

    if provider == "openai_tts":
        base_url = normalize_base_url(cfg.base_url)
        api_key = secret_box.safe_decrypt(cfg.api_key_encrypted)
        if not base_url or not api_key:
            raise VoiceServiceError("未配置 OpenAI TTS 所需 Base URL 或 API Key")
        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(
                    f"{base_url}/audio/speech",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={"model": "tts-1", "voice": voice or "alloy", "input": clean_text},
                )
            if resp.status_code != 200 or not resp.content:
                raise VoiceServiceError(f"OpenAI TTS 返回 HTTP {resp.status_code}")
            return resp.content, "audio/mpeg"
        except httpx.HTTPError as exc:
            raise VoiceServiceError(f"OpenAI TTS 请求失败：{exc}") from exc

    try:
        import edge_tts

        communicate = edge_tts.Communicate(clean_text, voice=voice or "zh-CN-YunxiNeural")
        chunks: list[bytes] = []
        async for msg in communicate.stream():
            if msg.get("type") == "audio" and msg.get("data"):
                chunks.append(msg["data"])
        audio_bytes = b"".join(chunks)
        if not audio_bytes:
            raise VoiceServiceError("Edge-TTS 未返回音频数据")
        return audio_bytes, "audio/mpeg"
    except VoiceServiceError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise VoiceServiceError(f"Edge-TTS 语音合成失败，已降级文字模式：{exc}") from exc


async def transcribe_stt_audio(
    db: Session,
    secret_box,
    *,
    filename: str,
    content_bytes: bytes,
    content_type: str | None = None,
) -> str:
    """Transcribe uploaded audio via OpenAI-compatible Whisper API."""
    if not content_bytes:
        raise VoiceServiceError("上传音频为空")
    cfg = get_or_create_ai_config(db)
    if (cfg.stt_provider or "web_speech") != "whisper_api":
        raise VoiceServiceError("当前 STT 模式为浏览器 Web Speech，请在设置页切换为 Whisper API 后再上传音频")

    base_url = normalize_base_url(cfg.base_url)
    api_key = secret_box.safe_decrypt(cfg.api_key_encrypted)
    if not base_url or not api_key:
        raise VoiceServiceError("未配置 Whisper API 所需 Base URL 或 API Key")

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{base_url}/audio/transcriptions",
                headers={"Authorization": f"Bearer {api_key}"},
                files={"file": (filename or "speech.webm", content_bytes, content_type or "audio/webm")},
                data={"model": "whisper-1", "language": "zh"},
            )
        if resp.status_code != 200:
            raise VoiceServiceError(f"Whisper API 返回 HTTP {resp.status_code}")
        text = str(resp.json().get("text") or "").strip()
        if not text:
            raise VoiceServiceError("未能从录音中识别到有效文字")
        return text
    except httpx.HTTPError as exc:
        raise VoiceServiceError(f"Whisper API 请求失败：{exc}") from exc
