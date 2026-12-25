"""模拟面试语音合成（TTS）与语音转文字（STT）服务模块。

支持本地离线 SenseVoice（``sherpa-onnx``）、免费 Edge-TTS 以及远程 OpenAI 兼容语音通道：
1. **TTS 播报（``synthesize_tts_audio``）**：
   - 清洗 Markdown 标记、代码块与 ``[1]``/``[ref:1]`` 引用角标（``strip_markdown_for_speech``），避免朗读出符号或冗长代码；
   - 默认走免费免 Key 的 ``edge_tts``（默认音色 ``zh-CN-YunxiNeural``），也可切换为 OpenAI 兼容 ``/audio/speech`` 接口。
2. **STT 识别（``transcribe_stt_audio``）**：
   - 默认走本地离线 **SenseVoice-Small INT8（``sherpa-onnx``）**（纯 CPU 毫秒级、零显存压力、不依赖 Google/Chrome Web Speech）；
   - 当用户在设置页切换为 ``whisper_api`` 时，由本函数转发音频至 OpenAI 兼容 ``/audio/transcriptions``（``whisper-1``）转写为中文文本；
   - 若历史库仍为 ``web_speech`` 且前端上传了本地 WAV 录音，也自动兜底走本地 SenseVoice。
"""

import asyncio
import importlib.util
import io
import os
from pathlib import Path
import re
import threading
import wave
import httpx
import numpy as np
from sqlalchemy.orm import Session

from app.core.ai_service import get_or_create_ai_config, normalize_base_url

SENSEVOICE_DIR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
SENSEVOICE_MODEL_FILE = "model.int8.onnx"
SENSEVOICE_TOKENS_FILE = "tokens.txt"
SENSEVOICE_TARGET_SR = 16000
MATCHA_TTS_DIR_NAME = "matcha-icefall-zh-en"
MATCHA_ACOUSTIC_FILE = "model-steps-3.onnx"
MATCHA_VOCODER_FILE = "vocos-16khz-univ.onnx"
MELO_TTS_DIR_NAME = "vits-melo-tts-zh_en"
MELO_MODEL_FILE = "model.onnx"
WHISPER_DIR_NAME = "faster-whisper-small"
KOKORO_TTS_DIR_NAME = "kokoro-int8-multi-lang-v1_1"
KOKORO_TTS_MODEL_FILE = "model.int8.onnx"
KOKORO_TTS_VOICES_FILE = "voices.bin"
KOKORO_TTS_TOKENS_FILE = "tokens.txt"
DEFAULT_KOKORO_MALE_SID = 58    # zm_009（清晰沉稳男声，适合模拟面试官）
DEFAULT_KOKORO_FEMALE_SID = 3   # zf_001（自然清晰女声）
_SENSEVOICE_MIN_MODEL_BYTES = 10 * 1024 * 1024
_KOKORO_MIN_MODEL_BYTES = 20 * 1024 * 1024
_MATCHA_MIN_MODEL_BYTES = 20 * 1024 * 1024
_MELO_MIN_MODEL_BYTES = 30 * 1024 * 1024
_WHISPER_MIN_MODEL_BYTES = 30 * 1024 * 1024
_SENSEVOICE_DOWNLOAD_BASES = (
    f"https://hf-mirror.com/csukuangfj/{SENSEVOICE_DIR_NAME}/resolve/main",
    f"https://huggingface.co/csukuangfj/{SENSEVOICE_DIR_NAME}/resolve/main",
)

# 常见中英技术术语 TTS 发音规范化映射（解决 vits-melo-tts-zh_en 小写词典未收录专有词或全大写缩写导致的 OOV 吞词）
_TECH_TTS_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("SpringBoot", "spring boot"),
    ("Spring Boot", "spring boot"),
    ("SpringCloud", "spring cloud"),
    ("MyBatis-Plus", "my batis plus"),
    ("MyBatis", "my batis"),
    ("PostgreSQL", "postgres q l"),
    ("MySQL", "my s q l"),
    ("SQLite", "s q lite"),
    ("FastAPI", "fast a p i"),
    ("PyMuPDF", "py mu p d f"),
    ("LanceDB", "lance d b"),
    ("Redis", "read is"),
    ("Redisson", "read is son"),
    ("LangChain", "lang chain"),
    ("DeepSeek", "deep seek"),
    ("WebSocket", "web socket"),
    ("ChatGPT", "chat g p t"),
    ("FastEmbed", "fast embed"),
    ("Edge-TTS", "edge t t s"),
    ("Whisper", "whisper"),
    ("OfferPilot", "offer pilot"),
    ("Elasticsearch", "elastic search"),
    ("Kubernetes", "k 8 s"),
    ("Node.js", "node j s"),
    ("Vue3", "view three"),
    ("Vue 3", "view three"),
    ("ONNX", "o n n x"),
    ("CUDA", "cuda"),
    ("BM25", "b m 25"),
    ("FTS5", "f t s 5"),
    ("HTTP", "h t t p"),
    ("HTTPS", "h t t p s"),
    ("JSON", "json"),
    ("YAML", "yaml"),
    ("HTML", "h t m l"),
    ("CSS", "c s s"),
    ("JWT", "j w t"),
    ("OOM", "o o m"),
    ("QPS", "q p s"),
    ("TPS", "t p s"),
    ("CPU", "c p u"),
    ("GPU", "g p u"),
    ("JVM", "j v m"),
    ("JDK", "j d k"),
    ("JMM", "j m m"),
    ("AQS", "a q s"),
    ("CAS", "c a s"),
    ("MVCC", "m v c c"),
    ("RAG", "rag"),
    ("LLM", "l l m"),
    ("API", "a p i"),
    ("SQL", "s q l"),
    ("RPC", "r p c"),
    ("SSE", "s s e"),
    ("TTL", "t t l"),
    ("LRU", "l r u"),
    ("RRF", "r r f"),
    ("TTS", "t t s"),
    ("STT", "s t t"),
    ("VAD", "v a d"),
    ("PDF", "p d f"),
    ("PNG", "p n g"),
    ("DB", "d b"),
    ("GC", "g c"),
    ("IO", "i o"),
    ("MQ", "m q"),
    ("JD", "j d"),
    ("HR", "h r"),
)

