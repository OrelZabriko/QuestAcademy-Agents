"""ask() sends a prompt to Gemini, Claude or OpenAI. strip_fences() cleans the answer."""

import os
import re
import time
from pathlib import Path

import anthropic
import openai
from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

# Load the .env that sits next to this file, wherever the script is run from.
# override=True: the values in .env win over variables already set on the computer.
load_dotenv(Path(__file__).resolve().parent / ".env", override=True)

# provider name -> (env var with the API key, env var with the model name)
ENV_VARS = {
    "gemini": ("GEMINI_API_KEY", "GEMINI_MODEL"),
    "claude": ("ANTHROPIC_API_KEY", "CLAUDE_MODEL"),
    "openai": ("OPENAI_API_KEY", "OPENAI_MODEL"),
}

# How many seconds to wait after each failed try, when the error is temporary.
# Two waits = up to 3 tries in total.
WAITS = [10, 30]

# Claude can also send an error in the middle of an answer. Then the HTTP status
# is still 200, and only the error type says what happened.
CLAUDE_TEMPORARY_TYPES = {"overloaded_error", "api_error", "rate_limit_error", "timeout_error"}


def ask(
    prompt: str, system: str = "", provider: str | None = None, agent: str | None = None
) -> str:
    """Send one prompt and return the answer as text.

    provider: "gemini", "claude" or "openai". If not given, .env decides.
    agent: the name of the agent that asks. Then .env can have settings only for it:
        LLM_PROVIDER_<AGENT> is used before LLM_PROVIDER, and
        LLM_MODEL_<AGENT> is used before the normal model of the provider.
        Both are ignored if provider is given.
    After a temporary server or rate-limit error it waits and tries again, up to
    3 tries in total. Any other error is raised immediately.
    """
    agent_model_name = None  # the variable with this agent's own model, if it has one
    provider_name = "LLM_PROVIDER"
    if not provider:
        if agent and _env(f"LLM_PROVIDER_{agent.upper()}"):
            provider_name = f"LLM_PROVIDER_{agent.upper()}"
        if agent and _env(f"LLM_MODEL_{agent.upper()}"):
            agent_model_name = f"LLM_MODEL_{agent.upper()}"
        provider = _env(provider_name)
    provider = provider.strip().lower()
    if provider not in ENV_VARS:
        raise ValueError(
            f"Unknown provider '{provider}'. Set {provider_name} in .env to one of: "
            + ", ".join(ENV_VARS)
        )

    key_name, model_name = ENV_VARS[provider]
    model_name = agent_model_name or model_name
    api_key = _read_env(key_name, provider)
    model = _read_env(model_name, provider)

    ask_provider = {"gemini": _ask_gemini, "claude": _ask_claude, "openai": _ask_openai}[provider]
    for wait in [*WAITS, None]:  # None = the last try, nothing to wait for
        try:
            answer = ask_provider(prompt, system, api_key, model)
            break
        except Exception as error:
            if wait is None or not _is_temporary(error):
                raise
            print(
                f"{provider} has a temporary problem ({type(error).__name__}), "
                f"trying again in {wait} seconds..."
            )
            time.sleep(wait)

    if not answer:
        raise RuntimeError(f"{provider} ({model}) returned an empty answer.")
    return answer


def strip_fences(text: str) -> str:
    """Remove the ```json ... ``` wrapper that models often add around JSON."""
    text = text.strip()
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    return match.group(1) if match else text


def _is_temporary(error: Exception) -> bool:
    """True for a server error (5xx) or a rate limit (429). Trying again can help."""
    if isinstance(error, genai_errors.APIError):
        status = error.code
    elif isinstance(error, anthropic.APIStatusError):
        if getattr(error, "type", None) in CLAUDE_TEMPORARY_TYPES:
            return True
        status = error.status_code
    elif isinstance(error, openai.APIStatusError):
        # OpenAI also sends 429 when there is no credit left. Waiting will not help.
        if error.code == "insufficient_quota":
            return False
        status = error.status_code
    else:
        return False
    return status == 429 or status >= 500


def _env(name: str) -> str:
    """Read a variable. The result is empty if it is missing or has no value."""
    return (os.getenv(name) or "").strip()


def _read_env(name: str, provider: str) -> str:
    """Read a required variable, or stop with a clear message."""
    value = _env(name)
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
    # max_retries=0: ask() does the retries, so the library must not add its own
    client = anthropic.Anthropic(api_key=api_key, max_retries=0)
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
    # max_retries=0: ask() does the retries, so the library must not add its own
    client = openai.OpenAI(api_key=api_key, max_retries=0)
    response = client.responses.create(
        model=model,
        instructions=system or None,
        input=prompt,
    )
    return response.output_text
