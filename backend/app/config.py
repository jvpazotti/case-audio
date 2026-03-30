from pydantic_settings import BaseSettings
from pathlib import Path
from dotenv import load_dotenv
import os
load_dotenv(Path(__file__).parent.parent.parent / ".env")

class Settings(BaseSettings):
    DATABASE_URL: str = "sqlite:///./data/transcriptions.db"
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    UPLOAD_DIR: str = "./uploads"
    WHISPER_MODEL: str = "base"
    MAX_FILE_SIZE_MB: int = 100

    model_config = {"env_file": ".env"}


settings = Settings()
