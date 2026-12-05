"""Pipeline modules: stage implementations and the runner that executes them.

Layer: ``modules`` (application logic). Depends on: ``ports``, ``domain`` and ``kernel``.
It must not import ``adapters`` or ``entrypoints``.

Contents:
    stage: the ``Stage`` protocol and ``StageContext`` shared by all stages.
    registry: ``ALL_STAGES``, the single source of stage names.
    tracer: ``Tracer``, which turns runner facts into redacted trace events.
    pipeline: ``PipelineRunner`` executing the registry in order.
    doc_analysis: stage 1 (ingest); stages 2-5 follow.
"""
