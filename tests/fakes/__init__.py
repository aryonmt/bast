"""Hand-written test doubles for the ports. They live in ``tests`` and never in ``src``.

Rule: a fake is as strict as the real adapter (same validation, same errors) and fails
loudly when used wrongly (for example an exhausted script raises ``AssertionError``).
The contract tests in ``tests/integration/contract`` run one suite against each fake and
its real counterpart so the two cannot drift apart.
"""
