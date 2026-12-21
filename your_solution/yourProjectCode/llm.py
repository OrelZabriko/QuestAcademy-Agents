"""ask() sends a prompt to Gemini, Claude or OpenAI. strip_fences() cleans the answer."""

import os
import re
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from google import genai
from google.genai import types
from openai import OpenAI

# Load the .env that sits next to this file, wherever the script is run from.
# override=True: the values in .env win over variables already set on the computer.
load_dotenv(Path(__file__).resolve().parent / ".env", override=True)

# provider name -> (env var with the API key, env var with the model name)
ENV_VARS = {
    "gemini": ("GEMINI_API_KEY", "GEMINI_MODEL"),
    "claude": ("ANTHROPIC_API_KEY", "CLAUDE_MODEL"),
    "openai": ("OPENAI_API_KEY", "OPENAI_MODEL"),
}


def ask(prompt: str, system: str = "", provider: str | None = None) -> str:
    """Send one prompt and return the answer as text.

    provider: "gemini", "claude" or "openai". If not given, LLM_PROVIDER is used.
    """
    provider = (provider or os.getenv("LLM_PROVIDER") or "").strip().lower()
    if provider not in ENV_VARS:
        raise ValueError(
            f"Unknown provider '{provider}'. Set LLM_PROVIDER in .env to one of: "
            + ", ".join(ENV_VARS)
        )

    key_name, model_name = ENV_VARS[provider]
    api_key = _read_env(key_name, provider)
    model = _read_env(model_name, provider)

    if provider == "gemini":
        answer = _ask_gemini(prompt, system, api_key, model)
    elif provider == "claude":
        answer = _ask_claude(prompt, system, api_key, model)
    else:
        answer = _ask_openai(prompt, system, api_key, model)

    if not answer:
        raise RuntimeError(f"{provider} ({model}) returned an empty answer.")
    return answer


def strip_fences(text: str) -> str:
    """Remove the ```json ... ``` wrapper that models often add around JSON."""
    text = text.strip()
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    return match.group(1) if match else text


def _read_env(name: str, provider: str) -> str:
    """Read a required variable, or stop with a clear message."""
    value = (os.getenv(name) or "").strip()
    if not value:
        raise RuntimeError(
            f"{name} is missing. Add it to the .env file next to llm.py "
            f"to use the provider '{provider}'."
        )
    return value


def _ask_gemini(prompt: str, system: str, api_key: str, model: str) -> str | None:
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(system_instruction=system or None),
    )
    return response.text


def _ask_claude(prompt: str, system: str, api_key: str, model: str) -> str:
    client = anthropic.Anthropic(api_key=api_key)
    # Streaming avoids a timeout on long answers. We still wait for the full message.
    with client.messages.stream(
        model=model,
        max_tokens=64000,  # upper limit for thinking + answer
        system=system or anthropic.omit,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        message = stream.get_final_message()
    # The answer is a list of blocks (thinking, text...). Keep only the text.
    return "".join(block.text for block in message.content if block.type == "text")


def _ask_openai(prompt: str, system: str, api_key: str, model: str) -> str:
    client = OpenAI(api_key=api_key)
    response = client.responses.create(
        model=model,
        instructions=system or None,
        input=prompt,
    )
    return response.output_text
