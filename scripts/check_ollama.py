"""
Sends a short request to the local Ollama model
python scripts/check_ollama.py [model] (default: qwen3:8b)
"""

import sys
import time

from openai import OpenAI

model = sys.argv[1] if len(sys.argv) > 1 else "qwen3:8b"
client = OpenAI(base_url="http://localhost:11434/v1", api_key="ollama", timeout=120, max_retries=0)
t0 = time.perf_counter()
response = client.chat.completions.create(
    model=model,
    messages=[{"role": "user", "content": "Reply with: Ollama is connected."}],
    stream=False,
)
print(response.choices[0].message.content)
print(f"{time.perf_counter() - t0:.1f} s, usage: {response.usage}")