"""Extract a closed Click API plan from a literal call or narrowly specified claim."""

from __future__ import annotations

import ast
import re
import warnings

from .click_rank import feature_only
from .literals import literal as _literal

_BAD = (KeyError, TypeError, SyntaxError, OverflowError, ValueError, RecursionError)
_EXCLUDED = re.compile(
    r"(?i)\b(?:Windows|PowerShell|readline|PyCharm|Jupyter|PyPy|IPython|"
    r"thread(?:s|ing)?|subprocess|isatty|shell completion|autocomplete|"
    r"mypy|pyright|typeguard|monkeypatch|permission denied|"
    r"backspace|cursor|real terminal|broken pipe|UnicodeDecodeError)\b"
)
_REQUEST = re.compile(
    r"(?i)^(?:\[?(?:feature|request|docs?|documentation|proposal|enhancement)\b|"
    r"please |add |support |allow |enable |would it |how (?:to|do|can)|could (?:you|we))"
)
_FAILURE = re.compile(
    r"(?i)\b(?:bug|crash\w*|broken|fails?|error|exception|invalid|incorrect|"
    r"traceback|wrong|unexpected\w*|not (?:work\w*|applied|called)|"
    r"(?:attribute|type|assertion|value|runtime)error|instead|missing|"
    r"(?:not|no longer) (?:return\w*|display\w*|print\w*|accept\w*))\b"
)


def literal(node):
    # "true" and "null" in a Python call are identifiers, not JSON constants.
    if any(isinstance(part, ast.Name) for part in ast.walk(node)):
        raise ValueError("Unresolved argument.")
    return _literal(node)


def _case(name, summary, limit, evidence, **spec):
    return {
        "summary": summary,
        "limit": limit,
        "evidence": list(dict.fromkeys(evidence)),
        "spec": {"action": "api", "function": name, **spec},
    }


def _group_claims(text):
    if "command_class" in text and "AssertionError" in text:
        pair = re.search(
            r"(?m)^[ \t]*class (\w{1,48})\(click\.Command\):[ \t]*\r?\n[ \t]+pass[ \t]*\r?\n"
            r"(?:[ \t]*\r?\n){0,3}[ \t]*class (\w{1,48})\(click\.Group\):[ \t]*\r?\n"
            r"[ \t]+command_class[ \t]*=[ \t]*\1[ \t]*\r?\n(?:[ \t]*\r?\n){0,3}"
            r"[ \t]*@click\.group\(cls[ \t]*=[ \t]*\2\)[ \t]*\r?\n[ \t]*def (\w{1,48})\(\):",
            text,
        )
        if pair and (
            child := re.search(
                r"(?m)^[ \t]*@" + re.escape(pair[3]) + r"\.command[ \t]*\r?\n[ \t]*def \w{1,48}\(\):",
                text[pair.end() :],
            )
        ):
            yield _case(
                "custom_command_class",
                "Register a bare command on a group with command_class",
                "Uses fixed empty subclasses and the parameterless decorator. Records registration or an assertion failure without invoking either callback.",
                [pair[0].strip(), child[0].strip(), "AssertionError"],
            )

    if "make_pass_decorator" not in text:
        return
    chain = re.search(r"@click\.group\(chain[ \t]*=[ \t]*True\)", text)
    identity = re.search(r"(?i)\b(?:same|different) object\b", text)
    if not (chain and identity):
        return
    bindings = list(
        re.finditer(
            r"(?m)^[ \t]*([a-zA-Z_]\w{0,48})[ \t]*=[ \t]*click\.make_pass_decorator\("
            r"(dict|list),[ \t]*ensure[ \t]*=[ \t]*True\)[ \t]*\r?$",
            text[: chain.start()],
        )
    )
    if (
        len(bindings) != 2
        or {m[2] for m in bindings} != {"dict", "list"}
        or bindings[0][1] == bindings[1][1]
    ):
        return
    for outer, inner in (bindings, bindings[::-1]):
        stack = re.findall(
            r"(?m)^[ \t]*@"
            + re.escape(outer[1])
            + r"[ \t]*\r?\n[ \t]*@"
            + re.escape(inner[1])
            + r"[ \t]*\r?\n[ \t]*def \w{1,48}\(\w{1,48},[ \t]*\w{1,48}\):",
            text[chain.end() :],
        )
        if (
            len(stack) == 3
            and len(re.findall(r"(?m)^[ \t]*@\w{1,48}\.command\(\)", text[chain.end() :])) == 2
        ):
            yield _case(
                "passed_objects",
                "Compare passed objects between chained commands",
                "Applies the reported list and dict decorator order to a fixed group and two child callbacks. Records received argument types and object identity without using any application data.",
                [chain[0], identity[0], outer[0].strip(), inner[0].strip(), *stack],
                outer=outer[2],
            )


