"""Build the merged BA document and OpenAPI reference artifacts."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from app.main import app  # noqa: E402 - adds standalone app root for artifact generation


def build_business_document() -> None:
    """Merge the separated Persian BA documents."""
    sources = sorted((ROOT / "docs" / "ba").glob("[0-9][0-9]_*.md"))
    content = "\n\n---\n\n".join(
        path.read_text(encoding="utf-8").rstrip() for path in sources
    )
    destination = ROOT / "docs" / "ba" / "land_survey_ba_full.md"
    destination.write_text(content + "\n", encoding="utf-8")


def build_api_artifacts() -> None:
    """Write the app's OpenAPI schema and a compact endpoint index."""
    schema = app.openapi()
    api_dir = ROOT / "docs" / "api"
    (api_dir / "openapi.json").write_text(
        json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = ["# مرجع API دفتر نقشه‌برداری دشت", "", "مسیرهای سرویس از طرح OpenAPI ساخته شده‌اند.", ""]
    for path, methods in sorted(schema["paths"].items()):
        for method, operation in sorted(methods.items()):
            if method in {"get", "post", "put", "patch", "delete"}:
                description = (operation.get("description") or "").splitlines()[0]
                lines.append(f"- مسیر `{method.upper()} {path}`: {description}")
    (api_dir / "API_REFERENCE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """Regenerate all checked-in derived documents."""
    build_business_document()
    build_api_artifacts()


if __name__ == "__main__":
    main()
