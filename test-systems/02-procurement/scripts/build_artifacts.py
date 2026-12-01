"""Build derived artifacts: the merged business document and the OpenAPI files.

Usage (from 02-procurement/):  python scripts/build_artifacts.py
"""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PUBLIC_OPERATIONS = {"login", "health"}


def build_ba_bundle() -> Path:
    parts = sorted((ROOT / "docs" / "ba").glob("[0-9][0-9]_*.md"))
    text = "\n\n---\n\n".join(p.read_text(encoding="utf-8").strip() for p in parts) + "\n"
    out = ROOT / "docs" / "ba" / "procurement_system_ba_full.md"
    out.write_text(text, encoding="utf-8")
    return out


def _load_app():
    os.environ.setdefault("PROCSVC_DB", str(Path(tempfile.gettempdir()) / "procsvc_openapi.db"))
    from app.main import app

    return app


def export_openapi() -> Path:
    app = _load_app()
    out = ROOT / "docs" / "api" / "openapi.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def _schema_fields(spec: dict, schema: dict) -> list[str]:
    if "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].split("/")[-1]]
    req = set(schema.get("required", []))
    out = []
    for name, p in schema.get("properties", {}).items():
        typ = p.get("type") or ("enum" if "enum" in p else "|".join(x.get("type", "object") for x in p.get("anyOf", [])) or "object")
        desc = p.get("description", "")
        out.append(f"`{name}` ({typ}{', الزامی' if name in req else ''}){': ' + desc if desc else ''}")
    return out


def build_api_reference() -> Path:
    app = _load_app()
    spec = app.openapi()
    by_tag: dict[str, list[tuple[str, str, dict]]] = {}
    for path, methods in spec["paths"].items():
        for method, op in methods.items():
            by_tag.setdefault(op.get("tags", ["other"])[0], []).append((method.upper(), path, op))
    lines = ["# مرجع API (تولیدشده از OpenAPI)", "", f"تعداد عملیات: {sum(len(v) for v in by_tag.values())}", ""]
    tag_desc = {t["name"]: t.get("description", "") for t in spec.get("tags", [])}
    for tag, ops in by_tag.items():
        lines += [f"## {tag}", "", tag_desc.get(tag, ""), ""]
        for method, path, op in ops:
            lines += [f"### `{method} {path}`: {op.get('summary', '')}", "", f"- operationId: `{op['operationId']}`"]
            if op.get("description"):
                lines.append(f"- شرح: {op['description'].strip()}")
            params = [f"`{p['name']}` ({p['in']}, {p['schema'].get('type', 'enum')}{', الزامی' if p.get('required') else ''})" for p in op.get("parameters", [])]
            if params:
                lines.append("- پارامترها: " + "؛ ".join(params))
            body = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
            if body:
                lines.append("- بدنه:")
                lines += [f"  - {f}" for f in _schema_fields(spec, body)]
            lines.append("- پاسخ‌ها: " + "، ".join(sorted(op["responses"])))
            lines.append("- نیاز به توکن: " + ("خیر (مسیر عمومی)" if op["operationId"] in PUBLIC_OPERATIONS else "بله"))
            lines.append("")
    out = ROOT / "docs" / "api" / "API_REFERENCE.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


if __name__ == "__main__":
    print(build_ba_bundle())
    print(export_openapi())
    print(build_api_reference())
