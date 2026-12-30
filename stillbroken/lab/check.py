"""Compare against an explicitly selected, independently remeasured observation."""

from __future__ import annotations

from .contract import encode
from .engine import inspect_receipt, run

MATCH, DIFFERENCE, INCONCLUSIVE = range(3)


def check(receipt: str, reference: str, versions: list[str]) -> tuple[int, dict]:
    """A human chooses the expected behavior. No ordering or upgrade assumptions."""
    saved = inspect_receipt(receipt)
    original = next((r for r in saved["releases"] if r["version"] == reference), None)
    if not original or original["error"] or original["result"] is None:
        raise ValueError("Select a measured reference release in this receipt.")
    if type(versions) is not list or not versions or reference in versions:
        raise ValueError("Choose at least one other pinned release to compare.")
    current = run(saved["package"], saved["spec"], [reference, *versions])
    readings = {r["version"]: r for r in current["releases"]}
    expected = original["result"]
    observed = readings[reference]
    reference_ok = observed["error"] is None and encode(observed["result"]) == encode(expected)
    results = []
    for version in versions:
        row = readings[version]
        matches = encode(row["result"]) == encode(expected) if reference_ok and not row["error"] else None
        results.append(
            {
                "version": version,
                "matches": matches,
                "result": row["result"],
                "error": row["error"],
                "sha256": row["sha256"],
                "yanked": row["yanked"],
            }
        )
    code = (
        INCONCLUSIVE
        if any(row["matches"] is None for row in results)
        else MATCH
        if all(row["matches"] for row in results)
        else DIFFERENCE
    )
    return code, {
        "status": ("match", "different", "inconclusive")[code],
        "package": saved["package"],
        "recorded_python": saved["python"],
        "python": current["python"],
        "receipt_sha256": saved["digest"],
        "reference": {
            "version": reference,
            "reproduced": reference_ok,
            "expected": expected,
            "result": observed["result"],
            "error": observed["error"],
            "sha256": observed["sha256"],
            "yanked": observed["yanked"],
        },
        "comparisons": results,
    }
