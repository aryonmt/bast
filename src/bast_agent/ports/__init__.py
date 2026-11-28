"""Ports: ``typing.Protocol`` interfaces, one capability each.

Layer: ``ports``. Depends on: ``domain`` and ``kernel`` only. Implementations live in
``adapters`` (real) and ``tests/fakes`` (test doubles); the runner and the stages receive
them through constructor injection and never import an adapter.

Ports: ``RunStore``, ``TraceSink``, ``Clock``, ``IdSource``.
"""
