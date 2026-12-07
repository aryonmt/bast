"""Closed catalogue of errors with stable machine-readable codes.

Every error raised on purpose by this project derives from ``BastError`` and carries a
``code`` that appears in the run status file and in the ``stage.failed`` trace event. New
codes are added here, never invented at the raise site.
"""

from typing import ClassVar


class BastError(Exception):
    """Base class of all deliberate project errors.

    Attributes:
        code: Stable upper-snake-case identifier of the error kind.
    """

    code: ClassVar[str] = "BAST_ERROR"


class DocumentEmptyError(BastError):
    """The submitted business document contains no usable text."""

    code: ClassVar[str] = "DOCUMENT_EMPTY"


class DocumentInvalidEncodingError(BastError):
    """The submitted business document is not valid UTF-8."""

    code: ClassVar[str] = "DOCUMENT_INVALID_ENCODING"


class DocumentTooLargeError(BastError):
    """The submitted business document exceeds the configured size limit."""

    code: ClassVar[str] = "DOCUMENT_TOO_LARGE"

    def __init__(self, size_bytes: int, limit_bytes: int) -> None:
        """Build the error message from the measured size and the limit.

        Args:
            size_bytes: Size of the rejected document in bytes.
            limit_bytes: Configured maximum size in bytes.
        """
        super().__init__(f"document is {size_bytes} bytes, limit is {limit_bytes} bytes")
        self.size_bytes = size_bytes
        self.limit_bytes = limit_bytes


class InvalidIdentifierError(BastError):
    """A run id, artifact name or similar identifier has an illegal shape."""

    code: ClassVar[str] = "INVALID_IDENTIFIER"


class RunNotFoundError(BastError):
    """No artifact exists for the requested run id or name."""

    code: ClassVar[str] = "RUN_NOT_FOUND"


class PipelineConfigurationError(BastError):
    """The stage registry and the supplied stage implementations disagree."""

    code: ClassVar[str] = "PIPELINE_CONFIGURATION_INVALID"


class DocumentTooDeeplyNestedError(BastError):
    """The document nests deeper than the parser can read without losing content.

    Past the limit the parser stops building structure, so the rest of the document would
    vanish without a block, an event or an error. Failing loudly keeps that from happening.
    """

    code: ClassVar[str] = "DOCUMENT_TOO_DEEPLY_NESTED"

    def __init__(self, depth: int, limit: int) -> None:
        """Build the message from the measured depth and the limit.

        Args:
            depth: Nesting depth of the document.
            limit: Depth at which the document is rejected.
        """
        super().__init__(f"document nests {depth} levels deep, at or beyond the limit of {limit}")
        self.depth = depth
        self.limit = limit


class Stage2DocumentMismatchError(BastError):
    """Stage 2 received source blocks from a different run."""

    code: ClassVar[str] = "STAGE2_DOCUMENT_MISMATCH"


class Stage3DocumentMismatchError(BastError):
    """Stage 3 inputs ``blocks.json`` and ``model.json`` belong to different runs or documents."""

    code: ClassVar[str] = "STAGE3_DOCUMENT_MISMATCH"


class OpenApiMissingError(BastError):
    """A target run was started without a usable OpenAPI document."""

    code: ClassVar[str] = "OPENAPI_MISSING"


class OpenApiExternalRefError(BastError):
    """An OpenAPI document contains an external ``$ref`` outside the local document."""

    code: ClassVar[str] = "OPENAPI_EXTERNAL_REF"