# 注入 Faster-Whisper initial_prompt 的默认高频技术词汇（显著提升中英混读英文识别率）
DEFAULT_TECH_STT_PROMPT = (
    "以下是中文与英文技术面试回答，可能包含："
    "Java, SpringBoot, Spring Cloud, MyBatis, Redis, Redisson, MySQL, PostgreSQL, SQLite, "
    "Elasticsearch, Milvus, LanceDB, JVM, GC, G1, ZGC, JMM, AQS, CAS, ReentrantLock, ThreadLocal, "
    "MVCC, ReadView, UndoLog, Binlog, RedoLog, B+Tree, HashMap, ConcurrentHashMap, "
    "Kafka, RabbitMQ, RocketMQ, Docker, Kubernetes, Nginx, Linux, TCP, HTTP, HTTPS, "
    "RAG, Agent, LLM, FastAPI, Python, Vue3, TypeScript, SSE, WebSocket, QPS, OOM, API, SQL, DB, "
    "Embedding, Rerank, Cross-Encoder, BM25, RRF, FTS5, ONNX, Token, Prompt, Fine-tuning."
)

# 0ms 程序员高频谐音/大小写纠偏表
_TECH_STT_FIXUPS: tuple[tuple[str, str], ...] = (
    ("瑞迪斯", "Redis"),
    ("来迪斯", "Redis"),
    ("雷迪斯", "Redis"),
    ("加瓦", "Java"),
    ("扎瓦", "Java"),
    ("贾瓦", "Java"),
    ("麦塞克", "MySQL"),
    ("买赛克", "MySQL"),
    ("斯普林布特", "SpringBoot"),
    ("斯普林", "Spring"),
    ("卡夫卡", "Kafka"),
    ("多克尔", "Docker"),
    ("派森", "Python"),
    ("拉格", "RAG"),
)
_TECH_CANONICAL_CASE: dict[str, str] = {
    "java": "Java",
    "springboot": "SpringBoot",
    "redis": "Redis",
    "redisson": "Redisson",
    "mysql": "MySQL",
    "postgresql": "PostgreSQL",
    "sqlite": "SQLite",
    "lancedb": "LanceDB",
    "elasticsearch": "Elasticsearch",
    "milvus": "Milvus",
    "kafka": "Kafka",
    "rabbitmq": "RabbitMQ",
    "docker": "Docker",
    "python": "Python",
    "fastapi": "FastAPI",
    "jvm": "JVM",
    "jmm": "JMM",
    "aqs": "AQS",
    "cas": "CAS",
    "mvcc": "MVCC",
    "oom": "OOM",
    "qps": "QPS",
    "tps": "TPS",
    "rag": "RAG",
    "llm": "LLM",
    "api": "API",
    "sql": "SQL",
    "db": "DB",
    "gc": "GC",
    "sse": "SSE",
    "ttl": "TTL",
    "lru": "LRU",
    "rrf": "RRF",
    "bm25": "BM25",
    "fts5": "FTS5",
    "onnx": "ONNX",
    "http": "HTTP",
    "https": "HTTPS",
    "tcp": "TCP",
    "json": "JSON",
}

# 线程安全的本地语音模型单例缓存（SenseVoice / Faster-Whisper STT 与 Melo/Matcha/Kokoro TTS）
_RECOGNIZER_LOCK = threading.Lock()
_CACHED_RECOGNIZER = None
_CACHED_MODEL_DIR: Path | None = None
_WHISPER_LOCK = threading.Lock()
_CACHED_WHISPER = None
_CACHED_WHISPER_DIR: Path | None = None
_TTS_LOCK = threading.Lock()
_TTS_INFER_LOCK = threading.Lock()  # 串行化推理，防止并发 TTS 请求争抢 CPU 拖慢首句
_CACHED_TTS = None
_CACHED_TTS_DIR: Path | None = None
_CACHED_TTS_KIND: str | None = None
_CACHED_TTS_LEXICON: set[str] | None = None


