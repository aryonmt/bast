"""LLM adapters: vendor SDKs or REST clients behind the ``LlmProvider`` port.

Layer: ``adapters``. Depends on ``ports``, ``domain`` and ``kernel`` plus its HTTP client.
Nothing outside this package imports an LLM vendor.
"""
