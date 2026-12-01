from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./data/askwise.db"
    # Qdrant: local file mode by default, ":memory:" in tests, or a Qdrant Cloud URL in production
    qdrant_path: str = "./data/qdrant"
    qdrant_url: str | None = None
    qdrant_api_key: str | None = None
    collection: str = "askwise_chunks"

    # Any OpenAI-compatible endpoint (Groq free tier by default; Gemini/OpenRouter also work).
    # Without LLM_API_KEY the assistant still answers with cited excerpts and the booking form still works.
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str = ""
    llm_model: str = "llama-3.3-70b-versatile"
    llm_timeout: float = 60
    vision_model: str | None = None  # e.g. meta-llama/llama-4-scout-17b-16e-instruct on Groq

    embed_backend: str = "fastembed"  # "hash" for offline tests
    embed_model: str = "BAAI/bge-small-en-v1.5"

    jwt_secret: str = "dev-only-change-me"
    seed_demo: bool = True
    demo_email: str = "demo@askwise.app"
    demo_password: str = "demo1234"

    max_upload_mb: float = 2
    max_docs_per_workspace: int = 12
    chat_rate_per_min: int = 20
    retrieve_k: int = 6
    context_char_budget: int = 9000


settings = Settings()