def _lifecycle(text):
    if "to_info_dict" in text and "ParamType" in text:
        blank = re.search(
            r"(?m)^[ \t]*class ([A-Za-z]\w{0,60})\(click\.ParamType\):[ \t]*\r?\n"
            r"[ \t]+pass[ \t]*\r?\n(?:[ \t]*\r?\n){0,3}[ \t]*\1\(\)\.to_info_dict\(\)",
            text,
        )
        if blank and (error := re.search(r"(?i)\b(?:has no attribute|missing) [`'\"]?name\b", text)):
            yield _case(
                "unnamed_type",
                "Inspect metadata for a parameter type without a name",
                "Calls to_info_dict on a fixed empty ParamType subclass named Unnamed. The class name in the result belongs to this check.",
                [blank[0].strip(), error[0]],
            )
    if ".with_resource(" in text:
        registration = re.search(
            r"(?m)^[ \t]*(?:(?:ctx|context)\.obj[ \t]*=[ \t]*)?(?:ctx|context)\.with_resource\("
            r"[a-zA-Z_]\w{0,56}(?:\([\w, ]{0,70}\))?\)[ \t]*\r?$",
            text,
        )
        if not registration:
            return
        if (
            (
                failure := re.search(
                    r"(?i)(?:exception|exc_type|traceback).{0,95}(?:none|missing|isn.t passed|not passed|not being passed)",
                    text,
                )
            )
            and (exit_fn := re.search(r"def __exit__\(self, ?\w{1,30}, ?\w{1,30}, ?\w{1,30}\)", text))
            and (raised := re.search(r"(?m)^[ \t]*raise (?:Exception|RuntimeError|ValueError)\(\)", text))
        ):
            yield _case(
                "resource_exit",
                "Trace exceptions through Context.with_resource",
                "Raises a fixed RuntimeError inside a Click context. A recorder checks the three arguments delivered to __exit__. No application resource is created.",
                [registration[0].strip(), failure[0], exit_fn[0], raised[0].strip()],
            )


def _iteration(text):
    if not re.search(r"(?i)\b(?:advance\w*|progress\w*|position|stall\w*)\b", text):
        return
    loop = re.search(
        r"(?m)^[ \t]*([a-zA-Z_]\w{0,48})[ \t]*=[ \t]*(?:list\(range\(([0-9]{1,3})\)\)|range\(([0-9]{1,3})\))[ \t]*\r?\n"
        r"[ \t]*with click\.progressbar\(\1\) as ([a-zA-Z_]\w{0,48}):[ \t]*\r?\n"
        r"[ \t]+for \w{1,48} in \1:[ \t]*\r?\n[ \t]+next\(\4\)[ \t]*\r?$",
        text,
    )
    if loop and not re.search(r"\b" + re.escape(loop[4]) + r"\.update\(", text):
        yield _case(
            "next_progress",
            "Compare next(bar) with normal iteration",
            "Uses the stated range and an in-memory stream reporting isatty=True. Records final positions and item counts, omitting delays and terminal rendering.",
            [loop[0].strip()],
            steps=int(loop[2] or loop[3]),
        )


