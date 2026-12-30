"""Advisory setup clues for an editable test. No checkout reads or execution."""

from __future__ import annotations

from . import import_priority, setup_guidance


def _clues(snapshot, module, support):
    hints = import_priority.inspect(snapshot, module)
    facts = setup_guidance._inspect(snapshot, module, hints)
    if folder := facts.get("folder"):
        yield (
            "root",
            (
                f"The source imports {folder.split('/')[-1]} directly. Check whether to open {folder} "
                "as the package root. That would change the call."
            ),
        )
    else:
        for hint in hints:
            yield (
                "dependency",
                (
                    f"{hint['path']}:{hint['line']} imports {hint['module']}, which is absent from the "
                    "indexed modules. Check the project’s dependencies."
                ),
            )
    if missing := facts.get("missing"):
        name = module.partition(".")[0] + "." + missing
        yield (
            "module",
            (
                f"The package refers to {name}. Check whether its source was generated or excluded from the index."
            ),
        )
    if facts.get("metadata") and not support.get("distribution"):
        yield (
            "metadata",
            (
                f"{facts['metadata']} looks up the installed version. The default worker has no installed "
                "distribution metadata for this package."
            ),
        )


def inspect(project, module):
    """Callers supply a symbol from an already validated operation.

    A positive result is a reason to inspect the setup, never a predicted
    failure. An empty result says nothing about whether a checkout will run.
    """
    combined = {}
    for side, snapshot in (("base", project.base), ("target", project.target)):
        if snapshot is None:
            continue
        support = (project.support or {}).get(side) or {}
        for clue in _clues(snapshot, module, support):
            previous = combined.get(clue)
            combined[clue] = "both" if previous and previous != side else side

    if project.target is not None and not project.table_data and project.base.files == project.target.files:
        combined[
            "identical",
            (
                "Both revisions have identical Python source files in the execution index. Check the revision pair and any "
                "excluded or generated files before interpreting an unchanged result."
            ),
        ] = "both"
    return tuple((side, kind, text) for (kind, text), side in combined.items())
