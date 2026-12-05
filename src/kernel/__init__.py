"""Shared kernel: the lowest layer, free of I/O and of every third-party SDK.

Layer: ``kernel`` (lowest). Depends on: Python standard library and ``pydantic`` only.
Nothing in this package may import ``domain``, ``ports``, ``modules``, ``adapters`` or
``entrypoints`` (enforced by import-linter).

Contents:
    ids: run id, block id and artifact-name helpers.
    hashing: SHA-256 helpers and the canonical JSON form of stored artifacts.
    errors: closed catalogue of domain errors with stable error codes.
    redaction: secret redaction applied to trace events and stored documents.
    trace_events: the ``TraceEvent`` record and the ``EventName`` catalogue.
"""