def _claims(text):
    # Scope each symbol to its own assertion. A general traceback can refer to
    # many other existing attributes from the same library.
    for line in text.splitlines()[:384]:
        if not 1 <= len(line) <= 400:
            continue
        symbol = None
        if m := re.search(
            r"(?i:cannot import name) ['\"]([A-Za-z]\w{0,60})['\"] from ['\"]click((?:\.[a-z]{2,16})?)['\"]",
            line,
        ):
            symbol = m[2][1:] + "." + m[1] if m[2] else m[1]
        elif m := re.search(
            r"module ['\"]click((?:\.[a-z]{2,16})?)['\"] has no attribute ['\"]([A-Za-z]\w{0,60})['\"]",
            line,
        ):
            symbol = m[1][1:] + "." + m[2] if m[1] else m[2]
        elif m := re.search(
            r"(?<![\w.])click\.[a-z]{2,16}\.([A-Za-z]\w{0,60})[`'\"]? "
            r"(?i:isn't|is not|is no longer) (?:re-?)?exported as [`'\"]?click\.\1(?!\w)",
            line,
        ):
            symbol = m[1]
        elif m := re.search(
            r"(?i:\b(?:drops?|dropped|removed)) [`'\"]?click\.((?:[a-z]{2,16}\.)?[A-Za-z]\w{0,60})(?![\w(]|\.\w)",
            line,
        ):
            symbol = m[1]
        elif m := re.search(
            r"(?<![\w.])click\.((?:[a-z]{2,16}\.)?[A-Za-z]\w{0,60})[`'\"]? "
            r"(?i:(?:is )?(?:missing|removed|no longer (?:exposed|exported|available)|not (?:re-?)?exported))\b",
            line,
        ):
            symbol = m[1]
        if symbol and not re.search(r"(?i)\b(?:circular import|partially initialized|shadows?)\b", text):
            yield _case(
                "public_export",
                f"Check whether click.{symbol} is exposed",
                "Checks only whether this symbol is present on the named Click module. No attribute is called.",
                [line.strip()],
                symbol=symbol,
            )

        for method in re.finditer(
            r"\b(ParamType|Parameter|Option|Choice|Argument)\.(get_metavar|make_metavar|get_missing_message)\b",
            line,
        ):
            if re.search(r"(?i)\b(?:mandatory|required|positional|missing|unexpected)\b", line):
                yield _case(
                    "metavar_signature",
                    "Inspect " + method[0],
                    "Lists required and optional parameters on the library method. No third-party extension runs.",
                    [line.strip()],
                    symbol=method[0],
                )

    if (
        re.search(r"(?i)\bCommandCollection\b", text)
        and (
            failure := re.search(
                r"(?i)\bCommandCollection.{0,36}(?:doesn.t|does not|won.t|never|fails to)\s+"
                r"(?:run|call|invoke|trigger)s?\b.{0,50}\bcallback\w*\b",
                text,
            )
        )
        and (
            source := re.search(
                r"(?i)\b(?:original group|source group|group callbacks?|group.s callback)\b", text
            )
        )
    ):
        yield _case(
            "source_callback",
            "Trace callbacks of a composed group",
            "Combines one source group with one child. Records which callbacks run on child invocation. No plugin or application code runs.",
            [failure[0], source[0]],
        )

    # A contextmanager without a finally block can skip its post-yield
    # statements when a default Click command exits via SystemExit.
    if (
        (
            manager := re.search(
                r"(?m)^[ \t]*@(?:contextlib\.)?contextmanager[ \t]*\r?\n[ \t]*def (\w{1,60})\(\):[ \t]*\r?\n"
                r"(?:[ \t]*print[^\n]*\n)?[ \t]+yield[ \t]*\r?\n[ \t]+print[^\r\n]{1,100}",
                text,
            )
        )
        and (main := re.search(r"(?m)^[ \t]*@click\.command\(\)[ \t]*\r?\n[ \t]*def (\w{1,60})\(\):", text))
        and (
            use := re.search(
                r"\bwith "
                + re.escape(manager[1])
                + r"\(\):[ \t]*\r?\n[ \t]+"
                + re.escape(main[1])
                + r"\(\)[ \t]*\r?$",
                text,
                re.M,
            )
        )
        and re.search(
            r"(?i)\b(?:skip\w*|never|not (?:running|called|printed|executed)|missing)\b", text[:350]
        )
    ):
        yield _case(
            "after_yield",
            "Trace execution after a context manager yields",
            "A fixed generator records entry and resumption around a no-argument command, along with any SystemExit. Application bodies are omitted.",
            [manager[0].strip(), main[0].strip(), use[0]],
        )

    # mix_stderr on invoke is a different compatibility question from
    # mix_stderr on the CliRunner constructor.
    if (error := re.search(r"unexpected keyword argument ['\"]mix_stderr['\"]", text)) and (
        runner := re.search(r"(?m)^[ \t]*([a-zA-Z_]\w{0,48})\s*=\s*CliRunner\(\)", text)
    ):
        for m in re.finditer(r"\b" + re.escape(runner[1]) + r"\.invoke\(", text):
            if m.start() < runner.end():
                continue
            try:
                call, fragment = _span(text, m.start())
                keys = {k.arg for k in call.keywords}
                if (
                    len(call.args) not in (1, 2)
                    or not isinstance(call.args[0], ast.Name)
                    or len(keys) != len(call.keywords)
                    or keys not in ({"mix_stderr"}, {"mix_stderr", "catch_exceptions"})
                ):
                    continue
                options = {k.arg: literal(k.value) for k in call.keywords}
                yield _case(
                    "invoke_streams",
                    "Pass mix_stderr to CliRunner.invoke",
                    "Tests keyword compatibility using a fixed command and empty argv. The report's command and arguments are not run.",
                    [runner[0].strip(), fragment, error[0]],
                    **options,
                )
            except _BAD:
                continue

    if (
        (
            witness := re.search(
                r"(?i)(?:click\.testing|CliRunner).{0,74}stdout.{0,36}stderr.{0,36}(?:same|identical)\b.{0,36}",
                text,
            )
        )
        and re.search(r"(?i)\b(?:streams?|patch\w*|StringIO|objects?)\b", witness[0])
        and not re.search(r"\bmix_stderr[ \t]*=", text)
    ):
        yield _case(
            "stream_identity",
            "Compare the runner’s stdout and stderr objects",
            "Invokes a fixed command with default CliRunner settings. Compares stream identity before and during the call.",
            [witness[0]],
        )

    if m := re.search(
        r"(?i)@?click\.command\(\).{0,54}(?:(?:not|doesn.t|fails to) preserve|missing|loses?|drops?).{0,14}__name__",
        text,
    ):
        yield _case(
            "command_name",
            "Inspect the name of a decorated command",
            "Applies the default command decorator to a neutral function named sample_command. Compares name and __name__.",
            [m[0]],
        )

    # A group transcript supplies the exact no-argument invocation. Rebuild
    # only the exit behavior when the report does not specify parser settings.
    if (
        (exit_claim := re.search(r"(?i)\b(?:exit (?:status|code)|non[- ]zero (?:return|status))", text))
        and not re.search(
            r"invoke_without_command|no_args_is_help|@click\.(?:option|argument)|(?:^|\n)\s*def\s", text
        )
        and (
            usage := re.search(
                r"(?m)^[ \t]*[$%] ([\w][\w.+-]{0,87})[ \t]*\r?\nUsage: \1 \[OPTIONS\] COMMAND \[ARGS\]",
                text,
            )
        )
        and (
            status := re.search(
                r"(?m)^\$ echo \$\?[ \t]*\r?\n\d{1,3}\b", text[usage.end() : usage.end() + 700]
            )
        )
        and not re.search(r"(?m)^[ \t]*[$%] ", text[usage.end() : usage.end() + status.start()])
    ):
        yield _case(
            "group_exit",
            "Compare empty argv with explicit --help",
            "Checks the exit code and presence of usage text for a default Click group with one inert child. Other help content is omitted.",
            [exit_claim[0], usage[0], status[0]],
            program=usage[1],
        )

    if (
        "click.UNPROCESSED" in text
        and re.search(r"(?i)(?:double[- ](?:dash|hyphen)|bare [`'\"]--[`'\"])", text)
        and not re.search(r"@|(?m:^[ \t]*[$%] )|\b(?:disable|false)\b", text, re.I)
        and (first := re.search(r"(?i)\benable `?allow_interspersed_args\b", text))
        and (last := re.search(r"(?i)\benable `?ignore_unknown_options\b", text))
    ):
        yield _case(
            "end_options",
            "Inspect the -- separator in unprocessed arguments",
            "Uses one --example flag and a variadic UNPROCESSED argument. Compares parsed values with and without a leading --.",
            ["click.UNPROCESSED", first[0], last[0], "--"],
            allow_interspersed_args=True,
            ignore_unknown_options=True,
        )


