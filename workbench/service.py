"""Run fixed-snapshot investigations with a separate, expiring approval for execution."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache, partial
import json
from pathlib import Path
import secrets
import threading
import time

from stillbroken.intake import report_text
from stillbroken.json_input import read_object

from . import (
    check_privacy,
    checkout_support,
    count_hint,
    examples,
    index,
    prediction_cases,
    receipt_draft,
    setup_scan as readiness,
    report_pointer,
    isolate,
    manual_expectation,
    model,
    distribution,
    distribution_run,
    recovery,
    showcase,
)
from . import report_reader as guide, observations as checks
from .contract import Catalog, fingerprint, format_outcome
from .evidence import PRIVATE
from .views import Source

ROOT = Path(__file__).resolve().parents[1]
PREVIEW_TTL = 600
PREVIEW_LIMIT = 24
FIELDS = {
    "open_case": {"case"},
    "predictions": set(),
    "reports": set(),
    "assisted": set(),
    "investigate": {"report", "use_model", "suggest"},
    "prepare": {"call", "kind", "literal", "receipt"},
    "reuse": {"receipt"},
    "setup": {"ticket"},
    "check": {"ticket", "approved"},
    "job": {"id"},
    "cancel": {"id"},
    "activity": set(),
    "clear": set(),
    "source": {"path", "line"},
    "examples": set(),
    "read": {"side", "path", "line", "end"},
    "search": {"query"},
    "benchmark": set(),
}


@dataclass(frozen=True)
class Project:
    base: index.Snapshot
    target: index.Snapshot | None
    example: bool
    name: str
    base_label: str
    target_label: str | None
    replay: dict | None = None
    support: dict | None = None
    table_data: dict | None = None
    starting_issue: dict | None = None

    @property
    def caveat(self):
        if self.support and any(info["caveated"] for info in self.support.values()):
            return self.support
        return None

    def info(self):
        return {
            "base": self.base.info(),
            "target": self.target.info() if self.target else None,
            "name": self.name,
            "example": self.example,
            "base_label": self.base_label,
            "target_label": self.target_label,
            "replay": self.replay,
            "support": self.support,
            **({"starting_issue": self.starting_issue} if self.starting_issue else {}),
        }


def open_project(
    project=None,
    against=None,
    base_ref=None,
    *,
    version_files=False,
    dependency_wheels=(),
    distribution_name=None,
    wheel_modules_only=False,
    table_paths=(),
    render_tables=False,
):
    if type(render_tables) is not bool or (render_tables and not table_paths):
        raise ValueError("Choose --literal-table before requesting --render-tables.")
    if table_paths and (
        not project or base_ref or distribution_name is not None or dependency_wheels or version_files
    ):
        raise ValueError(
            "Choose local checkout directories and use --literal-table separately from other setup options."
        )
    if type(wheel_modules_only) is not bool or wheel_modules_only and not dependency_wheels:
        raise ValueError("Choose --dependency-wheel before requesting module-only support.")
    if distribution_name is not None and not project:
        raise ValueError("Choose a local --project before supplying distribution metadata.")
    if dependency_wheels and not project:
        raise ValueError("Choose a local --project before supplying dependency wheels.")
    if version_files and not project:
        raise ValueError("Choose a local --project for exploratory version file support.")

    def configure(before, after, name, base_label, target_label):
        snapshots = {}
        support = {}
        table_data = {}
        bundle = None
        if dependency_wheels:
            from . import dependency_wheels as dependencies

            # Read only paths passed at process launch. Nothing supplied by the page,
            # checkout, report or model can extend the worker's module search path.
            bundle = dependencies.read(dependency_wheels, modules_only=wheel_modules_only)
        for key, source in (("base", before), ("target", after)):
            if source is None:
                continue
            if table_paths:
                from . import literal_tables

                layer = literal_tables.prepare(
                    source, Path(project if key == "base" else against), tuple(table_paths)
                )
                if render_tables:
                    from . import table_render

                    layer = table_render.prepare(layer)
                else:
                    table_data[key] = layer.tables
            else:
                layer = checkout_support.prepare(source, version_files=version_files)
            snapshot = layer.snapshot
            info = layer.info()
            if bundle:
                snapshot = dependencies.prepare(snapshot, bundle)
                info.update(caveated=True, wheels=bundle.info(), digest=snapshot.digest)
            if distribution_name is not None:
                metadata = distribution.prepare(snapshot, distribution_name)
                snapshot = metadata.snapshot
                extra = metadata.info()
                info = {
                    **info,
                    **extra,
                    "original_digest": info["original_digest"],
                    "diagnostics": [*info["diagnostics"], *extra["diagnostics"]],
                    "added": [*info["added"], *extra["added"]],
                }
            support[key] = info
            snapshots[key] = snapshot
        return Project(
            snapshots["base"],
            snapshots.get("target"),
            False,
            name,
            base_label,
            target_label,
            support=support,
            table_data=table_data or None,
        )

    if against and base_ref or (against or base_ref) and not project:
        raise ValueError("Pass --project PATH with either --against PATH or --base-ref REF.")
    if not project:
        return Project(
            index.scan(examples.FIXTURES / "before"),
            index.scan(examples.FIXTURES / "after"),
            True,
            "shiftlog",
            "Before",
            "After",
        )
    work = index.scan(Path(project))
    if base_ref:
        from .git_tree import scan_ref

        base, sha = scan_ref(Path(project), base_ref)
        return configure(base, work, work.name, sha[:10], "Working tree")
    if against:
        return configure(work, index.scan(Path(against)), work.name, "Base", "Comparison")
    return configure(work, None, work.name, "Working tree", None)


def requested(data):
    choice = data.get("kind")
    if choice == "observe":
        return None
    literal = check_privacy.text(data.get("literal"))
    if type(literal) is not str or not literal.strip():
        raise ValueError("Enter an expected value or choose observation only.")
    if choice == "exception":
        item = {"status": "exception", "exception": literal.strip()}
    elif choice == "value":
        item = manual_expectation.parse(literal)
    else:
        raise ValueError("Choose a value, an exception or observation only.")
    check_privacy.outcome(item)
    return item


def _expectation_fields(expected):
    """Render Python literals on the server so the editor preserves their types."""
    if expected is None:
        return {"kind": "observe", "literal": ""}
    if expected["status"] == "exception":
        return {"kind": "exception", "literal": expected["exception"]}
    return {"kind": "value", "literal": format_outcome(expected)}


def draft(catalog, spec, expected):
    check_privacy.operation(spec, expected)
    call, row, artifact = checks.describe(spec, catalog, expected)
    return {
        "call": call,
        "expected": expected,
        **_expectation_fields(expected),
        "at": {
            k: row[k]
            for k in (
                "path",
                "line",
                "end",
                "module",
                "name",
                "owner",
                "kind",
                "doc",
                "signature",
                "signature_known",
            )
        },
        "test": artifact,
    }


def execute(project, spec, expected, **options):
    check_privacy.operation(spec, expected)
    name = (project.support or {}).get("base", {}).get("distribution")
    if project.table_data:
        result = distribution_run.run(
            project.base, project.target, spec, expected, table_data=project.table_data, **options
        )
    elif name:
        result = distribution_run.run(
            project.base, project.target, spec, expected, distribution=name, **options
        )
    else:
        result = checks.run(project.base, project.target, spec, expected, **options)
    check_privacy.observations(result)
    if project.caveat:
        original = result["receipt"]
        content = {
            "schema": "still-broken.exploratory/1",
            "compatibility": project.caveat,
            "measurement": original,
        }
        result["receipt"] = {**content, "sha256": fingerprint(content)}
        result["compatibility"] = project.caveat
    if result["verdict"] == "inconclusive":
        try:
            guidance = recovery.explain(result, project, spec, checks)
        except (ValueError, KeyError, TypeError, OSError, UnicodeError, RecursionError):
            guidance = None
        if guidance:
            result["guidance"] = guidance
    return result


def inspect_receipt(project, receipt):
    if project.caveat:
        if type(receipt) is not dict or set(receipt) != {
            "schema",
            "compatibility",
            "measurement",
            "sha256",
        }:
            raise ValueError("Choose a receipt for this exploratory checkout.")
        content = {k: v for k, v in receipt.items() if k != "sha256"}
        if (
            content["schema"] != "still-broken.exploratory/1"
            or fingerprint(content["compatibility"]) != fingerprint(project.caveat)
            or receipt["sha256"] != fingerprint(content)
        ):
            raise ValueError("The exploratory setup differs from this receipt.")
        receipt = content["measurement"]
    spec, expected = checks.inspect_receipt(receipt, project.base, project.target)
    check_privacy.operation(spec, expected)
    for row in receipt["snapshots"]:
        check_privacy.outcome(row.get("outcome"))
    return spec, expected


class Service:
    """One fixed checkout per scope, with no browser-selectable filesystem paths."""

    def __init__(
        self, project: Project, *, with_model=True, backend="auto", clock=time.monotonic, _session=None
    ):
        self.project = project
        self.catalog = Catalog(project.base)
        self.base_source = Source(project.base)
        self.target_source = Source(project.target) if project.target else None
        self._tickets = OrderedDict()
        self._readiness = lru_cache(maxsize=PREVIEW_LIMIT)(partial(readiness.inspect, project))
        self._lock = threading.Lock()
        self._cases = None
        if _session is None:
            self.model = model.LocalModel() if with_model and model.installed() else None
            self.default_start = with_model and backend == "auto"
            self.backend = backend
            self.isolation = isolate.available(backend=backend)
            self.jobs = showcase.SessionJobs(clock=clock)
            self.secret = secrets.token_urlsafe(32)
            self._clock = clock
            self._scope = ""
            if project.example and project.replay is None:
                self._cases = {}
                self._opening = threading.Lock()
        else:
            parent, self._scope = _session
            self.model = parent.model
            self.default_start = False
            self.backend = parent.backend
            self.isolation = parent.isolation
            self.jobs = parent.jobs
            self.secret = parent.secret
            self._clock = parent._clock

    def _open_case(self, key):
        if self._cases is None:
            raise ValueError(showcase.UNKNOWN)
        # Serialize scans without blocking polling, cancellation or expiry.
        # Revalidate the disk cache on explicit opens. Tabs already reviewing
        # this case keep their verified snapshots and unexpired approvals.
        with self._opening:
            if type(key) is str and key.startswith(("v8-", "app-")):
                project = prediction_cases.load(key)
            elif type(key) is str and key.startswith("report-"):
                project = prediction_cases.start_case(key)
            elif type(key) is str and key.startswith("assisted-"):
                project = prediction_cases.assisted_case(key)
            else:
                project = showcase.load(key)
            with self._lock:
                if self._cases is None:
                    raise ValueError(showcase.UNKNOWN)
                if key not in self._cases:
                    self._cases[key] = Service(project, _session=(self, key))
                return self._cases[key].info()

    def expire(self):
        self.jobs.expire()
        if self.model:
            self.model.release_idle()
        with self._lock:
            self._expire()
            for case in (self._cases or {}).values():
                with case._lock:
                    case._expire()

    def _expire(self):
        while self._tickets:
            deadline, *_ = next(iter(self._tickets.values()))
            if deadline > self._clock() and len(self._tickets) <= PREVIEW_LIMIT:
                break
            self._tickets.popitem(last=False)

    def info(self):
        return {
            **self.project.info(),
            **({"cases": showcase.options()} if self._cases is not None else {}),
            **({"scope": self._scope} if self._scope else {}),
            "runner": self.isolation,
            "model": self.model.name if self.model else None,
            "revision": self.model.revision if self.model else None,
            "examples": examples.REPORTS if self.project.example else [],
            "token": self.secret,
            "planner": guide.PLANNER_VERSION,
        }

    def close(self):
        with self._lock:
            cases, self._cases = self._cases, None
            self._tickets.clear()
        for case in (cases or {}).values():
            case.close()
        if not self._scope:
            self.jobs.close()
            if self.model:
                self.model.close()

    def _submit(self, kind, values, handler):
        return self.jobs.submit(kind, self._scope + ":" + fingerprint(values), handler)

    def _analyze(self, data):
        item = data.get("report")
        if not isinstance(item, dict) or item.keys() - {"title", "body"}:
            raise ValueError("Enter the title and body of one report.")
        item = dict(item)
        text = report_text(item)
        if PRIVATE.search(text):
            raise ValueError("Remove credentials and private keys before investigating.")
        check_privacy.text(text)
        use_model = data.get("use_model", bool(self.model))
        if type(use_model) is not bool or use_model and not self.model:
            raise ValueError("The local model is unavailable. Use literal mode.")
        chosen = self.model if use_model else None
        suggest = data.get("suggest", False)
        if type(suggest) is not bool or suggest and chosen is None:
            raise ValueError("Finding expected-result evidence requires the local model.")

        def build(cancel, progress):
            value = guide.investigate(
                self.project.base, item, model=chosen, cancel=cancel, progress=progress
            )
            report_pointer.attach(
                value, item, engine=chosen, enabled=suggest, cancel=cancel, progress=progress
            )
            value["report"] = {"title": item.get("title", ""), "body": item.get("body", "")}
            if value["plan"]:
                plan = value["plan"]
                value["draft"] = draft(self.catalog, plan["spec"], plan["expected"])
            # Optional editor aid, separate from the scored proposal and model usage.
            # The user has to choose it and preview an independent test.
            if (not value["plan"] or value["plan"]["expected"] is None) and "expected" in text.lower():
                if hint := count_hint.propose(self.project.base, item):
                    value["count_hint"] = hint
            for alternative in value["alternatives"]:
                check_privacy.operation(alternative["spec"], alternative["expected"])
            value["alternatives"] = [
                {**alt, **_expectation_fields(alt["expected"])} for alt in value["alternatives"]
            ]
            return value

        return self._submit("investigate", [item, use_model, suggest], build)

    def _prepare(self, data):
        replay = None
        if "receipt" in data:
            if data.keys() != {"op", "receipt"} or type(data["receipt"]) is not str:
                raise ValueError("Select a saved receipt.")
            receipt = read_object(data["receipt"])
            spec, expected = inspect_receipt(self.project, receipt)
            replay = receipt["sha256"]
        else:
            if data.get("kind") == "observe" and data.get("literal", "") != "":
                raise ValueError("Clear the expectation or choose a value or exception.")
            spec = checks.parse_call(check_privacy.text(data.get("call")), self.catalog)
            expected = requested(data)
        reply = draft(self.catalog, spec, expected)
        ticket = secrets.token_urlsafe(28)
        with self._lock:
            self._tickets[ticket] = (self._clock() + PREVIEW_TTL, spec, expected, replay)
            self._expire()
        return {**reply, "ticket": ticket, "replay": replay}

    def _setup(self, data):
        # No browser-provided paths or module names. Never consume or extend
        # the approval ticket, and keep source inspection outside the lock.
        token = data.get("ticket")
        with self._lock:
            self._expire()
            if type(token) is not str or token not in self._tickets:
                raise ValueError("The preview expired. Review your call again.")
            _, spec, expected, _ = self._tickets[token]
        _, symbol, _ = checks.describe(spec, self.catalog, expected)
        return {
            "items": [
                dict(side=side, kind=kind, text=text)
                for side, kind, text in self._readiness(symbol["module"])
            ]
        }

    def _check(self, data):
        token = data.get("ticket")
        if type(token) is not str or data.get("approved") is not True:
            raise ValueError("Review and approve the exact call before running it.")
        with self._lock:
            self._expire()
            if token not in self._tickets:
                raise ValueError("The preview expired. Review your call again.")
            if not self.isolation["available"]:
                raise ValueError("Isolated execution is unavailable. Configure a runner and restart.")
            _, spec, expected, replay = self._tickets[token]

            def measure(cancel, progress):
                result = execute(
                    self.project,
                    spec,
                    expected,
                    cancel=cancel,
                    progress=progress,
                    backend=self.backend,
                )
                result["receipt_text"] = (
                    json.dumps(
                        result["receipt"], ensure_ascii=False, allow_nan=False, separators=(",", ":")
                    )
                    + "\n"
                )
                result["draft"] = draft(self.catalog, spec, expected)
                if line := recovery.changed_line(result, self.catalog, checks):
                    try:
                        check_privacy.text(line["input"]["call"])
                        requested(line["input"])
                    except ValueError:
                        pass
                    else:
                        result["changed_line"] = line
                if replay:
                    result["replay_sha256"] = replay
                    result["replayed"] = (
                        result["verdict"] != "inconclusive" and result["receipt"]["sha256"] == replay
                    )
                return result

            queued = self._submit("check", [spec, expected, replay], measure)
            del self._tickets[token]
            return queued

    def dispatch(self, data):
        if type(data) is not dict:
            raise ValueError("Use a JSON request object.")
        op = data.get("op")
        if type(op) is not str or op not in FIELDS:
            raise ValueError("Unknown repository operation.")
        if "scope" in data:
            scope = data["scope"]
            if type(scope) is not str or op in (
                "open_case",
                "predictions",
                "assisted",
                "reports",
                "benchmark",
            ):
                raise ValueError(showcase.UNKNOWN)
            with self._lock:
                selected = (self._cases or {}).get(scope)
            if selected is None:
                raise ValueError(showcase.UNKNOWN)
            return selected.dispatch({k: v for k, v in data.items() if k != "scope"})
        if data.keys() - {"op"} - FIELDS[op]:
            raise ValueError("Unexpected fields for this repository operation.")
        if op == "open_case":
            return self._open_case(data.get("case"))
        if op in ("predictions", "assisted", "reports"):
            if self._cases is None:
                raise ValueError(showcase.UNKNOWN)
            with self._opening:
                if op == "reports":
                    return prediction_cases.original_options()
                return (
                    prediction_cases.options()
                    if op == "predictions"
                    else prediction_cases.assisted_options()
                )
        if op == "investigate":
            return self._analyze(data)
        if op == "reuse":
            call, expected = receipt_draft.extract(data.get("receipt"), self.catalog)
            fields = _expectation_fields(expected)
            if fingerprint(requested(fields)) != fingerprint(expected):
                raise ValueError(receipt_draft.ERROR)
            return {"call": call, **fields}
        if op == "prepare":
            return self._prepare(data)
        if op == "setup":
            return self._setup(data)
        if op == "check":
            return self._check(data)
        if op in ("job", "cancel", "activity"):
            return self.jobs.action(op, self._scope, data.get("id"))
        if op == "clear":
            with self._lock:
                self._tickets.clear()
                return self.jobs.action(op, self._scope)
        if op == "source":
            return self.base_source.inspect(data.get("path"), data.get("line"), self.target_source)
        if op == "examples":
            return {
                "symbols": list(self.catalog.symbols[:8]),
                "tests": list(self.project.base._ranking._tests.rows[:4]),
            }
        if op == "read":
            side = data.get("side", "base")
            snapshot = self.project.target if side == "target" else self.project.base
            if not snapshot or side not in ("target", "base"):
                raise ValueError("No source available for that version.")
            if (
                type(data.get("path")) is not str
                or type(data.get("line")) is not int
                or type(data.get("end")) is not int
                or not 1 <= data["line"] <= data["end"]
            ):
                raise ValueError("Choose a valid source range.")
            source = snapshot.source(data.get("path"), data.get("line"), data.get("end"))
            return {"source": source}
        if op == "search":
            query = data.get("query")
            if type(query) is not str or len(query) > 500 or not query.strip():
                raise ValueError("Use a short API name or search phrase.")
            return self.project.base.search(query, limit=12)
        if op == "benchmark":
            path = ROOT / "benchmarks/repository/public.json"
            if path.is_file():
                first = json.loads(path.read_bytes())
                followup = {}
                for group in ("D", "E", "F", "G"):
                    summary = ROOT / "benchmarks" / "followup" / group / "public.json"
                    if summary.is_file():
                        followup[group] = json.loads(summary.read_bytes())
                editor = ROOT / "benchmarks/assistance"
                replay = editor / "editor-recheck.json"
                pairs = editor / "transfer-summary.json"
                field = editor / "field/summary.json"
                if "G" in followup and replay.is_file() and pairs.is_file() and field.is_file():
                    first["editor"] = {
                        "replay": json.loads(replay.read_bytes()),
                        "pairs": json.loads(pairs.read_bytes()),
                        "field": json.loads(field.read_bytes()),
                    }
                return {**first, "followup": followup} if followup else first
            raise ValueError("No local benchmark results are installed.")
        raise ValueError("Unknown repository operation.")