class VoiceServiceError(RuntimeError):
    """当 TTS 语音合成或 STT 语音识别失败时抛出的统一业务异常（上层路由映射为 503 提示）。"""


def get_sensevoice_model_dir(models_dir: Path) -> Path:
    """返回 SenseVoice-Small INT8 本地模型存放目录路径。"""
    return Path(models_dir) / SENSEVOICE_DIR_NAME


def is_sherpa_onnx_installed() -> bool:
    """探测当前 Python 运行环境是否已安装 ``sherpa_onnx`` 包。"""
    return importlib.util.find_spec("sherpa_onnx") is not None


def is_sensevoice_model_ready(models_dir: Path) -> bool:
    """校验 SenseVoice ``model.int8.onnx`` 与 ``tokens.txt`` 是否完整落盘可用。"""
    model_dir = get_sensevoice_model_dir(models_dir)
    model_path = model_dir / SENSEVOICE_MODEL_FILE
    tokens_path = model_dir / SENSEVOICE_TOKENS_FILE
    return (
        model_path.is_file()
        and model_path.stat().st_size >= _SENSEVOICE_MIN_MODEL_BYTES
        and tokens_path.is_file()
        and tokens_path.stat().st_size > 0
    )


def ensure_sensevoice_model(models_dir: Path) -> tuple[Path, Path]:
    """确保本地存在 SenseVoice INT8 模型文件；缺失时优先走 hf-mirror 镜像流式下载并原子替换。"""
    model_dir = get_sensevoice_model_dir(models_dir)
    model_path = model_dir / SENSEVOICE_MODEL_FILE
    tokens_path = model_dir / SENSEVOICE_TOKENS_FILE
    if is_sensevoice_model_ready(models_dir):
        return model_path, tokens_path

    model_dir.mkdir(parents=True, exist_ok=True)
    targets = (
        (SENSEVOICE_TOKENS_FILE, tokens_path, 1024),
        (SENSEVOICE_MODEL_FILE, model_path, _SENSEVOICE_MIN_MODEL_BYTES),
    )
    for filename, dest, min_bytes in targets:
        if dest.is_file() and dest.stat().st_size >= min_bytes:
            continue
        last_exc: Exception | None = None
        downloaded = False
        for base in _SENSEVOICE_DOWNLOAD_BASES:
            url = f"{base}/{filename}"
            tmp_path = dest.with_suffix(dest.suffix + ".tmp")
            try:
                with httpx.stream("GET", url, follow_redirects=True, timeout=180.0) as resp:
                    resp.raise_for_status()
                    with open(tmp_path, "wb") as fp:
                        for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                            fp.write(chunk)
                if tmp_path.stat().st_size < min_bytes:
                    raise RuntimeError(f"下载文件体积异常：{tmp_path.stat().st_size} bytes")
                # 原子重命名：防止中途断网留下半截损坏模型文件
                os.replace(tmp_path, dest)
                downloaded = True
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)
        if not downloaded:
            raise VoiceServiceError(f"本地 SenseVoice 模型文件 {filename} 下载失败：{last_exc}")
    return model_path, tokens_path


def decode_wav_pcm_bytes(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    """解析 16-bit PCM WAV 字节流并归一化为 16kHz 单声道 ``float32`` 数组（零 FFmpeg 依赖）。"""
    if not wav_bytes:
        raise VoiceServiceError("上传音频为空")
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            sample_rate = wf.getframerate()
            frame_count = wf.getnframes()
            raw_frames = wf.readframes(frame_count)
    except Exception as exc:  # noqa: BLE001
        raise VoiceServiceError(f"无法解析 WAV 音频文件：{exc}") from exc

    if sample_width != 2:
        raise VoiceServiceError(f"暂仅支持 16-bit PCM WAV 音频（当前 {sample_width * 8}-bit）")
    if sample_rate <= 0 or frame_count <= 0 or not raw_frames:
        raise VoiceServiceError("录音时长过短或未采集到有效音频帧")

    pcm = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32) / 32768.0
    # 多声道音频取均值混为单声道
    if channels > 1:
        usable = (pcm.size // channels) * channels
        pcm = pcm[:usable].reshape(-1, channels).mean(axis=1)

    # 非 16kHz 采样率（如部分设备 48kHz）使用线性插值重采样至 16000Hz
    if sample_rate != SENSEVOICE_TARGET_SR:
        duration = pcm.size / float(sample_rate)
        target_len = max(1, int(round(duration * SENSEVOICE_TARGET_SR)))
        src_x = np.linspace(0.0, 1.0, num=pcm.size, endpoint=False)
        dst_x = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
        pcm = np.interp(dst_x, src_x, pcm).astype(np.float32)
        sample_rate = SENSEVOICE_TARGET_SR

    return np.ascontiguousarray(pcm, dtype=np.float32), sample_rate


def _get_sherpa_recognizer(models_dir: Path):
    """线程安全地获取或懒加载本地 SenseVoice-Small INT8 识别器单例。"""
    global _CACHED_RECOGNIZER, _CACHED_MODEL_DIR
    resolved_dir = get_sensevoice_model_dir(models_dir).resolve()
    if _CACHED_RECOGNIZER is not None and _CACHED_MODEL_DIR == resolved_dir:
        return _CACHED_RECOGNIZER

    with _RECOGNIZER_LOCK:
        if _CACHED_RECOGNIZER is not None and _CACHED_MODEL_DIR == resolved_dir:
            return _CACHED_RECOGNIZER
        if not is_sherpa_onnx_installed():
            raise VoiceServiceError("未安装 sherpa-onnx 依赖，请执行 pip install sherpa-onnx")
        model_path, tokens_path = ensure_sensevoice_model(models_dir)
        import sherpa_onnx

        # 启用 ITN（逆文本正则化）将“一百毫秒/二零二六”等自动转为规范阿拉伯数字
        recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model_path),
            tokens=str(tokens_path),
            num_threads=min(4, os.cpu_count() or 2),
            use_itn=True,
            language="auto",
            debug=False,
        )
        _CACHED_RECOGNIZER = recognizer
        _CACHED_MODEL_DIR = resolved_dir
        return recognizer


