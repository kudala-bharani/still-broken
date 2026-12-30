#!/usr/bin/env python3
"""Optional PDF portfolio export. Needs ReportLab, fonttools and Brotli."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont as PDFont
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dist" / "Still Broken - Case Study.pdf"
BRIEF = OUT.with_name("Still Broken - Project Brief.pdf")
W, H = letter
LEFT, RIGHT = 42, 570
INK, WHITE, PURPLE, LAVENDER = "#191828", "#FFFFFF", "#5745CA", "#BDB4FF"
BODY, DIM, RULE, PALE = "#37384C", "#5C5E72", "#DCDDE9", "#F3F1FF"
GREEN, AMBER = "#076644", "#935500"
PROFILE = "https://github.com/kudala-bharani"
ISSUE = "https://github.com/jsonpath-ng/jsonpath-ng/issues/104"
PR = "https://github.com/jsonpath-ng/jsonpath-ng/pull/259"
WITHDRAWN = "https://pypi.org/project/jsonpath-ng/1.9.0/"


def register_fonts() -> None:
    assets = ROOT / "web/dist/assets"
    for name, weight, family in [
        ("Regular", 425, "geist"),
        ("Medium", 540, "geist"),
        ("Bold", 650, "geist"),
        ("Mono", 520, "geist-mono"),
    ]:
        (path,) = assets.glob(f"{family}-latin-*.woff2")
        # Retain the font’s timestamp so rebuilding later keeps the same embedded bytes.
        source = TTFont(path, recalcTimestamp=False)
        font = instantiateVariableFont(source, {"wght": weight}, inplace=True)
        font.flavor = None
        # Each embedded subset must have a distinct PostScript name.
        font["name"].setName("StillBroken" + name, 6, 3, 1, 1033)
        data = BytesIO()
        font.save(data)
        data.seek(0)
        pdfmetrics.registerFont(PDFont(name, data))


class Page:
    """All coordinates use the top of the sheet as origin and text uses baselines."""

    def __init__(self, canvas: Canvas):
        self.pdf = canvas

    def text(self, x, y, value, size=11, font="Regular", color=INK, *, right=False, limit=None):
        length = pdfmetrics.stringWidth(value, font, size)
        if limit is not None and length > limit + 0.1:
            raise ValueError(f"Line exceeds {limit} pt ({length:.1f} pt): {value}")
        if (x - length if right else x) < 1 or (x if right else x + length) > W - 1:
            raise ValueError(f"Text outside sheet: {value}")
        c = self.pdf
        c.setFont(font, size)
        c.setFillColor(HexColor(color))
        c.drawString(x - length if right else x, H - y, value)
        return length

    def paragraph(self, x, y, value, width, size=11, leading=16, color=BODY, *, font="Regular", lines=4):
        wrapped = []
        current = ""
        for word in value.split():
            trial = (current + " " + word).strip()
            if current and pdfmetrics.stringWidth(trial, font, size) > width:
                wrapped.append(current)
                current = word
            else:
                current = trial
        wrapped.append(current)
        if len(wrapped) > lines:
            raise ValueError(f"Excess copy at {y}. {wrapped}")
        for n, sentence in enumerate(wrapped):
            self.text(x, y + n * leading, sentence, size, font, color, limit=width)
        return y + (len(wrapped) - 1) * leading

    def box(self, x, y, w, h, color, radius=0):
        self.pdf.setFillColor(HexColor(color))
        self.pdf.roundRect(x, H - y - h, w, h, radius, fill=1, stroke=0)

    def line(self, y, color=RULE, x=LEFT, end=RIGHT, width=0.65):
        self.pdf.setStrokeColor(HexColor(color))
        self.pdf.setLineWidth(width)
        self.pdf.line(x, H - y, end, H - y)

    def link(self, x, y, label, url, size=10, color=PURPLE):
        c = self.pdf
        length = self.text(x, y, label, size, "Medium", color)
        c.saveState()
        c.translate(x + length + 6, H - y + 1)
        c.setLineWidth(1)
        c.setStrokeColor(HexColor(color))
        c.setLineCap(1)
        c.line(0, 0, 5, 5)
        c.line(1, 5, 5, 5)
        c.line(5, 1, 5, 5)
        c.restoreState()
        c.linkURL(url, (x, H - y - 4, x + length + 14, H - y + size + 3), relative=0, thickness=0)

    def mark(self):
        c = self.pdf
        c.saveState()
        c.translate(41, H - 23)
        c.scale(0.67, -0.67)
        c.setFillColor(HexColor("#6453E9"))
        c.roundRect(1, 1, 34, 34, 10, fill=1, stroke=0)
        c.setLineWidth(3.6)
        c.setLineCap(1)
        c.setStrokeColor(HexColor(WHITE))
        p = c.beginPath()
        p.moveTo(23.5, 9)
        p.lineTo(14.5, 9)
        p.curveTo(7.8, 9, 7.8, 19, 14.5, 19)
        p.lineTo(16, 19)
        p.moveTo(12.5, 27)
        p.lineTo(21.5, 27)
        p.curveTo(28.2, 27, 28.2, 17, 21.5, 17)
        p.lineTo(20, 17)
        c.drawPath(p)
        c.setLineWidth(2)
        for x, y, dx in ((25, 9, -3), (11, 27, 3)):
            c.line(x, y, x + dx, y - 2.5)
            c.line(x, y, x + dx, y + 2.5)
        c.restoreState()

    def header(self, num):
        title, note, rule = (WHITE, "#CCC9E1", "#414058") if num == 1 else (INK, DIM, RULE)
        self.mark()
        self.text(74, 39, "Bharani Kudala", 11.4, "Bold", title)
        self.text(165, 39, "/   AI Product Engineer", 10.6, "Regular", note)
        self.text(RIGHT, 39, f"CASE STUDY     {num:02d} / 11", 9.4, "Mono", note, right=True)
        self.line(60, rule)

    def brief(self, studies):
        """The one-page project overview shares the same checked results as the longer study."""
        self.mark()
        self.text(74, 39, "Bharani Kudala", 11.4, "Bold")
        self.text(165, 39, "/   AI Product Engineer", 10.6, "Regular", DIM)
        self.text(RIGHT, 39, "PROJECT BRIEF    /    LOCAL AI", 9.1, "Mono", PURPLE, right=True)
        self.line(60)
        width = self.text(LEFT - 1, 106, "Still Broken", 37, "Bold")
        self.text(LEFT - 1 + width, 106, "?", 37, "Bold", PURPLE)
        self.text(LEFT, 133, "Can a GitHub issue become a regression test?", 17.8, "Medium", INK, limit=528)
        self.paragraph(
            LEFT,
            157,
            "My local assistant reads a report and the earlier Python code. Maintainers can check its evidence, "
            "edit the proposed test and run it on both versions.",
            526,
            11.2,
            15.5,
            lines=3,
        )
        c = next(c for c in studies["O"]["cards"] if c["case"] == "O16")
        d = c["draft"]
        if c["stages"][0] != "full" or c["stages"][1] in {"narrow", "full"}:
            raise ValueError("The example no longer shows a full-result gain.")
        self.box(LEFT, 201, 528, 122, INK, 10)
        self.text(59, 224, "SHOULD TRUE EQUAL ONE?    /    UNSEEN REPORT", 9.2, "Mono", LAVENDER)
        self.link(458, 224, f"jsonata-python #{d['number']}", c["url"], 9.4, "#DCD7FF")
        self.text(59, 250, d["call"], 12.1, "Mono", WHITE, limit=485)
        self.line(265, "#44435B", 59, 553)
        for x, label, answer, color in [
            (59, "BEFORE    /    FAILED", d["before"], "#FFC3A0"),
            (308, "AFTER    /    PASSED", d["expected"], "#8CE3BC"),
        ]:
            self.text(x, 284, label, 9, "Mono", color)
            self.text(x, 306, answer, 12.4, "Mono", WHITE, limit=231)
        self.text(LEFT, 349, "Where the model helped", 14.5, "Bold")
        self.paragraph(
            LEFT,
            370,
            "The report showed the same call twice, with opposite results. Rules alone left the answer open. "
            "With Qwen3 4B, the reader linked “instead should be” to False. The generated test matches the "
            "maintainer’s first assertion. Their test also checks whether false equals zero.",
            526,
            10.9,
            15.1,
            lines=3,
        )
        self.text(LEFT, 433, "How many tests reproduced the bug?", 14.5, "Bold")
        self.text(RIGHT, 432, "GITHUB ISSUES    /    PYTHON", 8.6, "Mono", PURPLE, right=True)
        cols = (260, 326, 411, 501, 562)
        self.text(LEFT, 456, "Sample", 9.5, "Medium", DIM)
        for x, label in zip(cols, ("Issues", "v4", "Model off", "Model on", "Exact"), strict=True):
            self.text(x, 456, label, 9.5, "Medium", DIM, right=True)
        self.line(464)
        descriptions = {
            "G": "Original failures",
            "H": "Linked fixes",
            "I": "Wider search",
            "J": "Replication",
            "K": "Issue search",
            "L": "Package filter",
            "M": "Broad search",
            "N": "Continuation",
            "O": "New projects",
        }
        groups = [k for k in "GKLNO" if k in studies]
        for i, key in enumerate(groups):
            s = studies[key]
            phase = s["phase"]
            y = 479 + i * 18
            if phase == "unseen":
                self.box(LEFT - 4, y - 13, 536, 17, PALE, 3)
            self.text(LEFT, y, descriptions[key], 10.4, "Medium", limit=115)
            self.text(
                164,
                y,
                {"unseen": "Unseen", "secondary": "Secondary", "development": "Dev"}[phase],
                9.6,
                "Medium",
                GREEN if phase == "unseen" else DIM,
            )
            full = sum(c["stages"][0] == "full" for c in s["cards"])
            for col, (x, v) in enumerate(
                zip(
                    cols,
                    (s["reports"], s["original"], s["literal"], s["summary"]["success"], full),
                    strict=True,
                )
            ):
                self.text(
                    x,
                    y,
                    str(v),
                    10.5,
                    "Bold" if col == 3 else "Regular",
                    PURPLE if col == 3 else INK,
                    right=True,
                )
        self.line(562)
        self.paragraph(
            LEFT,
            581,
            "Two AI reviewers checked each proposed test. It had to fail before the fix and pass afterward. Exact "
            "counts values or exceptions for the chosen call or field. v4 was the original agent. The model "
            "comparison uses v9 for the original reports and v10 for the rest. Setup failures count as misses.",
            528,
            10.4,
            14.3,
            lines=3,
        )
        self.box(LEFT, 629, 528, 83, "#F5F5F9", 8)
        self.text(57, 649, "WHAT I CHANGED", 8.9, "Mono", PURPLE)
        self.paragraph(
            57,
            668,
            "I gave maintainers a way to review uncertain answers. Even on new issues with an explicit "
            "example and answer, only two tests verified. The broader sample yielded none. This is a "
            "copilot for small Python examples. Complex setup still needs a developer.",
            495,
            10.6,
            14.3,
            lines=3,
        )
        self.text(
            LEFT,
            733,
            "Python   /   MLX   /   Qwen3 4B   /   React   /   TypeScript   /   Isolated workers",
            9.5,
            "Medium",
            DIM,
            limit=518,
        )
        self.line(744)
        self.link(LEFT, 763, "Bharani Kudala on GitHub", PROFILE, 9.6)
        self.link(226, 763, "The fix that inspired this project", PR, 9.6)
        self.text(RIGHT, 763, "LOCAL PROTOTYPE", 8.6, "Mono", DIM, right=True)
        self.pdf.showPage()

    def first(self, studies):
        c = self.pdf
        original = studies["G"]
        passed = original["summary"]["success"]
        self.box(0, 0, W, 291, INK)
        for row in range(15):
            for col in range(14):
                if row + col > 7:
                    self.box(458 + col * 10, 73 + row * 10, 1.15, 1.15, "#534982", 0.5)
        self.header(1)
        width = self.text(LEFT - 1, 111, "Still Broken", 40, "Bold", WHITE)
        self.text(LEFT - 1 + width, 111, "?", 40, "Bold", LAVENDER)
        self.paragraph(
            LEFT,
            139,
            "A local AI assistant for Python maintainers. Review its proposed test, "
            "run it on two revisions and keep the evidence.",
            432,
            13.2,
            18.2,
            "#EAE9F8",
            lines=2,
        )
        image = ROOT / "docs" / "images" / "report-result.png"
        width, height = 528, 528 * 952 / 1440
        self.box(LEFT - 1, 184, width + 2, height + 2, "#DDDBED", 10)
        c.saveState()
        cut = c.beginPath()
        cut.roundRect(LEFT, H - 185 - height, width, height, 9)
        c.clipPath(cut, stroke=0, fill=0)
        # Give the PDF object a content-derived ID independent of the checkout path.
        screenshot = ImageReader(BytesIO(image.read_bytes()))
        c.drawImage(screenshot, LEFT, H - 185 - height, width=width, height=height, mask="auto")
        c.restoreState()
        self.text(LEFT, 559, "WHY I BUILT THIS", 9, "Mono", PURPLE)
        self.paragraph(
            LEFT,
            580,
            "I fixed a named-field update bug in jsonpath-ng. Filtering already worked, so a test of "
            "the wrong operation would have told a user to upgrade too early. I wanted a tool that "
            "showed exactly which call ran, on which version, and where its prediction fell short.",
            523,
            11.2,
            15.5,
            lines=3,
        )
        data = [
            (
                f"{original['original']} to {passed}",
                f"{original['reports']} issues",
                "On the original failures, the revised assistant verified seven full results and four narrower checks.",
            ),
            (
                "197 issues",
                "First study",
                "The original seven groups span 58 projects. Page 5 separates development and new trials.",
            ),
            (
                "6 workers",
                "One example",
                "The Turkish translation above ran twice on each revision, followed by a test replay.",
            ),
        ]
        for i, (number, label, paragraph) in enumerate(data):
            x = LEFT + i * 180
            self.line(632, x=x, end=x + 164)
            self.text(x, 655, number, 13.3, "Bold")
            self.text(x + 164, 655, label, 9.4, "Medium", PURPLE, right=True)
            self.paragraph(x, 674, paragraph, 164, 10.2, 14.4, lines=4)
        self.line(738)
        self.link(LEFT, 760, "Original issue #104", ISSUE, 9.5)
        self.link(181, 760, "Merged fix #259", PR, 9.5)
        self.link(305, 760, "Bharani Kudala on GitHub", PROFILE, 9.5)
        self.text(RIGHT, 760, "LOCAL PROTOTYPE", 8.5, "Mono", DIM, right=True)
        c.showPage()

    def runtime(self, demo):
        self.header(2)
        self.text(LEFT, 104, "Why did an empty list create an option?", 25.4, "Bold", limit=528)
        self.paragraph(
            LEFT,
            132,
            "In Marshmallow, an extra label created a choice that did not exist. The local model selected "
            "an example from the report. The expected result was an empty list. I locked the proposal "
            "before testing it on either revision.",
            520,
            11.2,
            15.6,
            lines=3,
        )
        self.box(LEFT, 190, 528, 127, INK, 10)
        self.text(
            58, 213, "MARSHMALLOW #2869    /    FIRST PROPOSAL    /    QWEN3 4B", 8.9, "Mono", LAVENDER
        )
        self.text(58, 238, demo["call"], 10.3, "Mono", WHITE, limit=495)
        self.line(254, "#424158", x=58, end=554)
        for i, (title, value, color) in enumerate(
            [
                ("BEFORE    /    TEST FAILED", demo["outputs"][0], "#FFA4AE"),
                ("AFTER    /    TEST PASSED", demo["outputs"][1], "#8DEBC4"),
            ]
        ):
            x = 58 + i * 254
            self.text(x, 276, title, 8.5, "Mono", color)
            self.text(x, 299, value, 14.1, "Mono", WHITE)
        self.text(LEFT, 348, "HOW IT WORKS", 9, "Mono", PURPLE)
        stages = [
            (
                "Index",
                "I rank source definitions and tests using identifier matches, BM25, embeddings and links between the two. Indexing reads source without importing the project.",
            ),
            (
                "Plan",
                "A literal parser handles explicit assertions. Otherwise a local model can search, read and propose a typed call in up to four turns. Unclear cases can stop with a question.",
            ),
            (
                "Approve",
                "The maintainer reviews the input and expectation. Each edit invalidates the preview. The model cannot run code, install dependencies or change a file.",
            ),
            (
                "Verify",
                "Each snapshot gets two fresh workers and a replay of the generated unittest. I compare types, values and exceptions. An unstable or unavailable result stays inconclusive.",
            ),
        ]
        for i, (verb, detail) in enumerate(stages):
            y = 373 + 57 * i
            self.text(LEFT, y, verb, 12, "Bold")
            self.paragraph(142, y, detail, 428, 10.4, 14.2, lines=3)
            if i < 3:
                self.line(y + 40)
        self.box(LEFT, 596, 528, 103, PALE, 10)
        self.text(58, 619, "The runtime is part of the product", 13, "Bold")
        self.paragraph(
            58,
            639,
            "A bounded queue supports cancellation and tracks latency, rejected tool requests and token use. "
            "I tested macOS sandboxing and separate Docker and Podman workers. The experiment used macOS. "
            "A receipt binds the exact check to both snapshots for replay.",
            488,
            10.5,
            14.2,
            lines=4,
        )
        self.link(LEFT, 721, "Original report", demo["url"], 9.8)
        self.link(163, 721, "Upstream fix", demo["merge"], 9.8)
        u = demo["usage"]
        self.text(
            290,
            721,
            f"{u['input_tokens']:,} TOKENS IN   /   {u['output_tokens']:,} OUT   /   1 TURN",
            8.6,
            "Mono",
            DIM,
            limit=277,
        )
        self.bottom()

    def trial(self, study):
        self.header(3)
        groups = study["groups"]
        self.text(LEFT, 104, "First trial, four approaches", 27, "Bold", limit=528)
        self.paragraph(
            LEFT,
            130,
            "The model arms shared Qwen3 4B weights. Only Still Broken? had numbered examples "
            "and argument bindings in these groups. Two AI reviewers judged the frozen proposals "
            "without seeing the planner or outputs. Both had to accept a proposal for it to count.",
            522,
            11,
            15.5,
            lines=3,
        )
        self.text(LEFT, 199, "SUCCESSFUL FIRST CHECKS    /    ALL REPORTS", 9, "Mono", PURPLE)
        self.box(LEFT, 214, 528, 30, PALE, 5)
        self.text(53, 233, "Planner", 10.2, "Medium")
        columns = [(304, "Recent"), (424, "Linked fixes"), (557, "Other projects")]
        for x, heading in columns:
            self.text(x, 233, heading, 10.2, "Medium", right=True)
        for i, (key, title) in enumerate(
            [
                ("workbench", "Still Broken?"),
                ("literal", "Literal parser"),
                ("mini", "mini-SWE-agent"),
                ("aider", "Aider"),
            ]
        ):
            y = 267 + i * 29
            tone = PURPLE if not i else BODY
            self.text(53, y, title, 11, "Bold" if not i else "Regular", tone)
            for pos, cohort in enumerate("ABC"):
                group = groups[cohort]
                self.text(
                    columns[pos][0],
                    y,
                    f"{group['arms'][key]['primary']} / {group['n']}",
                    10.7,
                    "Mono",
                    tone,
                    right=True,
                )
            self.line(y + 9)
        a, b, c = (groups[k]["arms"]["workbench"] for k in "ABC")
        self.text(LEFT, 395, "Recent issues", 14.2, "Bold")
        self.paragraph(
            LEFT,
            416,
            f"I included questions and feature requests from six projects. Still Broken? proposed {a['proposed']} "
            f"checks. {a['stable']} ran consistently. Both AI reviewers saw the reported symptom in {a['visible']} of 72 reports. "
            "A relevant check can show the symptom is absent. Two withheld issues count as misses.",
            521,
            10.9,
            15.2,
            lines=4,
        )
        self.text(LEFT, 490, "Linked fixes and ten additional projects", 14.2, "Bold")
        self.paragraph(
            LEFT,
            511,
            "These groups required a stable difference across a merge. A stronger result requires a prediction "
            "before measurement, then a test that fails before the change and passes afterward. "
            f"Still Broken? met that bar on {b['red_green']} of 10 and {c['red_green']} of 25 issues, respectively.",
            520,
            10.9,
            15.2,
            lines=4,
        )
        self.box(LEFT, 581, 528, 99, INK, 10)
        self.text(58, 605, "What the comparison leaves open", 13.5, "Bold", WHITE)
        self.paragraph(
            58,
            627,
            "The Aider and mini-SWE-agent adapters had read-only access. They gained the same examples "
            "and argument bindings in the next study. Earlier model exposure to the reports is unknown. "
            "A separate developer study is ready. No participant outcomes have been collected.",
            489,
            10.45,
            14.4,
            "#EAE9F8",
            lines=4,
        )
        self.text(LEFT, 711, "NEXT    /    TESTS THAT PREDICT THE DESIRED RESULT", 8.9, "Mono", DIM)
        self.bottom()

    def transfer(self, rounds):
        self.header(4)
        self.text(LEFT, 104, "Can the test predict the fix?", 27, "Bold", limit=528)
        self.paragraph(
            LEFT,
            133,
            "The fourth planner can trace a transformation and check which result the reporter wants. "
            "I froze it before testing 16 new reports from ten projects. Each had an example and an "
            "expected output. Eight came from familiar projects. Three source indexes reached a limit.",
            525,
            11.1,
            15.5,
            lines=3,
        )
        current = rounds["G"]["summary"]
        prev = rounds["D"]["summary"]
        explicit = rounds["E"]["summary"]
        self.text(LEFT, 199, "EXACT OUTPUTS    /    16 ISSUES WITH LINKED FIXES", 9, "Mono", PURPLE)
        self.box(LEFT, 213, 528, 31, PALE, 5)
        self.text(53, 233, "Approach", 10, "Medium")
        cols = [
            (283, "Proposed", "proposed"),
            (355, "Stable", "stable"),
            (449, "Relevant change", "relevant_change"),
            (558, "Fail to pass", "primary"),
        ]
        for x, heading, _ in cols:
            self.text(x, 233, heading, 10, "Medium", right=True)
        for i, (key, title) in enumerate(
            [
                ("workbench", "Still Broken? v4"),
                ("v3", "Still Broken? v3"),
                ("literal", "Rules v4"),
                ("mini", "mini-SWE-agent"),
                ("aider", "Aider"),
            ]
        ):
            arm = current["arms"][key]
            y = 266 + i * 27
            tint = PURPLE if not i else BODY
            self.text(53, y, title, 10.8, "Bold" if not i else "Regular", tint)
            for x, _, metric in cols:
                self.text(x, y, f"{arm[metric]} / {current['n']}", 10.5, "Mono", tint, right=True)
            self.line(y + 9)
        self.paragraph(
            LEFT,
            408,
            "A relevant change needs a supported check with different, repeatable results. The final column "
            "also requires an expectation stated before execution. Two independent AI reviewers must accept "
            "the input and result. The exported test must fail before the merge and pass after it.",
            522,
            10.6,
            14.7,
            lines=4,
        )
        a = current["arms"]["workbench"]
        base = current["arms"]["literal"]
        self.text(LEFT, 480, "What did the model add?", 14, "Bold")
        self.paragraph(
            LEFT,
            501,
            f"The model helped surface {a['visible']} symptoms. Rules alone found {base['visible']}. Both restricted agents "
            f"also found {a['visible']}. Five checks hit missing imports, four returned unsupported objects and one "
            f"report got no proposal. Planning took a median of {a['planner_ms']['median'] / 1000:.2f} seconds on this Mac.",
            522,
            10.8,
            15.2,
            lines=4,
        )
        self.box(LEFT, 569, 528, 120, INK, 10)
        self.text(58, 594, "Only one early prediction passed the full test", 13.4, "Bold", WHITE)
        self.paragraph(
            58,
            616,
            f"On earlier samples, v2 predicted a complete test for {prev['arms']['workbench']['primary']} of {prev['n']} examples and "
            f"{explicit['arms']['workbench']['primary']} of {explicit['n']} reports with a stated goal. The third planner earned "
            f"{rounds['F']['summary']['arms']['workbench']['primary']} of {rounds['F']['summary']['n']} on small examples. "
            "All five methods solved the Marshmallow case on page 2. Different selection rules make a pooled success rate misleading.",
            492,
            10.6,
            14.7,
            "#EAE9F8",
            lines=4,
        )
        self.text(LEFT, 715, "NEXT    /    CONNECT EACH INPUT TO ITS REPORTED RESULT", 8.9, "Mono", DIM)
        self.bottom()

    def predictions(self, studies):
        self.header(5)
        self.text(LEFT, 104, "From a reproduced bug to a test", 26, "Bold", limit=528)
        self.paragraph(
            LEFT,
            131,
            "The original agent found 15 calls in 16 reports. Its only expected result was one the reporter disputed. "
            "I taught it to match each example to its own answer across code and prose. A second reading checks "
            "whether the reporter actually wanted that result.",
            524,
            11,
            15.4,
            lines=3,
        )
        self.box(LEFT, 181, 528, 101, INK, 10)
        item = next(c["draft"] for c in studies["G"]["cards"] if c["case"] == "G02")
        self.text(58, 203, "G02   /   ZERO IN TURKISH", 9.2, "Mono", LAVENDER)
        self.text(58, 225, item["call"], 12, "Mono", WHITE, limit=480)
        self.text(
            58,
            246,
            "The reporter supplied the spelling above the example. The original planner missed it.",
            10.3,
            "Regular",
            "#EAE9F8",
            limit=490,
        )
        self.text(58, 266, f"Before    {item['before']}    failed", 10.5, "Mono", WHITE)
        self.text(292, 266, f"After    {item['expected']}    passed", 10.5, "Mono", WHITE)
        self.text(
            LEFT, 311, "REGRESSION TESTS    /    FIRST ATTEMPT PER READER AND REPORT", 9.1, "Mono", PURPLE
        )
        columns = (239, 284, 365, 435, 506, 561)
        for x, label in zip(
            columns, ("Issues", "v4", "No model", "Backed", "Verified", "Exact"), strict=True
        ):
            self.text(x, 336, label, 9.6, "Medium", DIM, right=True)
        self.text(LEFT, 336, "Sample and phase", 9.6, "Medium", DIM)
        self.line(345)
        labels = {
            "G": "Original 16",
            "H": "Linked fixes",
            "I": "Wider search",
            "J": "Replication",
            "K": "Issue search",
            "L": "Package filter",
            "M": "Broad search",
            "N": "Continuation",
            "O": "New projects",
        }
        for i, (key, s) in enumerate(studies.items()):
            y = 360 + i * 18.5
            focus = s["phase"] == "unseen"
            if focus:
                self.box(LEFT - 4, y - 13, 536, 17, PALE, 3)
            self.text(LEFT, y, key + "   " + labels[key], 10.2, "Medium", INK, limit=107)
            self.text(
                151,
                y,
                {"unseen": "Unseen", "secondary": "Secondary", "development": "Dev"}[s["phase"]],
                9.4,
                "Medium",
                GREEN if focus else DIM,
                limit=56,
            )
            a = s["summary"]
            for col, (x, v) in enumerate(
                zip(
                    columns,
                    (
                        s["reports"],
                        s["original"],
                        s["literal"],
                        a["both_accept_test"],
                        a["success"],
                        a["direct_or_exception"],
                    ),
                    strict=True,
                )
            ):
                self.text(x, y, str(v), 10.4, "Mono", PURPLE if col == 4 else INK, right=True)
            self.line(y + 8)
        self.paragraph(
            LEFT,
            535,
            "Backed means two AI reviewers accepted the input and answer. Verified tests also produced stable "
            "observations and failed before the fix, then passed. Exact counts values or exceptions for the "
            "chosen call or field. The baselines are the original agent and the later reader with the model off.",
            524,
            10.2,
            14.2,
            lines=3,
        )
        self.text(LEFT, 588, "WHAT TRANSFERRED?", 9.2, "Mono", PURPLE)
        self.paragraph(
            LEFT,
            609,
            "G–J informed v9. Earlier readers verified 3 of 28 on H and none on I or J. The reviewed v9 reader "
            "verified none on K, L or M. After studying these failures, I added checks for assigned values, "
            "fields and exceptions. K–O show this revision, v10.",
            524,
            10.6,
            14.8,
            lines=3,
        )
        self.paragraph(
            LEFT,
            664,
            "The first broad search, M, stopped after a missing commit record. I added v10 to N during collection, "
            "before seeing those reports. I froze the new-project study O before reading any candidate fixes. It "
            "required an explicit example and an answer. The samples estimate different things.",
            524,
            10.6,
            14.8,
            lines=3,
        )
        self.link(
            LEFT,
            718,
            "Inspect the Turkish report",
            f"https://github.com/{item['repo']}/issues/{item['number']}",
            9.2,
        )
        self.text(RIGHT, 718, "NEXT    /    WHAT THE FIVE MISSES TAUGHT ME", 8.6, "Mono", DIM, right=True)
        self.bottom()

    def misses(self, studies):
        from benchmarks.grounding import app_controls

        self.header(6)
        items = {c["case"]: c["followup"] for c in studies["G"]["cards"] if "followup" in c}
        if set(items) != {"G05", "G13", "G14", "G15", "G16"}:
            raise ValueError("Check the original diagnostic cases.")
        report = items["G15"]
        start, after = report["first"], report["assisted"]
        if start["test"]["sha256"] != after["test"]["sha256"]:
            raise ValueError("The earlier comparison must use the same test.")
        self.text(LEFT, 104, "Five tests stopped during import", 25.7, "Bold", limit=528)
        self.paragraph(
            LEFT,
            131,
            "On the original 16 reports, two AI reviewers accepted every revised draft. Only 11 verified. "
            "I investigated the five blocked tests separately. Changing a dependency, the code under test "
            "or the chosen revision can change the answer, so these experiments earned no extra credit.",
            524,
            11,
            15.4,
            lines=3,
        )
        self.box(LEFT, 184, 528, 156, INK, 10)
        self.text(58, 206, "G15    /    WHICH REVISION WAS ACTUALLY BROKEN?", 9.2, "Mono", LAVENDER)
        self.text(58, 230, start["call"], 11.6, "Mono", WHITE, limit=480)
        self.text(58, 252, "Expected    " + start["expected"], 10.4, "Mono", WHITE, limit=480)
        self.line(265, "#434258", x=58, end=554)
        for x, label, sha, status in (
            (58, "Reported revision", after["base"], "Fail"),
            (232, "Parent of the fix", start["base"], "Pass"),
            (405, "Merged code", report["merge"], "Pass"),
        ):
            self.text(x, 287, label, 10.2, "Medium", LAVENDER)
            self.text(x, 313, sha[:8] + "   " + status, 11, "Mono", WHITE)
        self.paragraph(
            LEFT,
            367,
            "With a dependency and temporary version metadata, the test passed on both sides of the selected fix. "
            "It failed 105 commits earlier, on the revision in the issue. We can reproduce the old defect. "
            "This comparison cannot identify the pull request that fixed it.",
            524,
            10.9,
            15.4,
            lines=3,
        )
        self.text(LEFT, 437, "THE OTHER FOUR    /    ASSISTED REPLAYS", 9.3, "Mono", PURPLE)
        for i, (key, label) in enumerate(
            (
                ("G05", "Added a pinned Unidecode dependency. Two versions gave the same result."),
                ("G13", "Changed the import root and wrote a different check for a file URL."),
                ("G14", "Used a local dependency and temporary package metadata."),
                ("G16", "Split two large dictionaries into smaller modules. The source bytes changed."),
            )
        ):
            y = 464 + 25 * i
            self.text(LEFT, y, key, 10.6, "Mono", PURPLE)
            self.text(LEFT + 52, y, label, 10.5, limit=470)
            self.line(y + 8)

        def total(mode):
            return sum(
                (app_controls.run(name, mode) for name in app_controls.previous.SAMPLES), start=Counter()
            )

        model, rules = total("model"), total("literal")
        self.box(LEFT, 568, 528, 121, PALE, 10)
        self.text(58, 591, "WHAT THE MODEL ADDED    /    290 SYNTHETIC EXAMPLES", 9.1, "Mono", PURPLE)
        self.text(
            58,
            616,
            f"{model['correct']} supported results with the model, {rules['correct']} without it",
            14,
            "Bold",
            limit=490,
        )
        self.paragraph(
            58,
            639,
            f"Of 140 supported answers, the model missed {model['missed']}. Both versions left {rules['declined']} of 150 unsupported "
            "answers blank. These examples informed development. They isolate reading accuracy and "
            "cannot establish whether the code runs on real projects.",
            490,
            10.3,
            14.1,
            lines=3,
        )
        self.link(LEFT, 718, "Inspect the isort report", report["issue"], 9.2)
        self.text(RIGHT, 718, "NEXT    /    REVIEWING UNSUPPORTED ANSWERS", 8.6, "Mono", DIM, right=True)
        self.bottom()

    def editor(self, pairs, replay, field):
        tested = field["totals"]["local"]
        self.header(7)
        self.text(LEFT, 104, "Why I removed one-click answers", 26.2, "Bold", limit=528)
        self.paragraph(
            LEFT,
            132,
            "Before the redesign, the planner found the Turkish call but left its result open. I tried an "
            "extra model pass that could select an answer from the report. It had to cite the exact line. "
            "The example below shows why the feature initially looked promising.",
            525,
            11.1,
            15.5,
            lines=3,
        )
        self.box(LEFT, 188, 528, 107, INK, 10)
        self.text(58, 211, "NUM2WORDS  #346    /    EDITABLE TEACHING EXAMPLE", 8.9, "Mono", LAVENDER)
        self.text(58, 236, "num2words.num2words(0, lang='tr')", 13, "Mono", WHITE)
        self.line(249, "#434258", x=58, end=552)
        for x, label, value in [
            (58, "Before", "''"),
            (205, "After", "'sıfır'"),
            (352, "Source", "Report line 12"),
        ]:
            self.text(x, 275, label, 10, "Medium", LAVENDER)
            self.text(x + 51, 275, value, 10.8, "Mono", WHITE)
        self.paragraph(
            LEFT,
            322,
            f"After scoring the 16 reports, the editor offered {replay['offered']} answers. I tried each one in a simulation. "
            f"{replay['fail_then_pass']} tests failed before the fix and passed afterward. All six repeated known results. "
            "The original prediction score stays at zero.",
            524,
            10.7,
            15.1,
            lines=3,
        )
        self.text(LEFT, 389, "BLIND CHALLENGE    /    40 PAIRS OF FICTIONAL REPORTS", 9, "Mono", PURPLE)
        self.box(LEFT, 402, 528, 30, PALE, 5)
        for x, label in [
            (53, "Result selector"),
            (312, "Exact / offered"),
            (440, "False offers"),
            (557, "Pairs right"),
        ]:
            self.text(x, 422, label, 10, "Medium", right=x != 53)
        for i, (key, name) in enumerate(
            [
                ("original", "Original model"),
                ("rules", "Revised rules"),
                ("local", "Revised rules + model"),
            ]
        ):
            y = 454 + i * 27
            a = pairs["totals"][key]
            color = PURPLE if i == 2 else BODY
            self.text(53, y, name, 10.7, "Bold" if i == 2 else "Regular", color)
            for x, val in [
                (312, f"{a['exact']} / {a['offered']}"),
                (440, f"{a['overreach']} / 40"),
                (557, f"{a['complete_pairs']} / 40"),
            ]:
                self.text(x, y, val, 10.6, "Mono", color, right=True)
            self.line(y + 9)
        self.paragraph(
            LEFT,
            544,
            "An independent AI author supplied the target call. Each pair required one exact answer and one "
            "blank. The revised model made fewer false offers on the 40 ambiguous inputs. It missed 25 "
            "valid answers and tied rules on complete pairs.",
            524,
            10.7,
            15.1,
            lines=4,
        )
        self.box(LEFT, 604, 528, 91, PALE, 9)
        self.text(
            58,
            628,
            f"On {field['n']} new GitHub issues, just {tested['exact']} of {tested['offered']} offers was right",
            12.8,
            "Bold",
        )
        self.paragraph(
            58,
            649,
            f"Two AI readers agreed on {field['resolved']} reports with supplied calls. The model offered {tested['overreach']} answers where "
            f"both wanted a blank and {tested['wrong_value']} incorrect values. It even picked a day from a date. The optional "
            "reader now quotes the report and leaves the answer for the developer.",
            492,
            10.2,
            14.2,
            lines=3,
        )
        self.link(
            LEFT,
            718,
            "Inspect num2words #346",
            "https://github.com/savoirfairelinux/num2words/issues/346",
            9.3,
        )
        self.text(
            RIGHT, 718, "APPENDIX    /    RELEASE ADVICE AND TEST SEARCH", 8.6, "Mono", DIM, right=True
        )
        self.bottom()

    def bottom(self):
        self.line(738)
        self.link(LEFT, 760, "Bharani Kudala on GitHub", PROFILE, 9.5)
        self.text(
            RIGHT, 760, "LOCAL PROTOTYPE    /    AI-ASSISTED DEVELOPMENT", 8.1, "Mono", DIM, right=True
        )
        self.pdf.showPage()

    def second(self, study: dict, workflow: dict):
        self.header(8)
        self.text(LEFT, 104, "Did the test answer the question?", 28, "Bold", limit=528)
        self.paragraph(
            LEFT,
            131,
            "A local classifier trained on 300 synthetic examples proposes a test. My first safeguard, "
            "Evidence check, verifies inputs against the report. Claim check also asks whether the "
            "test measures what went wrong. It combines rules with a model trained on 164 pairs of reports.",
            524,
            11.15,
            15.6,
            lines=3,
        )
        self.text(LEFT, 193, "01   /   THE SAME 90 SYNTHETIC REPORTS FOR FIVE PLANNERS", 9, "Mono", PURPLE)
        self.paragraph(
            LEFT,
            214,
            "Only 30 reports had a supported test. An exact plan had to match the operation, inputs and "
            "reported release. Any test proposed for the other 60 was a false proposal.",
            524,
            10.7,
            15.2,
            lines=2,
        )
        columns = [LEFT + 10, 281, 365, 458, 559]
        self.box(LEFT, 245, 528, 24, PALE, 5)
        labels = ["Planner", "Exact / proposed", "Precision", "False / 60", "Mismatch*"]
        for i, label in enumerate(labels):
            self.text(columns[i], 261, label, 9.45, "Medium", INK, right=bool(i))
        methods = (
            ("claim", "Claim check"),
            ("ablation", "Without the pair model"),
            ("guard", "Evidence check"),
            ("local", "Local classifier"),
            ("rules", "Keyword rules"),
        )
        for i, (key, label) in enumerate(methods):
            scores = study["experiment"]["modes"][key]
            advice = study["consequences"][key]
            y = 288 + 25 * i
            self.text(columns[0], y, label, 10.4, "Bold" if not i else "Medium", PURPLE if not i else INK)
            values = [
                f"{scores['exact']} / {scores['proposed']}",
                f"{100 * scores['precision']:.1f}%",
                f"{scores['false']} / 60",
                f"{advice['mismatched']} / {advice['upgrades']}",
            ]
            for col, value in enumerate(values, 1):
                color = PURPLE if not i else BODY
                self.text(columns[col], y, value, 10.2, "Mono", color, right=True)
            self.line(y + 8)
        self.paragraph(
            LEFT,
            414,
            "* Upgrade suggestions based on a mismatched plan, assuming every proposal ran. I replayed 52 "
            "distinct plans across 266 release rows. Separate AI agents wrote and labelled these cases. "
            "The scoring rules were fixed locally before the run.",
            527,
            9.25,
            13.5,
            DIM,
            lines=3,
        )
        self.box(LEFT, 462, 528, 94, PALE, 9)
        self.text(LEFT + 15, 486, "What did the second model add?", 15.3, "Bold", INK, limit=500)
        self.paragraph(
            LEFT + 15,
            506,
            "The extra rules prevented 13 false proposals compared with Evidence check. The pair "
            "model caught one more. Its clue was a report where a dictionary worked in memory but failed "
            "when saved as JSON. The proposed test only built the dictionary.",
            497,
            10.6,
            14.8,
            lines=3,
        )
        self.text(LEFT, 590, "02   /   PRODUCT DECISION", 9, "Mono", PURPLE)
        self.text(LEFT, 616, "Keep the human review step", 18, "Bold")
        self.paragraph(
            LEFT,
            638,
            "Claim check identified the right operation on 23 of 30 reports and made five false proposals. "
            "My minimum was 24 correct operations and my limit was three false proposals. I kept the "
            "local classifier as the default and show disagreements before anyone runs a custom plan.",
            523,
            11,
            15.4,
            lines=3,
        )
        self.paragraph(
            LEFT,
            689,
            f"I then tested 30 new synthetic pairs. With every confirmation accepted, {workflow['mismatched']} of "
            f"{workflow['upgrades']} upgrade suggestions still used a mismatched plan. Both models could agree "
            "on the wrong test because they shared the same input parser.",
            523,
            10.65,
            15,
            DIM,
            lines=3,
        )
        self.bottom()

    def third(self, comparison: dict):
        self.header(9)
        self.text(LEFT, 104, "Why six recommendations went wrong", 26.4, "Bold", limit=528)
        scores = comparison["pairs"]
        earlier, current = scores["before"], scores["after"]
        self.paragraph(
            LEFT,
            131,
            "I traced the failures through the report, the test and the actual release results. I kept the "
            "classifier and changed the evidence required before the editor could suggest an upgrade.",
            526,
            11.15,
            15.6,
            lines=2,
        )
        self.box(LEFT, 169, 528, 81, INK, 9)
        for x, label, key, total in (
            (58, "MISMATCHED UPGRADES", "mismatched", "upgrades"),
            (312, "PAIRS HANDLED CORRECTLY", "pairs", "supported"),
        ):
            self.text(x, 193, label, 8.7, "Mono", LAVENDER)
            a = f"{earlier[key]} of {earlier[total]}"
            b = f"{current[key]} of {current[total]}"
            self.text(x, 229, a, 20.8, "Medium", "#DBD9ED")
            self.pdf.setStrokeColor(HexColor(LAVENDER))
            self.pdf.setLineWidth(1.4)
            arrow = x + 102
            self.pdf.line(arrow, H - 222, arrow + 16, H - 222)
            for dy in (-5, 5):
                self.pdf.line(arrow + 11, H - 222 + dy, arrow + 16, H - 222)
            self.text(x + 136, 229, b, 20.8, "Bold", WHITE)
        self.paragraph(
            LEFT,
            268,
            "Same 30 synthetic pairs before and after the fixes. Each pair requires an exact plan for the "
            "clear report and no advice for the other one. The simulation accepts every available match.",
            526,
            9.35,
            13.2,
            DIM,
            lines=2,
        )
        self.text(LEFT, 313, "03   /   FOLLOW THE EVIDENCE", 9, "Mono", PURPLE)
        problems = [
            (
                "3",
                "Which version failed?",
                "A log combined multiple releases or lost the labels. I now ask for the version from the failing run before selecting a test.",
            ),
            (
                "1",
                "The comparison was clear.",
                "Click 8.2.0 lost stderr and 8.1.8 captured it. The parser tied them. With 8.2.0 selected, I verified that 8.2.1 passed the check.",
            ),
            (
                "2",
                "The test lost the signal.",
                "Trimming hid a missing newline. A source lookup missed the number of conversions. Each case now gets a specific question.",
            ),
        ]
        for i, (count, heading, copy) in enumerate(problems):
            top = 329 + 52 * i
            self.line(top)
            self.text(LEFT + 2, top + 28, count, 17, "Bold", PURPLE)
            self.text(LEFT + 26, top + 26, heading, 10.8, "Bold", INK, limit=151)
            self.paragraph(LEFT + 185, top + 19, copy, 341, 10.05, 13.4, lines=3)
        self.line(485)
        self.paragraph(
            LEFT,
            506,
            f"I kept all {scores['paired']['correct_kept']} correct recommendations and recovered one. "
            "The same examples helped me design the fixes. Eleven clear reports still did not get a usable plan.",
            526,
            10.5,
            14.6,
            lines=2,
        )
        field = comparison["field"]["all_editor"]
        self.text(LEFT, 554, f"04   /   A SEPARATE REPLAY ON {field['n']} GITHUB ISSUES", 9, "Mono", PURPLE)
        self.box(LEFT, 570, 528, 90, PALE, 9)
        self.text(
            LEFT + 15, 594, "The command stopped before it could load the data.", 14.6, "Bold", limit=497
        )
        self.paragraph(
            LEFT + 15,
            614,
            f"Fiona expected 134 records and got none. The old editor suggested Click {comparison['example']['before']} "
            "because a test detected a change in output capture. The dataset was missing. The editor now "
            "asks what the command produced before it exited.",
            495,
            10.45,
            14.6,
            lines=3,
        )
        self.paragraph(
            LEFT,
            682,
            "The ten curated tests matched none of the 240 reports. The original editor offered one "
            "upgrade and the revised editor offered none. That left a harder product question. "
            "Could an issue supply the test it needed?",
            526,
            10.05,
            13.6,
            DIM,
            lines=3,
        )
        self.link(LEFT, 724, "Fiona issue #414", comparison["example"]["url"], 9.3)
        self.text(
            RIGHT,
            724,
            "Reproduce with python3 -m benchmarks.recheck --report",
            8.8,
            "Mono",
            DIM,
            right=True,
        )
        self.bottom()

    def fourth(self, coverage):
        self.header(10)
        self.text(LEFT, 104, "Can an issue supply its own test?", 28, "Bold", limit=528)
        self.paragraph(
            LEFT,
            131,
            "A better classifier could still select only ten tests. I added Example replay to extract a "
            "small operation from the report. A maintainer reviews its inputs before comparing releases. "
            "The app runs predefined library calls in separate processes. It never runs the reporter’s code.",
            525,
            11.05,
            15.6,
            lines=3,
        )
        groups = coverage["cohorts"]
        fresh = [g for g in groups.values() if g["fresh"]]
        n = sum(g["score"]["total"] for g in fresh)
        self.text(LEFT, 195, f"05   /   {n} UNSEEN GITHUB ISSUES", 9, "Mono", PURPLE)
        self.text(LEFT, 220, "How often did the check fit the report?", 17.8, "Bold")
        self.text(LEFT, 245, "Library", 9.5, "Medium", DIM)
        for x, label in [
            (251, "Reader 4"),
            (348, "Reader 5"),
            (458, "Symptom seen"),
            (570, "Match rate"),
        ]:
            self.text(x, 245, label, 9.5, "Medium", DIM, right=True)
        self.line(254)
        for i, (label, g) in enumerate(
            zip(["Click", "Python-Markdown", "python-dateutil"], fresh, strict=True)
        ):
            y = 274 + i * 28
            s = g["score"]
            self.text(LEFT, y, label, 10.6, "Medium")
            for x, count, color in [
                (251, g["previous"]["combined"], DIM),
                (348, s["combined"], PURPLE),
                (458, s["symptom_observed"], INK),
            ]:
                self.text(x, y, f"{count} / {s['total']}", 10.5, "Mono", color, right=True)
            self.text(
                RIGHT, y, f"{100 * s['combined'] / s['total']:.1f}%", 10.5, "Bold", PURPLE, right=True
            )
            self.line(y + 9)
        self.paragraph(
            LEFT,
            358,
            "Both readers saw the same 2014–2023 reports. Two AI reviewers judged fit before seeing outputs. "
            "A match required agreement and stable readings on two releases. Of 92 proposals, 45 missed that "
            "standard. A symptom required agreement on a common release. Maintainer validation is still open.",
            525,
            10,
            14,
            DIM,
            lines=3,
        )
        base = groups["development"]["score"]
        self.box(LEFT, 405, 528, 86, PALE, 9)
        self.text(LEFT + 15, 429, "The original 240 guided development", 15, "Bold", INK)
        self.paragraph(
            LEFT + 15,
            449,
            f"After the changes, {base['combined']} of those reports matched and {base['symptom_observed']} "
            "showed the symptom. The original audit found 104 without a behavior complaint and 37 tied to "
            "an environment or another app. Only 88 looked ready for a new check, spread over 45 behaviors.",
            495,
            10.2,
            14.4,
            lines=3,
        )
        self.text(LEFT, 522, "06   /   A ONE-RELEASE REGRESSION", 9, "Mono", PURPLE)
        self.text(LEFT, 546, "One heading, sixteen Markdown releases", 17.8, "Bold")
        self.paragraph(
            LEFT,
            568,
            "Python-Markdown #1712 reported a crash with a bare table-of-contents label. The merged "
            "test uses the same heading and extensions as the extracted example. Only one release missed its HTML assertion.",
            525,
            10.5,
            14.8,
            lines=2,
        )
        self.box(LEFT, 600, 528, 66, INK, 8)
        for i, (x, tag, output, tone) in enumerate(
            (
                (58, "3.4.4 to 3.11.2", "HTML on 13 releases", WHITE),
                (258, "3.11.3", "TypeError", "#FFBB80"),
                (405, "3.11.4 and 3.11.5", "HTML on both", WHITE),
            )
        ):
            self.text(x, 624, tag, 9.5, "Mono", LAVENDER)
            self.text(x, 647, output, 12.3, "Bold", tone)
        self.paragraph(
            LEFT,
            687,
            "Of 21 proposals on recent Markdown and dateutil issues, five had identical inputs and settings "
            "in a merged HTML test. Each exposed both passing and failing releases. Example replay gives no upgrade advice.",
            525,
            10.2,
            14,
            DIM,
            lines=2,
        )
        self.link(
            LEFT,
            724,
            "Python-Markdown #1712",
            "https://github.com/Python-Markdown/markdown/issues/1712",
            9.3,
        )
        self.link(
            194,
            724,
            "Merged assertion",
            "https://github.com/Python-Markdown/markdown/blob/2c96e36ba4750cf18583d62e2fcecff49e077419/tests/test_syntax/extensions/test_toc.py#L1618-L1631",
            9.3,
        )
        self.text(
            RIGHT, 724, "python3 -m benchmarks.coverage_upstream --report", 8.7, "Mono", DIM, right=True
        )
        self.bottom()

    def fifth(self, click, pytest, followups):
        self.header(11)
        self.text(LEFT, 104, "Where do you start if no test fits?", 28, "Bold", limit=528)
        self.paragraph(
            LEFT,
            131,
            f"On {click['n']} Click issues, keyword search found a file touched by the fix in "
            f"{click['methods']['keyword']['top3']} cases. It located a changed function by name and path "
            "in only seven. I wanted to know which tests a maintainer could actually reuse. The local "
            "search index covers 1,302 definitions across three libraries.",
            527,
            11.05,
            15.6,
            lines=3,
        )
        self.text(LEFT, 194, "07   /   SEARCH ON A DIFFERENT PROJECT", 9, "Mono", PURPLE)
        self.text(LEFT, 219, "Did one of the first three files change in the fix?", 17.3, "Bold")
        self.paragraph(
            LEFT,
            241,
            "I used later issue reports to search older checkouts. After testing on Click, I kept the "
            "rankers unchanged and tried pytest. Its older suite contains 2,209 tests in 105 files.",
            520,
            10.7,
            15.2,
            lines=2,
        )
        self.text(LEFT, 287, "pytest   /   80 issues", 10.5, "Mono", PURPLE)
        self.text(RIGHT, 287, "ISSUES WITH A HIT", 8.25, "Mono", DIM, right=True)
        methods = [
            ("largest", "Largest files first"),
            ("filenames", "File names alone"),
            ("names", "Test names and paths"),
            ("keyword", "Keyword with code identifiers"),
            ("dense", "Local embeddings"),
            ("hybrid", "Combined rankings"),
        ]
        for i, (key, label) in enumerate(methods):
            hit = pytest["methods"][key]["top3"]
            y = 311 + 23 * i
            color = PURPLE if key == "keyword" else BODY
            self.text(LEFT, y, label, 10.3, "Bold" if key == "keyword" else "Regular", color)
            self.box(220, y - 8, 277, 8, "#EFEEF6", 3)
            self.box(220, y - 8, 277 * hit / pytest["n"], 8, PURPLE if key == "keyword" else "#9B99B6", 3)
            self.text(RIGHT, y, f"{hit} / {pytest['n']}", 10.5, "Mono", color, right=True)
        self.box(LEFT, 451, 528, 87, INK, 9)
        self.text(LEFT + 15, 475, "Why keyword search still opens first", 15.7, "Bold", WHITE)
        self.paragraph(
            LEFT + 15,
            496,
            "Combining keyword and semantic ranks found two more files in the first three on pytest. "
            "For the first suggestion alone, keyword search led 48 to 41. It also led 28 to 23 on Click. "
            "The app lets maintainers compare all three rankings.",
            494,
            10.35,
            14.1,
            "#ECEBF9",
            lines=3,
        )
        methods = followups["click"]["search"]["methods"]
        best, base = methods["highlight"], methods["keyword"]
        self.text(LEFT, 570, "08   /   TEST RELEVANCE ON UNSEEN CLICK REPORTS", 9, "Mono", PURPLE)
        self.text(LEFT, 595, "Which test would you open first?", 17.8, "Bold")
        self.paragraph(
            LEFT,
            617,
            "I trained a logistic model on 418 report and test pairs. It picks one leading result or stays "
            f"silent. On {best['total']} new reports without a proposed check, two AI reviewers found "
            f"{best['useful']} of {best['offered']} highlights useful, including {best['direct']} direct matches. "
            f"Keyword search offered more leads, with {base['useful']} useful results out of {base['offered']}.",
            523,
            10.85,
            15.3,
            lines=3,
        )
        self.paragraph(
            LEFT,
            675,
            f"The model found {best['gained']} useful leads that keyword search missed and passed over "
            f"{best['lost']} useful defaults. The selected Click suite postdates the reports. "
            "The file study required a linked merge with test changes. Neither study measured time saved.",
            523,
            9.85,
            13.5,
            DIM,
            lines=3,
        )
        self.link(
            LEFT,
            724,
            "Click 8.1.8 source",
            "https://github.com/pallets/click/tree/934813e4d421071a1b3db3973c02fe2721359a6e/tests",
            9.2,
        )
        self.link(
            179,
            724,
            "pytest 8.3.4 source",
            "https://github.com/pytest-dev/pytest/tree/53f8b4e634c5066c4f797a87b20060edbb086240/testing",
            9.2,
        )
        self.link(323, 724, "Click #1064 · hit", "https://github.com/pallets/click/issues/1064", 9.2)
        self.link(452, 724, "Click #1823 · miss", "https://github.com/pallets/click/issues/1823", 9.2)
        self.bottom()


def main():
    benchmarks = ROOT / "benchmarks"
    import sys

    sys.path.insert(0, str(ROOT))
    from scripts.build_tour import drafting_results, featured_replay, verify_followup, verify_repository

    from benchmarks.assistance import transfer_score, recheck, field

    repository = verify_repository()
    rounds = {key: verify_followup(key) for key in ("D", "E", "F", "G")}
    demo = featured_replay(rounds["E"])
    studies = drafting_results()
    study = json.loads((benchmarks / "claim-results.json").read_text(encoding="utf-8"))
    workflow = json.loads((benchmarks / "workflow-results.json").read_text(encoding="utf-8"))
    comparison = json.loads((benchmarks / "review-card.json").read_text(encoding="utf-8"))
    click = json.loads((benchmarks / "location-results.json").read_text(encoding="utf-8"))
    pytest = json.loads((benchmarks / "transfer-results.json").read_text(encoding="utf-8"))
    coverage = json.loads((benchmarks / "coverage-replication-card.json").read_text(encoding="utf-8"))
    followups = json.loads((benchmarks / "coverage-followups-card.json").read_text(encoding="utf-8"))
    # Use the source snapshot date instead of ReportLab’s year-2000 fallback.
    os.environ.setdefault(
        "SOURCE_DATE_EPOCH",
        str(int(datetime.fromisoformat(max(s["recorded"] for s in studies.values())).timestamp())),
    )
    register_fonts()
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as temp:
        path = Path(temp) / "portfolio.pdf"
        canvas = Canvas(str(path), pagesize=letter, pageCompression=1, invariant=1)
        canvas.setCreator("Still Broken? · Local portfolio export")
        canvas.setAuthor("Bharani Kudala")
        canvas.setTitle("Still Broken? | An AI product engineering case study")
        canvas.setSubject("Release-aware bug reproduction for Python maintainers")
        sheet = Page(canvas)
        sheet.first(studies)
        sheet.runtime(demo)
        sheet.trial(repository)
        sheet.transfer(rounds)
        sheet.predictions(studies)
        sheet.misses(studies)
        sheet.editor(transfer_score.check(), recheck.check(), field.check())
        sheet.second(study, workflow["pairs"]["editor"])
        sheet.third(comparison)
        sheet.fourth(coverage)
        sheet.fifth(click["all"], pytest["all"], followups)
        canvas.save()
        brief_path = Path(temp) / "brief.pdf"
        brief = Canvas(str(brief_path), pagesize=letter, pageCompression=1, invariant=1)
        brief.setCreator("Still Broken? · Local portfolio export")
        brief.setAuthor("Bharani Kudala")
        brief.setTitle("Still Broken? | AI product engineering project brief")
        brief.setSubject("From a GitHub issue to a local regression test for Python")
        Page(brief).brief(studies)
        brief.save()
        path.replace(OUT)
        brief_path.replace(BRIEF)
    print(OUT.name)
    print(BRIEF.name)


if __name__ == "__main__":
    main()
