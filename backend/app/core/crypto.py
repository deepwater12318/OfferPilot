from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken


class SecretBox:
    def __init__(self, key_path: Path) -> None:
        self.key_path = key_path
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        if self.key_path.exists():
            return self.key_path.read_bytes().strip()
        key = Fernet.generate_key()
        self.key_path.write_bytes(key)
        return key

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            return ""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        if not ciphertext:
            return ""
        return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")

    def safe_decrypt(self, ciphertext: str) -> str:
        """Decrypt ciphertext, returning an empty string if the key rotated or token is invalid."""
        try:
            return self.decrypt(ciphertext)
        except InvalidToken:
            return ""


def mask_api_key(plaintext: str) -> str:
    if not plaintext:
        return ""
    if len(plaintext) <= 8:
        return "•" * len(plaintext)
    prefix = plaintext[:3]
    suffix = plaintext[-4:]
    return f"{prefix}••••••••{suffix}"