def transcribe_wav_with_sherpa_sync(wav_bytes: bytes, models_dir: Path) -> str:
    """在同步工作线程中解码 16kHz WAV 并调用本地 SenseVoice 输出中文/中英混排识别文本。"""
    pcm, sample_rate = decode_wav_pcm_bytes(wav_bytes)
    recognizer = _get_sherpa_recognizer(models_dir)
    stream = recognizer.create_stream()
    stream.accept_waveform(sample_rate, pcm)
    recognizer.decode_stream(stream)
    return str(getattr(stream.result, "text", "") or "").strip()


def get_melo_tts_model_dir(models_dir: Path) -> Path:
    """返回中英双语 VITS MeloTTS（vits-melo-tts-zh_en）本地离线模型目录路径。"""
    return Path(models_dir) / MELO_TTS_DIR_NAME


def is_melo_tts_model_ready(models_dir: Path) -> bool:
    """校验 MeloTTS 核心文件（model.onnx/tokens.txt/lexicon.txt/dict）是否齐全可用。"""
    model_dir = get_melo_tts_model_dir(models_dir)
    return (
        (model_dir / MELO_MODEL_FILE).is_file()
        and (model_dir / MELO_MODEL_FILE).stat().st_size >= _MELO_MIN_MODEL_BYTES
        and (model_dir / "tokens.txt").is_file()
        and (model_dir / "lexicon.txt").is_file()
        and (model_dir / "dict").is_dir()
    )


def get_whisper_model_dir(models_dir: Path) -> Path:
    """返回本地 Faster-Whisper（small INT8）模型目录路径。"""
    return Path(models_dir) / WHISPER_DIR_NAME


def is_faster_whisper_installed() -> bool:
    """探测当前 Python 环境是否已安装 ``faster_whisper`` 包。"""
    return importlib.util.find_spec("faster_whisper") is not None


def is_whisper_model_ready(models_dir: Path) -> bool:
    """校验 Faster-Whisper 本地模型权重与词表文件是否齐全可用。"""
    model_dir = get_whisper_model_dir(models_dir)
    return (
        (model_dir / "model.bin").is_file()
        and (model_dir / "model.bin").stat().st_size >= _WHISPER_MIN_MODEL_BYTES
        and (model_dir / "config.json").is_file()
        and (model_dir / "tokenizer.json").is_file()
    )


