"""应用全局配置与本地数据目录管理模块。

职责：
1. 基于 Pydantic Settings 管理服务监听地址、端口及本地统一数据目录 `data/`。
2. 提供数据库、密钥文件、上传/导出/备份、浏览器配置、向量库、Git 仓库和本地模型目录的只读路径属性。
3. 在应用启动与备份前确保所有必需子目录均已创建。

上下游调用关系：
- 上游：`app.main.create_app` 在初始化应用时构造 `Settings` 并挂载到 `app.state.settings`。
- 下游：`app.core.health_service`、`app.boss.worker` 等模块读取目录路径与环境变量配置（前缀 `OFFERPILOT_`）。
"""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用运行时配置类，支持通过 `OFFERPILOT_` 前缀环境变量覆盖默认值。"""

    # 忽略未在模型中声明的多余环境变量，避免部署环境注入额外变量导致启动校验失败
    model_config = SettingsConfigDict(env_prefix="OFFERPILOT_", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    # 默认将所有持久化数据收敛到项目根目录下的 data/，方便本地一键备份与迁移
    data_dir: Path = Path(__file__).resolve().parents[2] / "data"

    @property
    def db_path(self) -> Path:
        """返回 SQLite 主数据库文件路径。"""
        return self.data_dir / "offerpilot.db"

    @property
    def secret_key_path(self) -> Path:
        """返回用于加解密 API Key 的本地 Fernet 密钥文件路径。"""
        return self.data_dir / ".secret.key"

    @property
    def uploads_dir(self) -> Path:
        """返回用户上传原始文件（如简历 PDF/DOCX）的存储目录。"""
        return self.data_dir / "uploads"

    @property
    def exports_dir(self) -> Path:
        """返回导出产物（如渲染后的简历 PDF/长图）的存储目录。"""
        return self.data_dir / "exports"

    @property
    def backups_dir(self) -> Path:
        """返回系统全量备份压缩包（ZIP）的存储目录。"""
        return self.data_dir / "backups"

    @property
    def browser_profiles_dir(self) -> Path:
        """返回 Playwright 自动化浏览器持久化用户配置目录（用于保留登录态）。"""
        return self.data_dir / "browser_profiles"

    @property
    def lancedb_dir(self) -> Path:
        """返回本地 LanceDB 向量索引存储目录。"""
        return self.data_dir / "lancedb"

    @property
    def repos_dir(self) -> Path:
        """返回拉取或分析的代码仓库本地缓存目录。"""
        return self.data_dir / "repos"

    @property
    def models_dir(self) -> Path:
        """返回本地 Embedding / Reranker 模型文件缓存目录。"""
        return self.data_dir / "models"

    def ensure_dirs(self) -> None:
        """确保数据根目录及全部业务子目录均存在（幂等创建）。"""
        for path in (
            self.data_dir,
            self.uploads_dir,
            self.exports_dir,
            self.backups_dir,
            self.browser_profiles_dir,
            self.lancedb_dir,
            self.repos_dir,
            self.models_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
