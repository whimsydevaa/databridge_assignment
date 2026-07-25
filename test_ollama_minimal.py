"""
Minimal single-call test -- just checks if Ollama responds at all, before
running the full nl_to_sql test. Run with:
    python3 test_ollama_minimal.py

Requires `ollama serve` running and the model pulled (e.g. `ollama pull llama3.1`).
"""

from app.llm_client import get_client, MODEL_NAME

client = get_client()
response = client.chat.completions.create(
    model=MODEL_NAME,
    messages=[{"role": "user", "content": "Say 'hello' and nothing else."}],
)
print("SUCCESS:", response.choices[0].message.content)