def _normalize_tech_english_for_tts(text: str, lexicon_words: set[str] | None = None) -> str:
    """将程序员中英混排技术词规范化为双语 TTS 词典可发音形式，避免 OOV 英文被整词跳过。"""
    out = text or ""
    # 1. 先按长词优先替换已知复合词与常见缩写（忽略大小写，避免子串误伤）
    for src, target in _TECH_TTS_REPLACEMENTS:
        if src.isascii():
            out = re.sub(rf"(?<![A-Za-z]){re.escape(src)}(?![A-Za-z])", target, out, flags=re.IGNORECASE)
        else:
            out = out.replace(src, target)

    # 2. 对剩余英文词转小写，若词典中仍不存在且为短缩写（<=5 位），按空格逐字母拼读
    def _fix_word(match: re.Match[str]) -> str:
        raw_word = match.group(0)
        low = raw_word.lower()
        if lexicon_words is None:
            return low
        if low in lexicon_words:
            return low
        # 驼峰词拆分再查一遍（如 ThreadLocal -> thread local）
        parts = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw_word).lower().split()
        if len(parts) > 1 and all(p in lexicon_words for p in parts):
            return " ".join(parts)
        if len(raw_word) <= 5:
            return " ".join(list(low))
        return low

    out = re.sub(r"[A-Za-z][A-Za-z0-9_]*", _fix_word, out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


def _postprocess_tech_stt_text(text: str) -> str:
    """对 STT 输出做 0ms 程序员高频谐音纠偏与技术词标准大小写统一。"""
    out = (text or "").strip()
    if not out:
        return ""
    for wrong, right in _TECH_STT_FIXUPS:
        out = out.replace(wrong, right)
    # 统一英文技术术语规范大小写（如 redis -> Redis、mysql -> MySQL）
    def _canon(match: re.Match[str]) -> str:
        w = match.group(0)
        return _TECH_CANONICAL_CASE.get(w.lower(), w)

    out = re.sub(r"\b[A-Za-z][A-Za-z0-9+_-]*\b", _canon, out)
    return out.strip()


def _get_whisper_model(models_dir: Path):
    """线程安全地获取或懒加载本地 Faster-Whisper（small INT8）单例。"""
    global _CACHED_WHISPER, _CACHED_WHISPER_DIR
    resolved_dir = get_whisper_model_dir(models_dir).resolve()
    if _CACHED_WHISPER is not None and _CACHED_WHISPER_DIR == resolved_dir:
        return _CACHED_WHISPER

    with _WHISPER_LOCK:
        if _CACHED_WHISPER is not None and _CACHED_WHISPER_DIR == resolved_dir:
            return _CACHED_WHISPER
        if not is_faster_whisper_installed():
            raise VoiceServiceError("未安装 faster-whisper 依赖，请执行 pip install faster-whisper")
        if not is_whisper_model_ready(models_dir):
            raise VoiceServiceError(f"未检测到本地 Faster-Whisper 模型目录：{resolved_dir}")
        from faster_whisper import WhisperModel

        model = WhisperModel(
            str(resolved_dir),
            device="cpu",
            compute_type="int8",
            cpu_threads=min(6, os.cpu_count() or 4),
        )
        _CACHED_WHISPER = model
        _CACHED_WHISPER_DIR = resolved_dir
        return model


def transcribe_wav_with_whisper_sync(
    wav_bytes: bytes,
    models_dir: Path,
    *,
    prompt_hint: str = "",
) -> str:
    """在工作线程中调用 Faster-Whisper（INT8 + 动态技术栈热词）识别中英混排面试回答。"""
    pcm, _ = decode_wav_pcm_bytes(wav_bytes)
    model = _get_whisper_model(models_dir)
    extra = (prompt_hint or "").strip()[:300]
    full_prompt = f"{DEFAULT_TECH_STT_PROMPT} {extra}".strip() if extra else DEFAULT_TECH_STT_PROMPT
    segments, _ = model.transcribe(
        pcm,
        language="zh",
        beam_size=1,
        vad_filter=True,
        initial_prompt=full_prompt,
    )
    raw_text = "".join(seg.text for seg in segments).strip()
    return _postprocess_tech_stt_text(raw_text)


def get_matcha_tts_model_dir(models_dir: Path) -> Path:
    """返回极速 Matcha（中英双语 + Vocos 声码器）本地离线 TTS 模型目录路径。"""
    return Path(models_dir) / MATCHA_TTS_DIR_NAME


def is_matcha_tts_model_ready(models_dir: Path) -> bool:
    """校验 Matcha 声学模型、Vocos 声码器、词表与音素数据是否齐全可用。"""
    model_dir = get_matcha_tts_model_dir(models_dir)
    return (
        (model_dir / MATCHA_ACOUSTIC_FILE).is_file()
        and (model_dir / MATCHA_ACOUSTIC_FILE).stat().st_size >= _MATCHA_MIN_MODEL_BYTES
        and (model_dir / MATCHA_VOCODER_FILE).is_file()
        and (model_dir / MATCHA_VOCODER_FILE).stat().st_size >= 10 * 1024 * 1024
        and (model_dir / "tokens.txt").is_file()
        and (model_dir / "lexicon.txt").is_file()
        and (model_dir / "espeak-ng-data").is_dir()
    )


def get_kokoro_tts_model_dir(models_dir: Path) -> Path:
    """返回 Kokoro INT8 多语言（中英）本地离线 TTS 模型存放目录路径。"""
    return Path(models_dir) / KOKORO_TTS_DIR_NAME


def is_kokoro_tts_model_ready(models_dir: Path) -> bool:
    """校验 Kokoro TTS 模型核心文件（model/voices/tokens/espeak-ng-data/dict）是否齐全可用。"""
    model_dir = get_kokoro_tts_model_dir(models_dir)
    return (
        (model_dir / KOKORO_TTS_MODEL_FILE).is_file()
        and (model_dir / KOKORO_TTS_MODEL_FILE).stat().st_size >= _KOKORO_MIN_MODEL_BYTES
        and (model_dir / KOKORO_TTS_VOICES_FILE).is_file()
        and (model_dir / KOKORO_TTS_TOKENS_FILE).is_file()
        and (model_dir / "espeak-ng-data").is_dir()
        and (model_dir / "dict").is_dir()
    )


def is_local_tts_model_ready(models_dir: Path) -> bool:
    """只要双语 MeloTTS、极速 Matcha 或多说话人 Kokoro 任一本地离线 TTS 模型就绪即返回 True。"""
    return (
        is_melo_tts_model_ready(models_dir)
        or is_matcha_tts_model_ready(models_dir)
        or is_kokoro_tts_model_ready(models_dir)
    )


def _encode_float_pcm_to_wav_bytes(samples, sample_rate: int) -> bytes:
    """将 float32 [-1, 1] 单声道音频采样编码为标准 16-bit PCM WAV 字节流（零 FFmpeg 依赖）。"""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        raise VoiceServiceError("本地 Kokoro TTS 未生成有效音频采样")
    pcm = (np.clip(arr, -1.0, 1.0) * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def _resolve_kokoro_sid(voice_name: str | None) -> int:
    """将配置项中的音色名称映射为 Kokoro-v1.1-zh 说话人 ID（默认沉稳中文男声 zm_009）。"""
    raw = (voice_name or "").strip()
    if raw.isdigit():
        return int(raw)
    if raw.lower().startswith("sid:") and raw[4:].strip().isdigit():
        return int(raw[4:].strip())
    low = raw.lower()
    if any(k in low for k in ("xiaoxiao", "xiaoyi", "female", "zf_")):
        return DEFAULT_KOKORO_FEMALE_SID
    return DEFAULT_KOKORO_MALE_SID


def _get_sherpa_tts(models_dir: Path):
    """线程安全地获取或懒加载本地离线 TTS 单例（优先中英双语 MeloTTS，次选 Matcha / Kokoro）。

    说明：Windows 下 sherpa-onnx 依赖的 C++ `kaldifst` 对含中文字符的绝对路径打开 FST 文件会报错，
    因此在锁保护下短暂切换工作目录至模型目录，使用纯 ASCII 相对文件名初始化后立即恢复原目录。
    """
    global _CACHED_TTS, _CACHED_TTS_DIR, _CACHED_TTS_KIND, _CACHED_TTS_LEXICON
    use_melo = is_melo_tts_model_ready(models_dir)
    use_matcha = (not use_melo) and is_matcha_tts_model_ready(models_dir)
    target_kind = "melo" if use_melo else ("matcha" if use_matcha else "kokoro")
    resolved_dir = (
        get_melo_tts_model_dir(models_dir)
        if use_melo
        else (get_matcha_tts_model_dir(models_dir) if use_matcha else get_kokoro_tts_model_dir(models_dir))
    ).resolve()
    if _CACHED_TTS is not None and _CACHED_TTS_DIR == resolved_dir and _CACHED_TTS_KIND == target_kind:
        return _CACHED_TTS, _CACHED_TTS_KIND, _CACHED_TTS_LEXICON

    with _TTS_LOCK:
        if _CACHED_TTS is not None and _CACHED_TTS_DIR == resolved_dir and _CACHED_TTS_KIND == target_kind:
            return _CACHED_TTS, _CACHED_TTS_KIND, _CACHED_TTS_LEXICON
        if not is_sherpa_onnx_installed():
            raise VoiceServiceError("未安装 sherpa-onnx 依赖，无法启用本地离线语音合成")
        if not is_local_tts_model_ready(models_dir):
            raise VoiceServiceError(f"未检测到本地 TTS 模型目录：{resolved_dir}")

        import sherpa_onnx

        lex_words: set[str] | None = None
        old_cwd = os.getcwd()
        try:
            os.chdir(resolved_dir)
            if use_melo:
                # 中英双语 VITS MeloTTS：自带 19.5 万中英词表（RTF≈0.28，英文技术词清晰不吞词）
                lex_path = Path("lexicon.txt")
                if lex_path.is_file():
                    lex_words = {
                        ln.split()[0].lower()
                        for ln in lex_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                        if ln.strip()
                    }
                fsts = ",".join(
                    f
                    for f in ("phone.fst", "date.fst", "number.fst", "new_heteronym.fst")
                    if Path(f).is_file()
                )
                cfg = sherpa_onnx.OfflineTtsConfig(
                    model=sherpa_onnx.OfflineTtsModelConfig(
                        vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                            model=MELO_MODEL_FILE,
                            tokens="tokens.txt",
                            lexicon="lexicon.txt",
                            dict_dir="dict",
                        ),
                        num_threads=min(6, os.cpu_count() or 4),
                        debug=False,
                    ),
                    rule_fsts=fsts,
                )
            elif use_matcha:
                fsts = ",".join(
                    f for f in ("phone-zh.fst", "date-zh.fst", "number-zh.fst") if Path(f).is_file()
                )
                cfg = sherpa_onnx.OfflineTtsConfig(
                    model=sherpa_onnx.OfflineTtsModelConfig(
                        matcha=sherpa_onnx.OfflineTtsMatchaModelConfig(
                            acoustic_model=MATCHA_ACOUSTIC_FILE,
                            vocoder=MATCHA_VOCODER_FILE,
                            tokens="tokens.txt",
                            lexicon="lexicon.txt",
                            data_dir="espeak-ng-data",
                            dict_dir="dict" if Path("dict").is_dir() else "",
                        ),
                        num_threads=min(4, os.cpu_count() or 2),
                        debug=False,
                    ),
                    rule_fsts=fsts,
                )
            else:
                fsts = ",".join(
                    f for f in ("phone-zh.fst", "date-zh.fst", "number-zh.fst") if Path(f).is_file()
                )
                lexicon_files = ",".join(
                    f for f in ("lexicon-us-en.txt", "lexicon-zh.txt") if Path(f).is_file()
                )
                cfg = sherpa_onnx.OfflineTtsConfig(
                    model=sherpa_onnx.OfflineTtsModelConfig(
                        kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                            model=KOKORO_TTS_MODEL_FILE,
                            voices=KOKORO_TTS_VOICES_FILE,
                            tokens=KOKORO_TTS_TOKENS_FILE,
                            data_dir="espeak-ng-data",
                            dict_dir="dict",
                            lexicon=lexicon_files,
                        ),
                        num_threads=min(4, os.cpu_count() or 2),
                        debug=False,
                    ),
                    rule_fsts=fsts,
                )
            tts = sherpa_onnx.OfflineTts(cfg)
        finally:
            os.chdir(old_cwd)

        _CACHED_TTS = tts
        _CACHED_TTS_DIR = resolved_dir
        _CACHED_TTS_KIND = target_kind
        _CACHED_TTS_LEXICON = lex_words
        return tts, target_kind, lex_words


