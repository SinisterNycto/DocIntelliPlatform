def test_llm_defaults_to_local_ollama():
    from app.core.config import Settings

    defaults = Settings(_env_file=None)

    assert defaults.LLM_PROVIDER == "openai_compatible"
    assert defaults.LLM_BASE_URL == "http://localhost:11434/v1"
    assert defaults.LLM_MODEL == "llama3.1:8b"
