"""Identify comparison examples so their inputs do not replace the failing ones."""
from __future__ import annotations

import re
from dataclasses import dataclass

# Preserve dots in package versions and function calls, and commas in literals.
_BREAK = re.compile(
    r"(?<=[.!?;])[\t ]+|[,;]?[\t ]{1,12}\b(?:but|whereas|however|yet|while)\b[,]?\s+|"
    r"(?<= works),\s+|(?<= fine),\s+|(?<= passes),\s+|(?<= valid),\s+|(?<= correct),\s+|"
    r",\s+(?=(?:works|passes|fails|failed|breaks|throws|raises)\b)",
    re.I,
)
_WORKING = re.compile(
    r"\b(?:works|worked|passes|passed|succeeds|succeeded|success with|behaves normally|as expected|"
    r"(?:is|are|was|seems?) (?:fine|correct|valid|ok(?:ay)?|normal)|without errors?)\b|"
    r"^[*_# \t]*(?:success|positive control|control|working|passing)"
    r"(?: [\w -]{0,25})?(?:[:.]|$)", re.I | re.M)
_FAILING = re.compile(
    r"\b(?:fail(?:s|ed|ure|ing)?|broke(?:n)?|breaks?|crash(?:es|ed)?|wrong|incorrect(?:ly)?|"
    r"bug|loss|missing|loses?|lost|instead|expect(?:ed)? .{1,45} (?:get|got)|"
    r"no longer|stop(?:ped|s)|(?:not|isn.t|doesn.t|won.t|don.t|never)\s+(?:\w+ )?work\w*|"
    r"throw(?:s|n)?|raise[sd]?|Error|TypeError|IndexError|requires an argument|"
    r"stuck|ignored|(?:always|remains?|stays?) false)\b", re.I)
_SECTION = re.compile(
    r"^[*_# \t]*(working|success|pass(?:ing)?|control|fail(?:ing|ure)?|broken|actual|bad)"
    r"(?: +(?:case|example|version|result|input|control))?[*_ \t]*[:.]?[*_ \t]*$", re.I)
_PARAMETER = re.compile(
    r"--[a-z]|[-+]\d|\b(?:n|count|size|default|type)\s*=|\b\w{1,80}\s*\(|\b(?:"
    r"negative|zero|item|list|string|output|option|flag|value|samples?|range|size|number)\b", re.I)
_LITERAL = re.compile(r"""(?<!\w)(?:'[^'\n]{0,100}'|"[^"\n]{0,100}")""")


@dataclass(frozen=True)
class Focus:
    active: str
    controls: tuple[str, ...] = ()

    def quote(self, candidate: str, original: str) -> str:
        """Projection may join lines. Return only a span actually in the input."""
        if candidate in original:
            return candidate
        return max(
            (s for line in candidate.splitlines() if (s := line.strip()) and s in original),
            key=len, default="",
        )

    def swapped_roles(self) -> bool:
        """Avoid testing a healthy case as the symptom and a failure as the control."""
        if not self.controls:
            return False
        working = "\n".join(self.controls)
        for passing, failing in (
            (r"index_of.{0,70}\brange\b", r"\blists?\b"),
            (r"\bstderr\b", r"\bstdout\b"),
            (r"\b(?:convert|conversion)\b", r"\bcallback\b"),
            (r"\b(?:bare|alone|without a value)\b", r"explicit (?:argument|value)|--[\w-]{1,64}[= ]+\d+"),
        ):
            if (re.search(passing, working, re.I) and re.search(failing, self.active, re.I)
                    and not re.search(passing, self.active, re.I)):
                return True
        # The bare switch must be the failure for the optional-value probe.
        for option in re.findall(r"(?im)\bworks with (--[\w-]+)[.! ]*$", working):
            if re.search(re.escape(option) + r"(?:=|\s+)(?:\d+|[\w-]+[.! ]*$)", self.active, re.I):
                return True
        return False


def focus(text: str) -> Focus:
    """Keep failing clauses and shared context, including the original casing."""
    if not _WORKING.search(text):
        return Focus(text)
    active, controls = [], []
    control_block = False
    # A block headed "Working:" can contain a snippet on the following line.
    for line in text.splitlines():
        header = len(line) <= 96 and _SECTION.fullmatch(line)
        if header:
            control_block = header[1].lower() in {"pass", "passing", "control", "working", "success"}
            continue
        if not line.strip():
            control_block = False
            continue
        for part in _BREAK.split(line):
            piece = part.strip()
            if not piece:
                continue
            # A literal named "wrong" or "error" is data, not a symptom.
            wording = _LITERAL.sub("", piece)
            if _FAILING.search(wording):
                control_block = False
            elif control_block or _WORKING.search(wording):
                controls.append(piece)
                continue
            active.append(piece)
    remaining = "\n".join(active)
    if not controls or not remaining or not (_PARAMETER.search(remaining) or _FAILING.search(remaining)):
        return Focus(text)
    return Focus(remaining, tuple(controls))