def synthesize_wav_with_sherpa_sync(
    text: str,
    models_dir: Path,
    *,
    sid: int = DEFAULT_KOKORO_MALE_SID,
    speed: float = 1.08,
) -> bytes:
    """在同步工作线程中调用本地双语 TTS（MeloTTS 优先 / Matcha / Kokoro）合成 WAV 字节流。"""
    tts, kind, lex_words = _get_sherpa_tts(models_dir)
    if kind in ("melo", "matcha"):
        safe_sid = 0
        spoken_text = _normalize_tech_english_for_tts(text, lex_words if kind == "melo" else None)
    else:
        max_sid = max(0, int(getattr(tts, "num_speakers", 1)) - 1)
        safe_sid = max(0, min(max_sid, int(sid)))
        spoken_text = text
    # 串行推理互斥锁：避免多句并发争抢 CPU 反而拉高首句出声延迟
    with _TTS_INFER_LOCK:
        audio = tts.generate(spoken_text, sid=safe_sid, speed=speed)
    return _encode_float_pcm_to_wav_bytes(audio.samples, audio.sample_rate)


def warmup_local_voice_background(models_dir: Path) -> None:
    """在后台守护线程预热本地 STT（Whisper / SenseVoice）与双语 TTS 单例，消除首轮冷加载耗时。"""
    if os.getenv("OFFERPILOT_FAST_TEST_EMBEDDINGS") == "1":
        return
    need_whisper = _CACHED_WHISPER is None and is_faster_whisper_installed() and is_whisper_model_ready(models_dir)
    need_stt = (not need_whisper) and _CACHED_RECOGNIZER is None and is_sherpa_onnx_installed() and is_sensevoice_model_ready(models_dir)
    need_tts = _CACHED_TTS is None and is_sherpa_onnx_installed() and is_local_tts_model_ready(models_dir)
    if not need_whisper and not need_stt and not need_tts:
        return

    def _run() -> None:
        if need_whisper:
            try:
                _get_whisper_model(models_dir)
            except Exception:  # noqa: BLE001
                pass
        elif need_stt:
            try:
                _get_sherpa_recognizer(models_dir)
            except Exception:  # noqa: BLE001
                pass
        if need_tts:
            try:
                _get_sherpa_tts(models_dir)
            except Exception:  # noqa: BLE001
                pass

    threading.Thread(target=_run, daemon=True, name="local-voice-warmup").start()


