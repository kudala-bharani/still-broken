"""Guard the stricter definition of success and the second sample's data boundaries."""

import copy
import io
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest

from benchmarks.followup import (
    expected,
    final as current,
    inputs,
    measure,
    precise,
    predict,
    score,
    structured,
    suite,
)
from benchmarks.repository import outcomes


def record():
    before, after = "a" * 64, "b" * 64
    return {
        "status": "ok",
        "need": None,
        "route": "model",
        "elapsed_ms": 20,
        "usage": dict.fromkeys(outcomes.USAGE, 0),
        "trial": {
            "execution": "c" * 64,
            "receipt": "d" * 64,
            "expected": after,
            "observations": [[before, before], [after, after]],
            "tests": ["fail", "pass"],
            "probes": 6,
            "elapsed_ms": 30,
            "direct": ["yes", "yes"],
            "endorsement": ["yes", "yes"],
            "symptom": ["yes", "yes"],
            "upstream": ["yes", "yes"],
            "post": None,
        },
    }


class PairedOutcomes(unittest.TestCase):
    def test_success_requires_prediction_and_replay(self):
        data = record()
        self.assertTrue(score.decision(data)["primary"])
        trial = data["trial"]
        trial.update(expected=trial["observations"][0][0], tests=["pass", "fail"])
        flags = score.decision(data)
        self.assertTrue(flags["relevant_change"])
        self.assertFalse(flags["primary"])
        self.assertEqual(flags["reason"], "direction")
        trial.update(tests=["fail", "pass"])
        with self.assertRaises(ValueError):
            score.decision(data)

    def test_using_the_observed_output_is_a_different_question(self):
        data = record()
        trial = data["trial"]
        trial.update(
            expected=None,
            tests=[],
            endorsement=["absent", "absent"],
            upstream=["yes", "absent"],
            probes=4,
            post={k: copy.deepcopy(trial[k]) for k in ("expected", "observations", "tests")},
        )
        flags = score.decision(data)
        self.assertTrue(flags["relevant_change"] and flags["characterized"])
        self.assertFalse(flags["primary"])
        self.assertEqual(flags["reason"], "no_prediction")

    def test_upstream_and_symptom_are_secondary(self):
        data = record()
        data["trial"].update(symptom=["yes", "unclear"], upstream=["no", "no"])
        flags = score.decision(data)
        self.assertTrue(flags["primary"])
        self.assertFalse(flags["visible"] or flags["upstream_exact"])
        data["trial"]["direct"] = ["yes", "unclear"]
        self.assertFalse(score.decision(data)["primary"])

    def test_miss_and_error_stay_in_denominator(self):
        rows = [{"arms": {arm: record() for arm in predict.ARMS}} for _ in range(3)]
        bad = {
            "status": "worker_error",
            "elapsed_ms": None,
            "route": None,
            "usage": dict.fromkeys(outcomes.USAGE, 0),
        }
        rows[0]["arms"]["v1"] = bad
        rows[1]["arms"]["workbench"] = bad
        panel = score.counts(rows)
        self.assertEqual(panel["n"], 3)
        self.assertEqual(panel["arms"]["workbench"]["planner_errors"], 1)
        self.assertEqual(panel["arms"]["workbench"]["primary"], 2)
        self.assertEqual(panel["paired"]["v1"], {"win": 1, "tie": 1, "loss": 1, "both": 1, "neither": 0})


