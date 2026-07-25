#Design decision: default provider is Ollama (local), selected via the LLM_PROVIDER env var ("ollama" or "groq", default "ollama").
#Groq remains fully supported (LLM_PROVIDER=groq) for anyone who wants faster, higher-quality runs and has quota available -- see README for setup.


import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()  # reads .env in the project root if present

PROVIDER = os.environ.get("LLM_PROVIDER", "ollama").lower()

if PROVIDER == "ollama":
    MODEL_NAME = os.environ.get("OLLAMA_MODEL", "llama3.1")
    _BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    _API_KEY = "ollama"  # Ollama ignores this, but the SDK requires a non-empty string
elif PROVIDER == "groq":
    MODEL_NAME = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
    _BASE_URL = "https://api.groq.com/openai/v1"
    _API_KEY = os.environ.get("GROQ_API_KEY")
else:
    raise RuntimeError(f"Unknown LLM_PROVIDER: {PROVIDER!r}. Use 'groq' or 'ollama'.")


def get_client() -> OpenAI:
    if PROVIDER == "groq" and not _API_KEY:
        raise RuntimeError(
            "GROQ_API_KEY not set. Create a .env file with "
            "GROQ_API_KEY=your-key-here, or export it as an environment variable. "
            "Get a free key at https://console.groq.com/keys"
        )
    return OpenAI(base_url=_BASE_URL, api_key=_API_KEY)
