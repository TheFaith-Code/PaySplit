from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"  # development | production
    database_url: str = "sqlite:///./paysplit.db"
    jwt_secret: str = "dev-secret-change-me"
    jwt_expire_minutes: int = 60
    app_base_url: str = "http://localhost:8000"  # used in password-reset links
    password_reset_minutes: int = 30
    payment_provider: str = "mock"  # mock | paystack
    paystack_secret_key: str = ""
    kyc_provider: str = "mock"  # mock | dojah
    dojah_app_id: str = ""
    dojah_secret_key: str = ""
    dojah_base_url: str = "https://api.dojah.io"
    kyc_liveness_threshold: float = 50.0  # 0-100; Dojah passes above 50
    kyc_face_match_threshold: float = 80.0  # 0-100; BVN selfie confidence
    max_transfer_attempts: int = 3
    max_transfer_kobo: int = 200_000_000  # per transfer cap for verified tier (NGN 2,000,000)
    max_cycle_kobo: int = 1_000_000_000  # per cycle cap for verified tier (NGN 10,000,000)
    worker_poll_seconds: int = 60
    embedded_worker: bool = False  # run the scheduler inside the API process (free-tier hosting)
    cors_origins: str = "*"  # comma-separated list; "*" allows any browser origin
    auth_rate_limit_per_minute: int = 10  # per IP per auth endpoint; 0 disables
    auto_migrate: bool = True  # run `alembic upgrade head` on startup; false uses create_all (tests)
    allow_simulated_payin: bool = True  # sandbox pay-in endpoint; keep false for a real launch
    email_enabled: bool = False  # false in tests and local; true on the deployed service
    smtp_host: str = "smtp.zeptomail.com"
    smtp_port: int = 465
    smtp_use_ssl: bool = True
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = "noreply@talentnation.ai"
    mail_from_name: str = "PaySplit"


settings = Settings()
