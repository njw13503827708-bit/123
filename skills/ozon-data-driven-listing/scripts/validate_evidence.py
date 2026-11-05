"""Deterministic validation for Ozon listing evidence documents."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path


MARKETS = {"RU", "KZ", "BY", "KG"}
GRADES = {"A", "B", "C"}
KINDS = {"observed", "calculated", "inferred"}


def _is_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    # Date-only ISO values are dates, not timestamp fields.
    if "T" not in value and " " not in value:
        return False
    try:
        datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def validate_document(document: dict) -> list[str]:
    """Return deterministic, actionable errors; an empty list means valid."""
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["document must be an object"]

    if not isinstance(document.get("candidate_id"), str) or not document["candidate_id"].strip():
        errors.append("candidate_id is required")
    if document.get("market") not in MARKETS:
        errors.append("invalid market")
    if not _is_timestamp(document.get("collected_at")):
        errors.append("invalid document timestamp")

    if "evidence" not in document:
        errors.append("evidence field is required")
    evidence = document.get("evidence", [])
    if not isinstance(evidence, list):
        errors.append("evidence must be an array")
        evidence = []
    evidence_by_id: dict[str, dict] = {}
    for item in evidence:
        if not isinstance(item, dict):
            errors.append("evidence item must be an object")
            continue
        evidence_id = item.get("id")
        if not isinstance(evidence_id, str) or not evidence_id.strip():
            errors.append("evidence has empty id")
        elif evidence_id in evidence_by_id:
            errors.append(f"duplicate evidence id {evidence_id}")
        else:
            evidence_by_id[evidence_id] = item

        if item.get("grade") not in GRADES:
            label = evidence_id if isinstance(evidence_id, str) and evidence_id else "<unknown>"
            errors.append(f"evidence {label} has invalid grade")
        if item.get("kind") not in KINDS:
            label = evidence_id if isinstance(evidence_id, str) and evidence_id else "<unknown>"
            errors.append(f"evidence {label} has invalid kind")
        grade = item.get("grade")
        kind = item.get("kind")
        if (grade == "C" and kind != "inferred") or (
            grade in {"A", "B"} and kind == "inferred"
        ):
            label = evidence_id if isinstance(evidence_id, str) and evidence_id else "<unknown>"
            errors.append(f"evidence {label} has incompatible grade and kind")
        if not _is_timestamp(item.get("collected_at")):
            label = evidence_id if isinstance(evidence_id, str) and evidence_id else "<unknown>"
            errors.append(f"evidence {label} has invalid timestamp")
        if item.get("kind") == "observed":
            label = evidence_id if isinstance(evidence_id, str) and evidence_id else "<unknown>"
            if not isinstance(item.get("source"), str) or not item["source"].strip():
                errors.append(f"evidence {label} is missing source")
            if "collected_at" not in item or not item.get("collected_at"):
                errors.append(f"evidence {label} is missing timestamp")

    def has_observed_lineage(evidence_id: str, seen: set[str] | None = None) -> bool:
        if evidence_id not in evidence_by_id:
            return False
        seen = set() if seen is None else seen
        if evidence_id in seen:
            return False
        item = evidence_by_id[evidence_id]
        if item.get("kind") == "observed":
            return True
        refs = item.get("derived_from_evidence_ids", [])
        return isinstance(refs, list) and any(
            has_observed_lineage(ref, seen | {evidence_id}) for ref in refs
        )

    def lineage(evidence_id: str, seen: set[str] | None = None) -> list[dict]:
        seen = set() if seen is None else seen
        if evidence_id not in evidence_by_id or evidence_id in seen:
            return []
        item = evidence_by_id[evidence_id]
        refs = item.get("derived_from_evidence_ids", [])
        result = [item]
        if isinstance(refs, list):
            for ref in refs:
                result.extend(lineage(ref, seen | {evidence_id}))
        return result

    for evidence_id, item in evidence_by_id.items():
        if item.get("kind") not in {"calculated", "inferred"}:
            continue
        refs = item.get("derived_from_evidence_ids")
        if not isinstance(refs, list) or not refs:
            errors.append(f"evidence {evidence_id} has no derivation inputs")
            continue
        for ref in refs:
            if ref not in evidence_by_id:
                errors.append(f"evidence {evidence_id} references unknown input {ref}")
        if not has_observed_lineage(evidence_id):
            errors.append(f"evidence {evidence_id} has no traceable observed inputs")
        if item.get("kind") == "calculated":
            inputs = [entry for ref in refs for entry in lineage(ref)]
            if any(entry.get("kind") == "inferred" for entry in inputs):
                errors.append(f"evidence {evidence_id} calculation depends on inferred evidence")
            grade_rank = {"A": 0, "B": 1, "C": 2}
            input_ranks = [grade_rank[entry["grade"]] for entry in inputs if entry.get("grade") in grade_rank]
            if item.get("grade") in grade_rank and input_ranks and grade_rank[item["grade"]] < max(input_ranks):
                errors.append(f"evidence {evidence_id} promotes its input grade")

    if "conclusions" not in document:
        errors.append("conclusions field is required")
    conclusions = document.get("conclusions", [])
    if not isinstance(conclusions, list):
        errors.append("conclusions must be an array")
        conclusions = []
    for conclusion in conclusions:
        if not isinstance(conclusion, dict):
            errors.append("conclusion must be an object")
            continue
        refs = conclusion.get("evidence_ids", [])
        if not isinstance(refs, list):
            refs = []
        for ref in refs:
            if ref not in evidence_by_id:
                errors.append(f"conclusion references unknown evidence {ref}")
        if conclusion.get("strength") == "hard":
            if not refs:
                errors.append("hard conclusion has no evidence")
            resolved = [evidence_by_id[ref] for ref in refs if ref in evidence_by_id]
            if refs and not resolved:
                errors.append("hard conclusion has no resolvable evidence")
            if resolved and all(item.get("kind") == "inferred" for item in resolved):
                errors.append("hard conclusion relies only on inferred evidence")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate an Ozon evidence JSON document")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        document = json.loads(args.path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"unable to read JSON document: {exc}")
        return 1
    errors = validate_document(document)
    if errors:
        print("\n".join(errors))
        return 1
    print("VALID")
    return 0


if __name__ == "__main__":
    sys.exit(main())
