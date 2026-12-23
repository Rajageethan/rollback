from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """All settings come from environment variables. See .env.example."""

    # Each shop slot writes its own file here: a.log and b.log.
    shop_log_dir: Path = Path("../logs")
    proxy_admin_url: str = "http://proxy:2019"
    db_file: Path = Path("rollback.db")

    # Sent as "Authorization: Bearer <key>". An empty key refuses everyone.
    deploy_key: str = ""
    owner_key: str = ""

    # When is a version failing, and how long after a deploy do we roll back?
    watch_seconds: int = 600
    window_seconds: int = 60
    min_errors: int = 5
    min_error_rate: float = 0.2
    max_health_failures: int = 3

    # The LLM provider is undecided, so nothing may assume a specific one.
    llm_model: str = ""
    llm_base_url: str = ""
    llm_api_key: str = ""


settings = Settings()