# Only these literal calls can supply executable arguments. Recognize
# conversational snippets, doctest output and common Markdown fences.
_SIMPLE = {
    "": "echo secho style unstyle wrap_text confirm prompt confirmation_option ClickException",
    ".core": "batch",
    ".termui": "secho style unstyle confirm prompt",
    ".utils": "echo make_default_short_help",
    ".exceptions": "ClickException",
    ".formatting": "wrap_text",
    ".decorators": "confirmation_option",
}
_CALL = re.compile(
    r"(?m)^[ \t]*(?:>>>[ \t]+|`)?(?P<prefix>@|raise |if |assert |print\(|[A-Za-z_]\w{0,63}[ \t]*=[ \t]*)?"
    r"(?P<name>(?:[A-Za-z_]\w{0,63}\.){0,2}[A-Za-z_]\w{0,63})[ \t]*\("
)
_IMPORT = re.compile(
    r"(?m)^[ \t]*(?:>>>[ \t]+)?from click(?P<module>\.[a-z]{2,16})? import "
    r"(?P<name>[A-Za-z]\w{0,62})(?: as (?P<alias>[A-Za-z]\w{0,62}))?[ \t]*\r?$"
)
_MODULE_ALIAS = re.compile(
    r"(?m)^[ \t]*(?:>>>[ \t]+)?import click(?P<module>\.[a-z]{2,16})? as (?P<alias>[A-Za-z]\w{0,62})[ \t]*\r?$"
)
_SET = re.compile(
    r"(?m)^[ \t]*(?:>>>[ \t]+)?(?P<name>[A-Za-z_]\w{0,63})[ \t]*=[ \t]*(?P<value>[^\r\n]{1,384})[ \t]*\r?$"
)


