# NVIDIA Nemotron Setup Guide

A simple, zero-fluff guide to calling NVIDIA Nemotron models using Python and the official OpenAI SDK.

---

## 1. Prerequisites & Installation

Nemotron is hosted on NVIDIA NIM and uses an OpenAI-compatible API endpoint.

```bash
pip install openai
```

---

## 2. Get Your API Key

1. Go to [build.nvidia.com](https://build.nvidia.com).
2. Choose a Nemotron model (e.g. `nvidia/nemotron-3.5-lightning-30b-a3b` or `nvidia/llama-3.1-nemotron-70b-instruct`).
3. Generate your API key (starts with `nvapi-...`).
4. Set it in your environment:

**Windows (PowerShell):**
```powershell
$env:NVIDIA_API_KEY="nvapi-your-key-here"
```

**Linux / macOS:**
```bash
export NVIDIA_API_KEY="nvapi-your-key-here"
```

---

## 3. Minimal Python Call

Create a file named `call_nemotron.py`:

```python
import os
from openai import OpenAI

# 1. Initialize the client with NVIDIA base URL
client = OpenAI(
    base_url="https://integrate.api.nvidia.com/v1",
    api_key=os.environ.get("NVIDIA_API_KEY"),
)

# 2. Call the Nemotron model
response = client.chat.completions.create(
    model="nvidia/nemotron-3.5-lightning-30b-a3b",
    messages=[
        {"role": "system", "content": "You are a concise, helpful assistant."},
        {"role": "user", "content": "Explain quantum computing in two sentences."}
    ],
    temperature=0.2,
    max_tokens=1024,
)

# 3. Print the answer
print(response.choices[0].message.content)
```

Run it:
```bash
python call_nemotron.py
```

---

## 4. Streaming Response (Real-Time Text)

For chat apps or real-time CLI output:

```python
import os
from openai import OpenAI

client = OpenAI(
    base_url="https://integrate.api.nvidia.com/v1",
    api_key=os.environ.get("NVIDIA_API_KEY"),
)

stream = client.chat.completions.create(
    model="nvidia/nemotron-3.5-lightning-30b-a3b",
    messages=[{"role": "user", "content": "Write a short poem about coding."}],
    stream=True,
)

for chunk in stream:
    token = chunk.choices[0].delta.content or ""
    print(token, end="", flush=True)
print()
```

---

## 5. Reasoning / Thinking Mode (Optional)

For Nemotron reasoning/lightning models that support internal chain-of-thought:

```python
response = client.chat.completions.create(
    model="nvidia/nemotron-3.5-lightning-30b-a3b",
    messages=[{"role": "user", "content": "Solve this riddle: What has keys but can't open locks?"}],
    temperature=1.0,
    extra_body={
        "chat_template_kwargs": {"enable_thinking": True},
        "reasoning_budget": 4096
    }
)
print(response.choices[0].message.content)
```

---

## 6. Using in KLAUSE

In KLAUSE, Nemotron is configured in your `.env` or `config.yaml`:

```env
# .env
AI_PROVIDER=nvidia
NVIDIA_API_KEY=nvapi-...
NVIDIA_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b
```
