"""DeepSeek chat calls (OpenAI-compatible API) with timeout, retries and Stop.

Thinking: off by default (fast, cheap). The loop turns it on after failures:
effort 'low' after one bad turn, 'high' after more.
"""
import os

import openai
from dotenv import load_dotenv
from openai import OpenAI

from agent import stop

RETRYABLE = (openai.APITimeoutError, openai.APIConnectionError, openai.RateLimitError,
             openai.InternalServerError)


class LLM:
    def __init__(self, config):
        load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
        key = os.environ.get("DEEPSEEK_API_KEY")
        if not key:
            raise RuntimeError("DEEPSEEK_API_KEY is missing from .env")
        self.client = OpenAI(api_key=key, base_url=config.base_url, timeout=config.api_timeout, max_retries=0)
        self.model = config.model
        self.retries = config.api_retries

    def chat(self, messages, tools, effort=None):
        """One model call. effort None = no thinking, else 'low' or 'high'."""
        kwargs = {"model": self.model, "messages": messages}
        if tools:
            kwargs["tools"] = tools
        if effort:
            kwargs["extra_body"] = {"thinking": {"type": "enabled"}}
            kwargs["reasoning_effort"] = effort
        else:
            kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
        for attempt in range(self.retries + 1):
            try:
                return stop.call_with_stop(lambda: self.client.chat.completions.create(**kwargs))
            except RETRYABLE:
                if attempt == self.retries:
                    raise
                stop.sleep(2 ** attempt)  # 1, 2, 4 seconds
            except openai.BadRequestError:
                if not effort:
                    raise
                return self.chat(messages, tools, None)  # thinking rejected: try once without it
