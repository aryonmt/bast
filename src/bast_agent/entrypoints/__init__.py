"""Entrypoints: everything that starts the program (CLI, REST API) and wires it together.

Layer: ``entrypoints`` (top). May import every other layer.

Modules:
    settings: ``Settings`` (pydantic-settings), the only reader of the environment.
    bootstrap: composition root; the only place that builds adapters and wires ports.
    cli: the ``bast`` command (``run-demo``).
    api: FastAPI application factory (``/healthz`` only for now).
"""