def warmup_sensevoice_background(models_dir: Path) -> None:
    """保留原函数名兼容调用，内部同时预热本地 STT 与双语 TTS。"""
    warmup_local_voice_background(models_dir)


def get_voice_runtime_status(db: Session, models_dir: Path) -> dict:
    """返回当前 STT/TTS 引擎配置及本地 Whisper/SenseVoice/MeloTTS 模型文件就绪状态。"""
    cfg = get_or_create_ai_config(db)
    engine_name = (
        "melo"
        if is_melo_tts_model_ready(models_dir)
        else (
            "matcha"
            if is_matcha_tts_model_ready(models_dir)
            else ("kokoro" if is_kokoro_tts_model_ready(models_dir) else "none")
        )
    )
    return {
        "stt_provider": cfg.stt_provider or "local_whisper",
        "tts_provider": cfg.tts_provider or "local_sherpa",
        "tts_voice": cfg.tts_voice or "zh-CN-YunxiNeural",
        "local_sherpa_installed": is_sherpa_onnx_installed(),
        "local_sherpa_model_ready": is_sensevoice_model_ready(models_dir),
        "local_whisper_installed": is_faster_whisper_installed(),
        "local_whisper_model_ready": is_whisper_model_ready(models_dir),
        "local_sherpa_tts_ready": is_local_tts_model_ready(models_dir),
        "local_sherpa_tts_engine": engine_name,
        "model_dir": str(get_whisper_model_dir(models_dir) if is_whisper_model_ready(models_dir) else get_sensevoice_model_dir(models_dir)),
    }