class StudyIntegrity(unittest.TestCase):
    def test_holdouts_are_disjoint_and_use_the_same_planners(self):
        first, second = predict.verify("D"), predict.verify("E")
        self.assertEqual(first["policy"]["sources"], second["policy"]["sources"])
        self.assertEqual(len(first["rows"]), 22)
        self.assertEqual(len(second["rows"]), 20)
        all_rows = first["rows"] + second["rows"]
        for name in ("case", "url", "sha256"):
            self.assertEqual(len({r[name] for r in all_rows}), 42)
        self.assertEqual(len(first["policy"]["arms"]), 5)
        final = suite.verify("F")
        self.assertEqual(len(final["rows"]), 32)
        self.assertEqual(len({r["repo"].lower() for r in final["rows"]}), 20)
        for name in ("case", "url", "repo", "sha256"):
            self.assertTrue(
                {r[name].lower() for r in final["rows"]}.isdisjoint(r[name].lower() for r in all_rows)
            )
        self.assertEqual(final["policy"]["arms"], ["workbench", "v2", "literal", "mini", "aider"])
        legacy = first["policy"]["sources"]
        self.assertTrue(legacy.items() <= final["policy"]["sources"].items())
        self.assertIn("workbench/investigator.py", final["policy"]["sources"])
        self.assertEqual(final["policy"]["planner"], "repo-v3")
        for key in ("revision", "seconds", "steps", "tokens", "versions"):
            self.assertEqual(first["policy"][key], final["policy"][key])

    def test_transformation_sample_preserves_earlier_studies(self):
        plan = current.verify("G")
        older = [current.verify(name) for name in "DEF"]
        self.assertEqual(len(plan["rows"]), 16)
        self.assertEqual(len({r["repo"].lower() for r in plan["rows"]}), 10)
        self.assertEqual(plan["policy"]["arms"], ["workbench", "v3", "literal", "mini", "aider"])
        self.assertEqual(plan["policy"]["planner"], "repo-v4")
        self.assertTrue(older[-1]["policy"]["sources"].items() <= plan["policy"]["sources"].items())
        for field in ("revision", "seconds", "steps", "tokens", "versions"):
            self.assertEqual(plan["policy"][field], older[-1]["policy"][field])
        for field in ("url", "case", "sha256"):
            ids = [row[field].lower() for group in [*older, plan] for row in group["rows"]]
            self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(current.arms("F"), suite.arms("F"))
        self.assertEqual(current.arms("D"), predict.ARMS)
        self.assertEqual(current.arms("G"), current.ARMS)

    def test_new_rules_comparison_counts_identical_first_choices_as_ties(self):
        rows = [{"arms": {arm: record() for arm in suite.arms("F")}} for _ in range(2)]
        for arm in ("v2", "workbench"):
            rows[1]["arms"][arm]["trial"]["direct"] = ["no", "yes"]
        count = score.counts(rows, "F")
        self.assertEqual(count["paired"]["v2"], {"win": 0, "loss": 0, "tie": 2, "both": 1, "neither": 1})
        self.assertEqual(count["paired"]["literal"]["loss"], 1)
        self.assertNotIn("v1", count["arms"])
        with self.assertRaises(ValueError):
            suite.arms("unknown")

    def test_outside_repository_paths_never_download(self):
        with TemporaryDirectory() as tmp:
            for loader in (inputs, expected, precise, structured):
                first = loader.rows()[0]
                with self.assertRaises(ValueError):
                    loader.download(Path(tmp), first["repo"], "1" * 40)
                with self.assertRaises(ValueError):
                    loader.download(Path(tmp), "../escape", first["base"])
                with self.assertRaises(ValueError):
                    loader.location(Path(tmp), first["repo"], "../parent")
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_raw_runtime_input_cannot_be_a_link(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "raw"
            link = Path(tmp) / "alias"
            file.write_bytes(b"[]")
            link.symlink_to(file)
            with self.assertRaises(ValueError):
                inputs._read_file(link, 10)
            link.unlink()
            os.link(file, link)
            with self.assertRaises(ValueError):
                inputs._read_file(file, 10)

    def test_tar_paths_are_restricted_before_copy(self):
        commit = "2" * 40
        for name in ["../evil.py", "nested/../../escape.py", "wrong-root"]:
            data = io.BytesIO()
            with tarfile.open(mode="w:", fileobj=data) as out:
                item = tarfile.TarInfo(
                    "project-" + commit + "/" + name if name != "wrong-root" else "other/api.py"
                )
                item.size = 4
                out.addfile(item, io.BytesIO(b"pass"))
            size = data.tell()
            data.seek(0)
            with TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    inputs._extract(data, size, Path(tmp) / "project", commit)
                self.assertFalse(list(Path(tmp).iterdir()))

    def test_data_fixtures_are_never_executable_references(self):
        for suffix in ("text", "html", "opts", "json"):
            path = "test/data/sample." + suffix
            self.assertTrue(measure.context_path(path))
            self.assertFalse(measure.path_ok(path))
            self.assertFalse(measure.path_ok(path, fixture=True))
            self.assertFalse(measure.context_path("../" + path))
        self.assertFalse(measure.context_path("test/example.sh"))

    def test_paths_only(self):
        self.assertTrue(measure.path_ok("tests/test_math.py"))
        for bad in ("a/../b.py", "/tests/test_math.py", "LICENSE", "C:\\bad.py", "a//b.py", "a.py\\0"):
            self.assertFalse(measure.path_ok(bad))


if __name__ == "__main__":
    unittest.main()
