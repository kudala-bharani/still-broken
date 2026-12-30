"""Read short terminal transcripts as arguments only. Nothing launches a shell."""

from __future__ import annotations

from dataclasses import dataclass
import re
import shlex

_PROMPT = re.compile(
    r"^(?:(?:\([^)]{1,48}\)|\[[^\]]{1,64}\])\s*)?(?:>\s+)?"
    r"(?:[\w.-]{1,40}@[\w.-]{1,60}(?::[\w~./-]{1,130})?)?"
    r"(?:\$:?\s+|[%»❯>λ]\s+|.{1,90} » )"
)
_INLINE = re.compile(r"(?<!\x60)\x60([^\n\r\x60]{1,384})\x60(?!\x60)")
_LABEL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,71}")


@dataclass
class Display:
    label: str
    args: list
    options: dict
    proof: str
    script: bool
    following: list[str]
    assignments: list[str]


def _exports(before):
    """Only adjacent lines containing literal export assignments."""
    rows = []
    for line in reversed(before):
        body = _PROMPT.sub("", line.strip(), count=1)
        if not re.match(r"export[ \t]+[a-zA-Z][a-zA-Z0-9_]*=", body):
            break
        if len(body) > 384 or re.search(r"[\x60$;|><&*?\\\[\]{}#]", body):
            break
        try:
            fields = shlex.split(body)
        except ValueError:
            break
        if len(fields) != 2:
            break
        rows.append((line, fields[1].split("=", 1)))
    return list(reversed(rows))


def displays(text):
    lines = text.splitlines()
    entries = []
    console = False
    for i, line in enumerate(lines):
        if line.strip().startswith((chr(96) * 3, "~~~")):
            console = bool(
                re.fullmatch(
                    r"(?:\x60{3,}|~{3,})[ \t]*(?:console|shell(?:-session)?|sh|bash|terminal)",
                    line.strip(),
                    re.I,
                )
            )
            continue
        if len(line) <= 512:
            entries.append((line, lines[max(0, i - 4) : i], lines[i + 1 : i + 7], console))
    entries.extend((m[1], [], [], False) for m in _INLINE.finditer(text))
    for raw, before, following, console in entries:
        line = raw.strip()
        if not line or re.search(r"[ \t]{12}", line):
            continue
        prompt = _PROMPT.match(line)
        if not prompt and console:
            prompt = re.match(r"#[ \t]+", line)
        body = line[prompt.end() :] if prompt else line
        if re.search(r"[\x60$;|><&*?\\\[\]{}#]", body):
            continue
        try:
            parts = shlex.split(body)
        except ValueError:
            continue
        if not parts or "..." in parts or "…" in parts:
            continue
        if parts[0] == "env" and len(parts) > 1 and "=" in parts[1]:
            parts.pop(0)
        exports = _exports(before)
        env = dict(pair for _, pair in exports)
        while parts and re.match(r"^[A-Za-z][A-Za-z0-9_]*=", parts[0]):
            key, val = parts.pop(0).split("=", 1)
            env[key] = val
        launcher = parts[:2] in (["poetry", "run"], ["pipenv", "run"], ["uv", "run"])
        if launcher:
            parts = parts[2:]
        if not parts:
            continue
        python = re.fullmatch(r"(?:python|py|rpy|pypy)(?:3(?:\.\d+)?)?", parts[0])
        if python:
            parts.pop(0)
            if not parts or parts[0].startswith("-"):
                continue
        prog = parts.pop(0)
        script = bool(python or prog.startswith("./") or prog.endswith(".py"))
        if not (
            launcher or python or prompt or prog.startswith("./") or (parts and parts[0].startswith("-"))
        ):
            continue
        # Strip directory components lexically. No resolution or filesystem test.
        label = prog.rsplit("/", 1)[-1] if script else prog
        if not _LABEL.fullmatch(label):
            continue
        options = {"prog_name": label}
        if env:
            options["env"] = env
        yield Display(label, parts, options, line, script, following, [row for row, _ in exports])


def matches(display, command, symbol, filename, main, unique, scripts, confirmed):
    label = display.label
    if display.script and filename:
        return filename[1] == label
    if not unique:
        return False
    if label in (symbol, command["name"]):
        return True
    if display.script and scripts == {label}:
        if main:
            return True
        # A unique pasted command can omit the Python entry point. Require
        # a declared flag in a real launch line, including attached values.
        for p in command["params"]:
            if p["kind"] != "option":
                continue
            for d in p["decls"]:
                flag = d.split("/", 1)[0]
                if not flag.startswith("-"):
                    continue
                if any(
                    arg.partition("=")[0] == flag or len(flag) == 2 and arg.startswith(flag)
                    for arg in display.args
                ):
                    return True
    # An installed entry point may not have the Python function's name.
    # Require corroboration by the actual usage transcript.
    return label in confirmed


def prompt_answers(display, command):
    """Use only literal responses shown next to the corresponding prompt."""
    argv = display.args
    selected = [command]
    rest = argv
    while selected[-1].get("commands"):
        child = next(
            (c for c in selected[-1]["commands"] if c.get("registered_as", c["name"]) in rest), None
        )
        if child is None:
            break
        rest = rest[rest.index(child.get("registered_as", child["name"])) + 1 :]
        selected.append(child)
    labels = []
    for cmd in selected:
        help_names = cmd["attrs"].get("context_settings", {}).get("help_option_names", ["--help"])
        if any(h in argv for h in help_names):
            return {}, []
        for param in cmd["params"]:
            attrs = param["attrs"]
            prompt = attrs.get("prompt")
            if not prompt or attrs.get("prompt_required") is False:
                continue
            if any(arg.partition("=")[0] in param["decls"] for arg in argv):
                continue
            if prompt is True:
                key = max(param["decls"], key=lambda d: (d.isidentifier(), len(d)))
                prompt = key.lstrip("-").replace("-", " ").replace("_", " ")
            labels.append(prompt)
            confirm = attrs.get("confirmation_prompt")
            if confirm:
                labels.append("Repeat for confirmation" if confirm is True else confirm)
    if not labels:
        return {}, []
    if len(labels) > len(display.following):
        raise ValueError("The command needs an explicit prompt response.")
    answers, proof = [], []
    for label, line in zip(labels, display.following):
        prefix, colon, answer = line.strip().partition(":")
        before_choices = prefix.split(" (", 1)[0].split(" [", 1)[0]
        if not colon or before_choices.casefold() != label.casefold():
            raise ValueError("No corresponding prompt in the transcript.")
        answers.append(answer.removeprefix(" "))
        proof.append(line)
    return {"input": "\n".join(answers) + "\n"}, proof