def _ast(data):
    if len(data) > 640 or len(re.findall(r"[()\[\]{}*+\-/%]", data)) > 80:
        raise ValueError("Keep the call small.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
        return ast.parse(data, mode="eval").body


def _span(text, start):
    # Never evaluate a call. Parse a bounded fragment and inspect its typed
    # leaves only. A trailing attribute access or expression is not a literal.
    chunk = text[start : start + 641]
    for end in [m.end() for m in re.finditer(r"\)", chunk)][:8]:
        try:
            node = _ast(chunk[:end])
        except _BAD:
            continue
        if isinstance(node, ast.Call):
            tail = chunk[end:].partition("\n")[0].strip()
            if tail and not tail.startswith(("#", ":", ")", "`", "==")):
                break
            return node, chunk[:end]
    raise ValueError("Incomplete call.")


def _binding(node, prefix, proof):
    if not isinstance(node, ast.Name):
        return literal(node)
    assignments = [m for m in _SET.finditer(prefix) if m["name"] == node.id]
    if len(assignments) != 1:
        raise ValueError("Missing or repeated input.")
    item = assignments[0]
    if re.search(r"\b" + re.escape(node.id) + r"\b", prefix[item.end() :]):
        raise ValueError("The input could have been modified.")
    proof.append(item[0].strip())
    return literal(_ast(item["value"]))


def _parse_call(name, node, prefix, proof):
    if any(kw.arg is None for kw in node.keywords):
        raise ValueError("No spread arguments.")
    if len(node.args) > 1 + (name in ("batch", "wrap_text", "make_default_short_help")):
        raise ValueError("Unsupported positional values.")
    kwargs = {kw.arg: literal(kw.value) for kw in node.keywords}
    if len(kwargs) != len(node.keywords):
        raise ValueError("Duplicate argument.")
    if name == "confirmation_option":
        if node.args:
            raise ValueError("Only the default flag is supported.")
        return None, kwargs
    if not node.args:
        label = {
            "echo": "message",
            "secho": "message",
            "ClickException": "message",
            "make_default_short_help": "help",
            "batch": "iterable",
        }.get(name, "text")
        if label not in kwargs:
            if name in ("echo", "secho"):
                return None, kwargs
            raise ValueError("Missing input.")
        return kwargs.pop(label), kwargs
    value = _binding(node.args[0], prefix, proof)
    if len(node.args) == 2:
        k = {"batch": "batch_size", "wrap_text": "width", "make_default_short_help": "max_length"}[name]
        if k in kwargs:
            raise ValueError("Duplicate argument.")
        kwargs[k] = _binding(node.args[1], prefix, proof)
    return value, kwargs


def _prompt(text, name, value, options, proof):
    if type(value) is not str:
        return
    getter = re.search(r"click\.get_text_stream\((['\"])stdin\1\)\.read\(\)", text)
    mode = {}
    if getter:
        pipe = re.search(r"\becho (['\"])([^$`\\\r\n'\"]{1,100})\1 \| python(?:3)? [\w.-]+\.py\b", text)
        if not pipe or text.find(proof[-1]) < getter.end() or text.count(".read()") != 1:
            return
        mode = {"read_first": True}
        proof.extend([getter[0], pipe[0]])
        data = pipe[2] + "\n"
    else:
        blank = re.search(
            r"(?i)\b(?:press(?:ing)?|hit(?:ting)?) (?:the )?(?:return|enter)\b|"
            r"\b(?:empty (?:input|str)|entering nothing|blank (?:input|line))\b",
            text,
        )
        if not blank:
            return
        proof.append(blank[0])
        repeat = options.get("confirmation_prompt") or re.search(
            r"(?i)\b(?:multiple times|twice|again|second time|repeat\w*)\b", text
        )
        data = "\n\n" if repeat else "\n"
    summary = ("Read stdin before " if getter else "Check blank input to ") + "click." + name
    scope = (
        "Replays a literal pipe into a fixed stdin read, then calls Click with the stream exhausted."
        if getter
        else "Sends blank lines then EOF to the reported prompt. This does not emulate a terminal or its keyboard handling."
    )
    if options.get("hide_input"):
        scope += " CliRunner handles only blank input. No private answer is requested."
    yield _case(name, summary, scope, proof, value=value, options=options, input=data, **mode)


def _processor(text, call, proof):
    # Count the calls only. Never invoke or reconstruct the custom processor.
    options = {kw.arg: kw.value for kw in call.keywords}
    if (
        len(call.args) != 1
        or len(call.keywords) != 2
        or set(options) != {"default", "value_proc"}
        or not isinstance(options["value_proc"], ast.Name)
    ):
        return
    prompt = literal(call.args[0])
    default = literal(options["default"])
    if type(prompt) is not str or type(default) not in (int, float, str):
        return
    claim = re.search(
        r"(?i)\b(?:not|never|isn.t|doesn.t)\s+(?:being |get )?(?:called|invoked|run|applied)", text
    )
    if not claim:
        return
    label = re.escape(prompt + " [" + str(default) + "]:")
    supplied = re.search("(?m)^" + label + r" ([^\r\n]{1,120})\r?$", text)
    blank = re.search("(?m)^" + label + r"[ \t]*\r?$", text)
    if supplied and blank:
        yield _case(
            "processor",
            "Compare value_proc calls for typed and default input",
            "Counts calls with the two stated replies using an identity function. No custom code runs.",
            [*proof, supplied[0].strip(), blank[0].strip(), claim[0]],
            default=default,
            text=prompt,
            reply=supplied[1],
        )


def _exception_color(text):
    if "ClickException" not in text or "format_message" not in text:
        return
    # The user class is never interpreted. Recognize the single formatter
    # expression whose behavior our fixed ClickException subclass represents.
    claim = re.search(
        r"(?i)(?:ctx|context)\.colou?r.{0,45}(?:ignored|lost|doesn.t work|does not work)", text
    )
    formatter = re.search(
        r"(?m)^[ \t]*class ([A-Za-z]\w{0,48})\((?:click\.)?ClickException\):[ \t]*\r?\n"
        r"[ \t]+def format_message\(self\)(?:[ \t]*->[ \t]*str)?:[ \t]*\r?\n"
        r"[ \t]+return (click\.style\(self\.message,[^\r\n]{1,180}\))[ \t]*\r?$",
        text,
    )
    force = re.search(r"(?m)^[ \t]*(?:ctx|context)\.color[ \t]*=[ \t]*True[ \t]*\r?$", text)
    if not (claim and formatter and force):
        return
    raised = re.search(
        r"(?m)^[ \t]*raise (" + re.escape(formatter[1]) + r"\([^\r\n]{1,260}\))[ \t]*\r?$",
        text[force.end() :],
    )
    if not raised:
        return
    try:
        call, error = _ast(formatter[2]), _ast(raised[1])
        if (
            not isinstance(call, ast.Call)
            or not isinstance(error, ast.Call)
            or len(call.args) != 1
            or len(error.args) != 1
            or error.keywords
            or not isinstance(call.func, ast.Attribute)
            or call.func.attr != "style"
            or not isinstance(call.func.value, ast.Name)
            or call.func.value.id != "click"
            or not isinstance(call.args[0], ast.Attribute)
            or call.args[0].attr != "message"
            or not isinstance(call.args[0].value, ast.Name)
            or call.args[0].value.id != "self"
            or not isinstance(error.func, ast.Name)
            or error.func.id != formatter[1]
        ):
            return
        opts = {kw.arg: literal(kw.value) for kw in call.keywords}
        if not opts or len(opts) != len(call.keywords):
            return
        yield _case(
            "exception_color",
            "Compare color in normal and exception output",
            "A fixed ClickException formatter and secho use the same literal style and text. Compares redirected output with and without ctx.color=True. No application class runs.",
            [claim[0], formatter[0].strip(), force[0].strip(), raised[0].strip()],
            value=literal(error.args[0]),
            options=opts,
        )
    except _BAD:
        return


def _standalone(text, imports, snippet):
    # Console prompts and Markdown fences are presentation, not additional
    # program statements. A single direct snippet needs no issue title.
    if len(text) > 1200:
        return False
    lines = []
    for line in text.strip().splitlines():
        line = line.strip()
        if not line or line in imports or re.fullmatch(r"(?:```|~~~)(?:py(?:thon)?|pycon)?", line):
            continue
        line = line.removeprefix(">>> ").removeprefix("... ")
        if line != "import click":
            lines.append(line)
    return "\n".join(lines) == "\n".join(line.strip() for line in snippet.splitlines())


def _calls(text):
    aliases = {
        "click" + module + "." + name: (name, [])
        for module, names in _SIMPLE.items()
        for name in names.split()
    }
    for match in list(_IMPORT.finditer(text))[:16]:
        module = match["module"] or ""
        if module in _SIMPLE and match["name"] in _SIMPLE[module].split():
            aliases[match["alias"] or match["name"]] = (match["name"], [match[0].strip()])
    for match in list(_MODULE_ALIAS.finditer(text))[:16]:
        for name in _SIMPLE.get(match["module"] or "", "").split():
            aliases[match["alias"] + "." + name] = (name, [match[0].strip()])
    for m in list(_CALL.finditer(text))[:64]:
        if m["name"] not in aliases:
            continue
        name, imports = aliases[m["name"]]
        start = m.start("name")
        prefix = text[max(0, start - 1100) : start].rsplit("```", 1)[-1]
        if imports and text.find(imports[0]) > start:
            continue
        symbol = re.escape(m["name"].partition(".")[0])
        if re.search(
            r"(?m)^[ \t]*(?:(?:def|class) " + symbol + r"\b|" + symbol + r"[ \t]*=(?!=)|"
            r"(?:(?:from|import) (?!click\b)[\w.]+ ).{0,90}(?:import |as )" + symbol + r"\b)",
            text[:start],
        ):
            continue
        try:
            call, snippet = _span(text, start)
            proof = [*imports, snippet]
            if name == "ClickException" and m["prefix"] != "raise ":
                binding = re.fullmatch(r"([A-Za-z_]\w{0,63})[ \t]*=[ \t]*", m["prefix"] or "")
                if len(call.args) != 1 or call.keywords or not binding:
                    continue
                after = text[start + len(snippet) : start + len(snippet) + 480]
                subject = re.escape(binding[1])
                conversion = re.search(
                    r"(?m)^[ \t]*(?:assert |print\().{0,96}\bstr\(" + subject + r"\).{0,100}", after
                )
                if not conversion or re.search(
                    r"(?m)^[ \t]*" + subject + r"[ \t]*=", after[: conversion.start()]
                ):
                    continue
                proof[-1:] = [m["prefix"] + snippet, conversion[0].strip()]
                expr = call.args[0]
                suffix = ""
                if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
                    suffix = literal(expr.right)
                    expr = expr.left
                if not isinstance(expr, ast.Call) or not (
                    isinstance(expr.func, ast.Attribute)
                    and expr.func.attr == "style"
                    and isinstance(expr.func.value, ast.Name)
                    and expr.func.value.id == "click"
                ):
                    continue
                value, opts = _parse_call("style", expr, prefix, proof)
                yield _case(
                    "str_exception",
                    "Inspect a styled ClickException",
                    "Compares str(exception) with the message field for the literal style and suffix.",
                    proof,
                    value=value,
                    options=opts,
                    suffix=suffix,
                )
                continue
            if name == "prompt" and any(key.arg == "value_proc" for key in call.keywords):
                yield from _processor(text, call, proof)
                continue
            value, opts = _parse_call(name, call, prefix, proof)
            if name in ("prompt", "confirm"):
                yield from _prompt(text, name, value, opts, proof)
            elif name == "confirmation_option":
                if m["prefix"] == "@" and re.search(
                    r"(?i)\b(?:but|instead|wrong|missing|unexpected)\b.{0,40}\bprompt\b", text
                ):
                    yield _case(
                        name,
                        "Check the confirmation prompt",
                        "Captures the default prompt at EOF with just this confirmation option.",
                        proof,
                        value=value,
                        options=opts,
                    )
            elif name == "ClickException":
                if "stdout" in text and "stderr" in text and "CliRunner" not in text:
                    yield _case(
                        "raise_exception",
                        "Route a literal ClickException to redirected streams",
                        "Raises the specified message from one inert command with separate in-memory stdout and stderr.",
                        proof,
                        value=value,
                        options=opts,
                    )
            else:
                # An echo used to debug a larger command rarely describes
                # the defect. Require a direct call or an explicit API claim.
                standalone = _standalone(text, imports, snippet)
                if name in ("echo", "secho", "style", "unstyle") and (
                    re.search(r"@\w+\.(?:command|group|option|argument)\b", text)
                    or not (standalone or re.search(r"\b" + name + r"\b", text.strip().partition("\n")[0]))
                ):
                    continue
                if not (standalone or _FAILURE.search(text) or text.strip().endswith(snippet)):
                    continue
                yield _case(
                    name,
                    "Check Click " + name,
                    "Captures the literal call's return value or redirected output. No terminal or application code runs.",
                    proof,
                    value=value,
                    options=opts,
                )
        except _BAD:
            continue


def candidates(text):
    # HTML comments often contain instructions or deliberately hidden
    # workarounds. Mask their lines while leaving exact visible excerpts.
    if "<!--" in text:
        parts = text.split("<!--")
        text = parts[0] + "\n" + "\n".join(p.partition("-->")[2] for p in parts[1:])
    title = text.strip().partition("\n")[0].strip()
    if _EXCLUDED.search(text):
        return
    if _REQUEST.search(title) or feature_only(text):
        # A literal failing assertion can be embedded in a feature request.
        if re.search(r"(?m)^[ \t]*assert .{0,140}\bstr\(\w+\).{0,10}# fails\b", text):
            yield from (p for p in _calls(text) if p["spec"]["function"] == "str_exception")
        return
    yield from _claims(text)
    yield from _lifecycle(text)
    yield from _group_claims(text)
    yield from _iteration(text)
    yield from _exception_color(text)
    if not re.search(r"(?i)\bunittest\b", text):
        yield from _calls(text)
