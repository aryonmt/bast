"""Adapters: the only layer that talks to the outside world (files, clock, randomness).

Layer: ``adapters``. Depends on: ``ports``, ``domain``, ``kernel`` and third-party SDKs.
It must not import ``modules`` or ``entrypoints``. The sub-packages are independent of each
other; the composition root (``entrypoints.bootstrap``) wires them together.

Sub-packages: ``storage`` (atomic writes and the JSON run folders), ``observability`` (the
``trace.jsonl`` sink). ``system`` holds the real clock and id source. Test doubles live in
``tests/fakes``, never here.
"""
