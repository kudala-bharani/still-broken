"""Copy only reviewed inputs after a setup change, without weakening replay."""

from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from tests.test_dependency_wheels import API, wheel
from workbench import contract, isolate, jobs, receipt_draft, service

REQUEST = dict(call="api.scale(7)", kind="value", literal="21")
BACKEND = os.environ.get("STILLBROKEN_TEST_BOX")


def sealed(data):
    content = {k: v for k, v in data.items() if k != "sha256"}
    return {**content, "sha256": contract.fingerprint(content)}


def finish(app, review):
    task = app.dispatch({"op": "check", "ticket": review["ticket"], "approved": True})
    end = monotonic() + 45
    while monotonic() < end:
        item = app.dispatch(dict(op="job", id=task["id"]))
        if item["state"] not in jobs.ACTIVE:
            if item["state"] != "done":
                raise AssertionError(item["state"])
            return item["result"]
        sleep(0.012)
    raise AssertionError("The isolated job did not finish.")


class ReceiptDraftTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.source = root / "before"
        self.target = root / "after"
        for folder, content in (
            (self.source, API.replace("return triple(n)", "return triple(n) - 1")),
            (self.target, API),
        ):
            folder.mkdir()
            (folder / "api.py").write_text(content)
        self.wheel = wheel(root)
        self.old = service.open_project(self.source, self.target)
        self.repaired = service.open_project(self.source, self.target, dependency_wheels=(self.wheel,))
        self.spec = service.checks.parse_call(REQUEST["call"], contract.Catalog(self.old.base))
        self.expected = service.requested(REQUEST)
        with patch.object(isolate, "run", return_value={"status": "import", "backend": "macos"}):
            self.blocked = service.execute(self.old, self.spec, self.expected)["receipt"]
        self.assertEqual(self.blocked["verdict"], "inconclusive")
        self.assertIsNone(self.blocked["test_sha256"])

    def app(self, project):
        app = service.Service(project, with_model=False, backend=BACKEND or "auto")
        self.addCleanup(app.close)
        return app

    def test_strict_replay_stays_strict_and_conversion_returns_no_ticket(self):
        with (
            patch.object(isolate, "available", return_value={"available": False}),
            patch.object(isolate, "run", side_effect=AssertionError("Unexpected worker")),
        ):
            original = self.app(self.old)
            new = self.app(self.repaired)
            text = json.dumps(self.blocked)
            prior = original.dispatch(dict(op="prepare", receipt=text))
            self.assertEqual(prior["replay"], self.blocked["sha256"])
            with self.assertRaises(ValueError):
                new.dispatch(dict(op="prepare", receipt=text))
            data = new.dispatch(dict(op="reuse", receipt=text))
            self.assertEqual(data, REQUEST)
            self.assertFalse(new._tickets)
            self.assertEqual(new.dispatch(dict(op="activity"))["recent"], [])
            review = new.dispatch(dict(op="prepare", **data))
            self.assertIsNone(review["replay"])
            self.assertEqual(review["test"], prior["test"])
            self.assertNotEqual(review["ticket"], prior["ticket"])
            for key in (review["ticket"], prior["ticket"]):
                with self.assertRaises(ValueError):
                    new.dispatch(dict(op="check", ticket=key, approved=False))

    def test_cannot_override_arguments_verdict_or_approval(self):
        app = self.app(self.repaired)
        for extra in (
            REQUEST,
            {"approved": True},
            {"ticket": "old"},
            {"replay": "yes"},
            {"snapshot": {}},
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                app.dispatch(dict(op="reuse", receipt=json.dumps(self.blocked), **extra))
        self.assertFalse(app._tickets)

    def test_observation_has_no_answer_even_if_the_snapshots_contain_one(self):
        app = self.app(self.repaired)
        altered = deepcopy(self.blocked)
        altered["expected"] = None
        altered["snapshots"][0]["outcome"] = self.expected
        data = app.dispatch(dict(op="reuse", receipt=json.dumps(sealed(altered))))
        self.assertEqual(data, dict(call="api.scale(7)", kind="observe", literal=""))
        self.assertIsNone(app.dispatch(dict(op="prepare", **data))["test"])

    def test_revalidate_an_expression_a_typed_value_and_an_exception(self):
        app = self.app(self.repaired)
        for call, kind, literal in (
            ("str(api.scale(7)).splitlines()", "value", "['21']"),
            ("api.scale(7)", "value", r"{(True, b'x'): [-0.0, 1.0]}"),
            ("api.scale(7)", "exception", "ValueError"),
        ):
            with self.subTest(call=call, kind=kind):
                req = dict(call=call, kind=kind, literal=literal)
                spec = service.checks.parse_call(call, contract.Catalog(self.old.base))
                with patch.object(isolate, "run", return_value={"status": "import", "backend": "macos"}):
                    data = service.execute(self.old, spec, service.requested(req))["receipt"]
                recovered = app.dispatch(dict(op="reuse", receipt=json.dumps(data)))
                self.assertEqual(recovered, req)

    def test_untrusted_receipt_cannot_supply_an_operation_outside_the_new_catalog(self):
        app = self.app(self.repaired)
        side = self.blocked["snapshots"][0]
        bad = deepcopy(self.blocked)
        bad["expected"]["value"] = 42
        wrong_spec = dict(self.spec, module="other")
        envelope = sealed({"schema": "still-broken.exploratory/1", "compatibility": {}, "measurement": bad})
        for value in (
            None,
            "{}",
            "[]",
            json.dumps(bad),
            json.dumps(envelope),
            json.dumps({**envelope, "measurement": self.blocked}),
            '{"schema":"bad","schema":"bad"}',
            " " * receipt_draft.MAX_BYTES + "{}",
            json.dumps(sealed(dict(self.blocked, schema="unknown"))),
            json.dumps(sealed(dict(self.blocked, spec=wrong_spec))),
            json.dumps(sealed(dict(self.blocked, spec={"expression": "import x"}))),
            json.dumps(sealed(dict(self.blocked, snapshots=[dict(side, digest="???")]))),
            json.dumps(sealed(dict(self.blocked, snapshots=[dict(side, path="private-sentinel")]))),
            json.dumps(sealed(dict(self.blocked, test_sha256="a" * 64))),
            json.dumps(
                sealed(dict(self.blocked, expected={"status": "ok", "value": "password=secret123456789"}))
            ),
        ):
            with self.subTest(index=str(value)[:15]), self.assertRaises(ValueError) as caught:
                app.dispatch(dict(op="reuse", receipt=value))
            self.assertEqual(str(caught.exception), receipt_draft.ERROR)
        self.assertFalse(app._tickets)

    @unittest.skipUnless(BACKEND, "Requires real isolated execution")
    def test_repair_with_a_real_local_wheel_and_reapprove(self):
        original = self.app(self.old)
        new = self.app(self.repaired)
        first = original.dispatch(dict(op="prepare", **REQUEST))
        attempt = finish(original, first)
        self.assertEqual(attempt["verdict"], "inconclusive")
        with self.assertRaises(ValueError):
            new.dispatch(dict(op="prepare", receipt=attempt["receipt_text"]))
        inputs = new.dispatch(dict(op="reuse", receipt=attempt["receipt_text"]))
        self.assertEqual(inputs, REQUEST)
        self.assertFalse(new._tickets)
        review = new.dispatch(dict(op="prepare", **inputs))
        self.assertEqual(review["test"], first["test"])
        result = finish(new, review)
        self.assertEqual(result["verdict"], "changed_to_expected")
        self.assertNotIn("replayed", result)
        self.assertEqual(result["receipt"]["schema"], "still-broken.exploratory/1")
        measurement = result["receipt"]["measurement"]
        self.assertEqual([v["test"] for v in measurement["snapshots"]], ["fail", "pass"])
        self.assertEqual(measurement["test_sha256"], first["test"]["sha256"])
        with self.assertRaises(ValueError):
            original.dispatch(dict(op="prepare", receipt=result["receipt_text"]))
        self.assertEqual(original.dispatch(dict(op="reuse", receipt=result["receipt_text"])), REQUEST)
        self.assertEqual(
            new.dispatch(dict(op="prepare", receipt=result["receipt_text"]))["replay"],
            result["receipt"]["sha256"],
        )
