"""Groq is OpenAI-compatible; alias the OpenAI adapter with a different name."""
from .openai import OpenAIAdapter


class GroqAdapter(OpenAIAdapter):
    name = "groq"
