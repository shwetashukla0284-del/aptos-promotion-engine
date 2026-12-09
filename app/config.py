from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="APP_")

    database_url: str = "sqlite:///./promotion_engine.db"
    optimizer_node_budget: int = 20_000
    rule_cache_enabled: bool = True


settings = Settings()
