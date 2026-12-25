"""本地密钥管理与敏感凭据（API Key）对称加解密模块。

职责：
1. 基于 `cryptography.fernet.Fernet` 对存入 SQLite 的第三方 API Key（LLM 与 Embedding）进行对称加密与解密。
2. 自动生成并持久化本地 `.secret.key` 主密钥文件，与数据库文件分离存放（备份时也会刻意排除 `.secret.key`）。
3. 提供前端展示用的 API Key 脱敏函数 `mask_api_key`。

上下游调用关系：
- 上游：`app.main.create_app` 初始化 `SecretBox` 单例；`app.core.router` 和 `app.core.ai_service` 调用加解密与脱敏。
- 下游：依赖本地文件系统的 `.secret.key` 与 `cryptography` 库。
"""

from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken


class SecretBox:
    """基于 Fernet 对称加密的密钥容器，负责敏感配置的落盘加密与安全读取。"""

    def __init__(self, key_path: Path) -> None:
        """初始化 SecretBox，如密钥文件不存在则自动生成新密钥。

        参数：
            key_path: 本地 Fernet 密钥文件路径（通常为 `data/.secret.key`）。
        """
        self.key_path = key_path
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        """加载本地已有密钥；首次运行缺失密钥时自动生成并写入磁盘。"""
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        if self.key_path.exists():
            # strip() 去除可能被编辑器或换行符引入的空白，避免 Fernet 校验 base64 长度失败
            return self.key_path.read_bytes().strip()
        key = Fernet.generate_key()
        self.key_path.write_bytes(key)
        return key

    def encrypt(self, plaintext: str) -> str:
        """将明文字符串加密为 UTF-8 密文；空字符串直接返回空串，避免写入无意义密文。"""
        if not plaintext:
            return ""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        """将 Fernet 密文解密为明文；空串直接返回空串，密文损坏或密钥不匹配时抛 `InvalidToken`。"""
        if not ciphertext:
            return ""
        return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")

    def safe_decrypt(self, ciphertext: str) -> str:
        """安全解密密文：若密钥已轮换（如恢复备份后）或密文无效，静默返回空串而不阻断业务。"""
        try:
            return self.decrypt(ciphertext)
        except InvalidToken:
            return ""


def mask_api_key(plaintext: str) -> str:
    """对明文 API Key 做前端展示脱敏（保留前 3 位与后 4 位，中间用圆点遮盖）。"""
    if not plaintext:
        return ""
    # 密钥过短时不暴露首尾明文，全部遮盖
    if len(plaintext) <= 8:
        return "•" * len(plaintext)
    prefix = plaintext[:3]
    suffix = plaintext[-4:]
    return f"{prefix}••••••••{suffix}"
