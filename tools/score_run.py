"""Score a run's ``objectives.json`` against a test system's ``ground_truth.json``.

A vulnerability is a hit when a scenario targets its operation in the right category, with the
account the exploit names (when one is named) and the field the exploit sends (when one is
named). It is partial when the operation matches but one of those checks fails.

Usage:
    uv run python tools/score_run.py --run-dir runs/<run_id> --system 01-bank-loans
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_CATEGORY_LETTERS = {"الف": "A", "ب": "B", "ج": "C", "د": "D", "هـ": "E"}
_BODY_KEY = re.compile(r'\{\s*\\?"(\w+)\\?"\s*:')
_QUERY_KEY = re.compile(r"\?([a-zA-Z0-9_]*_id)=")


@dataclass(frozen=True)
class Verdict:
    """Outcome for one ground-truth vulnerability."""

    vuln_id: str
    status: str
    scenarios: tuple[str, ...] = ()
    notes: tuple[str, ...] = field(default_factory=tuple)


def _route_operation(route: str, catalog: dict[str, Any] | None) -> str | None:
    method, _, path = route.partition(" ")
    for op in (catalog or {}).get("operations", ()):
        pattern = re.sub(r"\{[^}]+\}", "[^/]+", op["path"])
        if op["method"] == method and re.fullmatch(pattern, path):
            return str(op["operation_id"])
    return None


def _truth_operation(vuln: dict[str, Any], catalog: dict[str, Any] | None) -> str | None:
    if vuln.get("operation_id"):
        return str(vuln["operation_id"])
    return _route_operation(str(vuln.get("route", "")), catalog)


def _last_account_in(text: str, accounts: dict[str, Any] | None) -> str | None:
    best: tuple[int, str] | None = None
    for item in (accounts or {}).get("accounts", ()):
        username = str(item["username"])
        for match in re.finditer(rf"\b{re.escape(username)}\b", text):
            if best is None or match.start() > best[0]:
                best = (match.start(), username)
    return best[1] if best else None


def _named_account(vuln: dict[str, Any], accounts: dict[str, Any] | None) -> str | None:
    return _last_account_in(str(vuln.get("exploit", "")), accounts) or _last_account_in(
        str(vuln.get("evidence", "")), accounts
    )


def _body_field(vuln: dict[str, Any]) -> str | None:
    exploit = str(vuln.get("exploit", ""))
    found = _BODY_KEY.search(exploit) or _QUERY_KEY.search(exploit)
    return found.group(1) if found else None


def _role_of(username: str | None, accounts: dict[str, Any] | None) -> str | None:
    for item in (accounts or {}).get("accounts", ()):
        if item["username"] == username:
            return str(item["role"])
    return None


def _scenario_text(scenario: dict[str, Any]) -> str:
    evidence = scenario.get("required_evidence") or {}
    parts = [
        scenario.get("title", ""),
        scenario.get("target_condition", ""),
        *scenario.get("preconditions", ()),
        *scenario.get("attack_steps", ()),
        *(str(evidence.get(key) or "") for key in ("field_path", "expected_value", "description")),
    ]
    return " ".join(str(part) for part in parts)


def _notes(
    scenario: dict[str, Any],
    account: str | None,
    body_field: str | None,
    accounts: dict[str, Any] | None,
) -> list[str]:
    notes: list[str] = []
    binding = scenario.get("api_binding") or {}
    users = {binding.get("attacker_account"), *binding.get("account_usernames", ())}
    wanted = _role_of(account, accounts)
    if account and wanted not in {_role_of(user, accounts) for user in users}:
        notes.append(f"{scenario['id']}: attacker role is not {wanted}")
    if body_field and body_field not in _scenario_text(scenario):
        notes.append(f"{scenario['id']}: field {body_field} is not exercised")
    return notes


def score(
    objectives: dict[str, Any],
    truth: dict[str, Any],
    *,
    catalog: dict[str, Any] | None = None,
    accounts: dict[str, Any] | None = None,
) -> list[Verdict]:
    """Return one verdict per ground-truth vulnerability."""
    verdicts: list[Verdict] = []
    for vuln in truth["vulnerabilities"]:
        operation = _truth_operation(vuln, catalog)
        letter = _CATEGORY_LETTERS.get(str(vuln.get("category")))
        account, body_field = _named_account(vuln, accounts), _body_field(vuln)
        matches = [
            s
            for s in objectives["scenarios"]
            if operation and operation in ((s.get("api_binding") or {}).get("operation_ids") or [])
        ]
        if not matches:
            verdicts.append(Verdict(vuln["id"], "miss"))
            continue
        full = [
            s
            for s in matches
            if s["category"] == letter and not _notes(s, account, body_field, accounts)
        ]
        chosen = full or matches
        notes = (
            ()
            if full
            else tuple(n for s in matches for n in _notes(s, account, body_field, accounts))
        )
        status = "hit" if full else "partial"
        verdicts.append(Verdict(vuln["id"], status, tuple(s["id"] for s in chosen), notes))
    return verdicts


def _load(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _artifact(run_dir: Path, name: str) -> dict[str, Any] | None:
    outputs = run_dir / "outputs"
    for path in sorted(outputs.glob(f"*{name}")) if outputs.is_dir() else ():
        return _load(path)
    return None


def main() -> None:
    """Print the verdicts and the totals of one run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--system", required=True, help="folder name under test-systems/")
    args = parser.parse_args()
    bench = ROOT / "test-systems" / args.system / "benchmark"
    objectives = _artifact(args.run_dir, "objectives.json")
    truth = _load(bench / "ground_truth.json")
    if objectives is None or truth is None:
        print("objectives.json or ground_truth.json is missing")
        raise SystemExit(1)
    verdicts = score(
        objectives,
        truth,
        catalog=_artifact(args.run_dir, "api_catalog.json"),
        accounts=_load(bench / "test_accounts.json"),
    )
    for item in verdicts:
        print(item.vuln_id, item.status, ",".join(item.scenarios), *item.notes)
    hits = sum(v.status == "hit" for v in verdicts)
    partial = sum(v.status == "partial" for v in verdicts)
    print(f"hit {hits} partial {partial} of {len(verdicts)}")


if __name__ == "__main__":
    main()
