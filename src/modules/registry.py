"""Stage registry: ``ALL_STAGES`` is the single source of stage names.

Unimplemented stages stay in the registry with ``implemented=False``. The runner reports each
of them as ``stage.skipped`` with its reason, never silently.
"""

from dataclasses import dataclass

NOT_IMPLEMENTED_REASON = "not_implemented: tasks {tasks} pending"


@dataclass(frozen=True, slots=True)
class StageSpec:
    """Static description of one pipeline stage."""

    number: int
    name: str
    module: str
    title: str
    tasks: tuple[str, ...]
    implemented: bool = False

    @property
    def skip_reason(self) -> str:
        """Why the stage is skipped (only meaningful when ``implemented`` is false)."""
        return NOT_IMPLEMENTED_REASON.format(tasks=",".join(self.tasks))


ALL_STAGES: tuple[StageSpec, ...] = (
    StageSpec(
        1,
        "s01_ingest",
        "doc_analysis",
        "Read the document into numbered blocks",
        ("T03",),
        implemented=True,
    ),
    StageSpec(
        2,
        "s02_extract",
        "doc_analysis",
        "Extract the business model",
        ("T04", "T05"),
        implemented=True,
    ),
    StageSpec(
        3,
        "s03_structural_check",
        "doc_analysis",
        "Structural check and coverage",
        ("T05", "T06"),
        implemented=True,
    ),
    StageSpec(
        4, "s04_semantic_judge", "doc_analysis", "Semantic judge", ("T05",), implemented=True
    ),
    StageSpec(
        5,
        "s05_matrix",
        "doc_analysis",
        "Authorization matrix",
        ("T04", "T10"),
        implemented=True,
    ),
    StageSpec(
        6,
        "s06_system_map",
        "scenario_gen",
        "System map",
        ("T10", "T12"),
        implemented=True,
    ),
    StageSpec(
        7,
        "s07_objectives",
        "scenario_gen",
        "Test objectives",
        ("T07", "T08", "T09", "T10"),
        implemented=True,
    ),
    StageSpec(
        8,
        "s08_agent_loop",
        "execution",
        "Tester agent loop",
        ("T11", "T12", "T13", "T14"),
        implemented=True,
    ),
    StageSpec(
        9,
        "s09_adjudicator",
        "result_analysis",
        "Adjudication by evidence",
        ("T15",),
        implemented=True,
    ),
    StageSpec(
        10,
        "s10_report",
        "result_analysis",
        "Report and gate status",
        ("T16",),
        implemented=True,
    ),
)

STAGE_NAMES: tuple[str, ...] = tuple(spec.name for spec in ALL_STAGES)
