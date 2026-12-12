from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./paysplit.db"
    jwt_secret: str = "dev-secret-change-me"
    jwt_expire_minutes: int = 60
    payment_provider: str = "mock"  # mock | paystack
    paystack_secret_key: str = ""
    max_transfer_attempts: int = 3
    worker_poll_seconds: int = 60
    embedded_worker: bool = False  # run the scheduler inside the API process (free-tier hosting)
    cors_origins: str = "*"  # comma-separated list; "*" allows any browser origin
    auth_rate_limit_per_minute: int = 10  # per IP per auth endpoint; 0 disables
    auto_migrate: bool = True  # run `alembic upgrade head` on startup; false uses create_all (tests)


settings = Settings()
