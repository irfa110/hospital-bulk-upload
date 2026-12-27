from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    directory_url: str = "https://hospital-directory.onrender.com"
    # Render puts idle free services to sleep, so the first call can take a while.
    directory_timeout: float = 60
    max_concurrent_requests: int = 10
    max_attempts: int = 3
    retry_delay: float = 1
    max_csv_rows: int = 20
    max_csv_bytes: int = 1_000_000
    max_stored_batches: int = 500


settings = Settings()