def strip_markdown_for_speech(text: str) -> str:
    """清理待朗读文本中的引用标签、代码块与 Markdown 符号，并截断至 1500 字以内。"""
    cleaned = re.sub(r"\[ref:\d+\]", "", text or "")
    # 同步剔除极简引用角标 [1]、[2]，避免 TTS 把“左方括号一右方括号”念出来
    cleaned = re.sub(r"\[\d+\]", "", cleaned)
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
    models_dir: Path | None = None,
) -> tuple[bytes, str]:
    """将文本合成为中文语音音频流：支持本地离线 Kokoro TTS、Edge-TTS（断连自动回退本地）及 OpenAI TTS。"""
    clean_text = strip_markdown_for_speech(text)
    if not clean_text:
        raise VoiceServiceError("待播报文本为空")

    cfg = get_or_create_ai_config(db)
    provider = cfg.tts_provider or "local_sherpa"
    voice = (voice_override or cfg.tts_voice or "zh-CN-YunxiNeural").strip()

    # 分支 1：本地离线 Kokoro INT8（断网可用、不受微软 Bing SSL/代理限制）
    if provider == "local_sherpa":
        if models_dir is None:
            raise VoiceServiceError("后端未配置本地语音模型目录（models_dir）")
        try:
            wav_bytes = await asyncio.to_thread(
                synthesize_wav_with_sherpa_sync,
                clean_text,
                models_dir,
                sid=_resolve_kokoro_sid(voice),
            )
            return wav_bytes, "audio/wav"
        except VoiceServiceError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise VoiceServiceError(f"本地 Kokoro 语音合成失败：{exc}") from exc

    # 分支 2：使用远程 OpenAI 兼容语音合成接口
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

    # 分支 3：微软 Edge-TTS；若因外网/SSL 失败且本地 Kokoro 已就绪，自动无感回退本地离线播报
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
    except Exception as exc:  # noqa: BLE001
        if models_dir is not None and is_sherpa_onnx_installed() and is_local_tts_model_ready(models_dir):
            wav_bytes = await asyncio.to_thread(
                synthesize_wav_with_sherpa_sync,
                clean_text,
                models_dir,
                sid=_resolve_kokoro_sid(voice),
            )
            return wav_bytes, "audio/wav"
        if isinstance(exc, VoiceServiceError):
            raise
        raise VoiceServiceError(f"Edge-TTS 语音合成失败，已降级文字模式：{exc}") from exc


async def transcribe_stt_audio(
    db: Session,
    secret_box,
    *,
    filename: str,
    content_bytes: bytes,
    content_type: str | None = None,
    models_dir: Path | None = None,
    prompt_hint: str = "",
) -> str:
    """将前端上传的录音文件转写为中文/中英混合文本；默认优先 Faster-Whisper 热词模式，可选 SenseVoice / Whisper API。"""
    if not content_bytes:
        raise VoiceServiceError("上传音频为空")
    cfg = get_or_create_ai_config(db)
    provider = cfg.stt_provider or "local_whisper"

    # 分支 1：用户在设置页显式选择了远程 OpenAI 兼容 Whisper API
    if provider == "whisper_api":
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
            text = _postprocess_tech_stt_text(str(resp.json().get("text") or "").strip())
            if not text:
                raise VoiceServiceError("未能从录音中识别到有效文字")
            return text
        except httpx.HTTPError as exc:
            raise VoiceServiceError(f"Whisper API 请求失败：{exc}") from exc

    if models_dir is None:
        raise VoiceServiceError("后端未配置本地语音模型目录（models_dir）")

    # 分支 2：本地 Faster-Whisper（small INT8 + 动态技术栈 initial_prompt，中英混读最准）
    use_whisper = provider == "local_whisper" or (
        provider != "local_sherpa" and is_faster_whisper_installed() and is_whisper_model_ready(models_dir)
    )
    if use_whisper and is_faster_whisper_installed() and is_whisper_model_ready(models_dir):
        try:
            text = await asyncio.to_thread(
                transcribe_wav_with_whisper_sync,
                content_bytes,
                models_dir,
                prompt_hint=prompt_hint,
            )
        except VoiceServiceError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise VoiceServiceError(f"本地 Faster-Whisper 语音识别失败：{exc}") from exc
        if not text:
            raise VoiceServiceError("未能听清有效语音，请靠近麦克风重试")
        return text

    # 分支 3：回退本地离线 SenseVoice-Small INT8 + 0ms 程序员术语纠偏
    try:
        raw_text = await asyncio.to_thread(transcribe_wav_with_sherpa_sync, content_bytes, models_dir)
        text = _postprocess_tech_stt_text(raw_text)
    except VoiceServiceError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise VoiceServiceError(f"本地 SenseVoice 语音识别失败：{exc}") from exc

    if not text:
        raise VoiceServiceError("未能听清有效语音，请靠近麦克风重试")
    return text
