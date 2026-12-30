"""Prefer the failing branch when an example includes successful controls."""

from __future__ import annotations

import re


def _present(decl, argv):
    if not decl.startswith(("-", "+", "/")):
        return False
    for arg in argv:
        if arg == "--":
            break
        if arg.partition("=")[0] == decl:
            return True
        # Short counters such as -vvv are valid repeated occurrences of -v.
        if len(decl) == 2 and arg.startswith(decl) and arg[1:] == decl[1] * (len(arg) - 1):
            return True
    return False


def _priority(case, subject):
    spec = case["spec"]
    if spec["action"] == "help":
        if re.search(r"newline|line break|wrapp", subject):
            return 12 if any("\n" in p["attrs"].get("help", "") for p in spec["command"]["params"]) else 0
        return 10 if re.search(r"help|usage|metavar|epilog", subject) else 0
    if spec["action"] != "invoke":
        return 0
    score = 0
    command = spec["command"]
    args = spec["argv"]
    modes = spec["invoke"]
    if case["evidence"][-1].startswith("Error: "):
        score += 8
    if "color" in modes and command.get("context_color"):
        score += 10
    # Use the annotation on this exact call. Words elsewhere may describe
    # a different branch of the comparison.
    _, mark, note = case["evidence"][-1].partition("#")
    if mark:
        if re.search(r"\b(?:bug|fails?|wrong|regression|broken|unexpected)\b", note, re.I):
            score += 15
        elif re.search(r"\b(?:works?|ok|expected|correct|passes)\b", note, re.I):
            score -= 5
    if "env" in modes and re.search(r"env(?:var|ironment)", subject):
        score += 12
    if "input" in modes and re.search(r"prompt|confirm|input", subject):
        score += 12
    if "--help" in args and re.search(r"help|usage|metavar|epilog|show.default", subject):
        score += 12

    if "commands" in command and args and not args[0].startswith("-"):
        names = {child.get("registered_as", child["name"]): child for child in command["commands"]}
        if args[0] in names:
            help_flags = command["attrs"].get("context_settings", {}).get("help_option_names", ["--help"])
            if any(a in help_flags for a in args[1:]) and re.search(r"sub[- ]?command|group", subject):
                score += 12
            command = names[args[0]]
            if command.get("dispatch"):
                score += 8
        elif re.search(r"sub[- ]?commands?|command (?:typo|name)", subject):
            score += 18

    destinations = set()
    for param in command["params"]:
        if param["kind"] != "option" or not any(_present(d, args) for d in param["decls"]):
            continue
        attrs = param["attrs"]
        if attrs.get("count") and re.search(r"count|repeat|occurrence", subject):
            score += 12
        if "flag_value" in attrs:
            for dest in param["decls"]:
                if dest.isidentifier():
                    if dest in destinations and re.search(r"conflict|together|both|combin|order", subject):
                        score += 12
                    destinations.add(dest)
    return score


def prioritize(cases, text):
    # Exact ties retain the reporter's original order, including examples
    # with no title. Limit the displayed set only after comparing branches.
    subject = text.strip().partition("\n")[0][:512].lower()
    return sorted(cases, key=lambda item: _priority(item, subject), reverse=True)[:4]


def feature_only(text):
    """Keep a working example under a feature suggestion out of bug triage.

    A request for a change can still describe an observable failure. Require
    affirmative evidence of a request, and prefer the concrete failure when
    both appear. Raw code without a request is unaffected.
    """
    title = text.strip().partition("\n")[0][:512].lower().strip(" #")
    if not re.match(
        r"(?:\[(?:feature|proposal|enhancement)|feature request|add |allow |enable |support |"
        r"provide |improve |display |print |help (?:users?|people) |use .{1,48} for |"
        r"autocorrect |make it possible |request (?:to|for) |"
        r"unable to (?:customi[sz]e|configure) |(?:docs?|documentation)(?:\b|:))",
        title,
    ):
        return False
    # Ignore terminal transcripts and source comments here. A normal usage
    # error in a suggestion example is not itself a reported discrepancy.
    prose_lines = []
    fenced = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith((chr(96) * 3, "~~~")):
            fenced = not fenced
        elif not fenced and not line.startswith(("#", "Error:", "Usage:", "$", ">>>", "Try ")):
            prose_lines.append(line)
    prose = "\n".join(prose_lines).lower()
    failure = re.search(
        r"\b(?:regression|traceback|unexpected(?:ly)?|broken|crash(?:es)?|"
        r"silently (?:drops?|ignores?|fails?|overwrites?|discards?|returns?)|"
        r"fails? (?:with|when|to)|raises? (?:an? )?\w*(?:error|exception)|"
        r"assertionerror|(?:wrong|incorrect|invalid) (?:output|value|message|error|result)|"
        r"returns? (?:none|false|true) instead|stopped working|used to work|"
        r"(?:expected|actual) (?:result|behavior|behaviour)\s*:)",
        prose,
    )
    if failure:
        return False
    return bool(
        re.search(
            r"(?i)(?:\bfeature request\b|\b(?:would|could) (?:it|we|you) (?:be|add|support)|"
            r"\b(?:i|we) (?:want|suggest|would (?:like|love|prefer))\b|"
            r"\b(?:it |this )?would (?:be great|make more sense)|\bdesired (?:output|behavior|behaviour)|"
            r"\b(?:proposal|enhancement|suggestion|ideally|sample implementation)\b|"
            r"\bshould (?:help|inform|suggest|offer)\b|^docs?\b)",
            prose,
        )
    )
