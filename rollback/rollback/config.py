from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """All settings come from environment variables. See .env.example."""

    # Each shop slot writes its own file here: a.log and b.log.
    shop_log_dir: Path = Path("../logs")
    # Holds "a" or "b". The proxy reads it on every visit, see proxy/caddy.json.
    live_slot_file: Path = Path("/live/slot")
    db_file: Path = Path("rollback.db")

    # Sent as "Authorization: Bearer <key>". An empty key refuses everyone.
    deploy_key: str = ""
    owner_key: str = ""

    # When is a version failing, and how long do we watch a new one? Watching ends this many
    # seconds after enough visits have worked. A version nobody has used is not known to be good.
    watch_seconds: int = 600
    min_visits: int = 20
    window_seconds: int = 60
    min_errors: int = 5
    min_error_rate: float = 0.2
    max_health_failures: int = 3

    # Only the LLM code may assume a specific provider.
    llm_model: str = ""
    llm_base_url: str = ""
    llm_api_key: str = ""

    # The public repo the shop is deployed from, as "owner/name".
    github_repo: str = ""


settings = Settings()
