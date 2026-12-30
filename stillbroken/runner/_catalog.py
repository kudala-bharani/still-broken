"""Public operations and parameter contracts. Accept values, never executable source."""
from __future__ import annotations

import copy
import re


def _integer(default: int, minimum: int, maximum: int, description: str) -> dict:
    return dict(type="integer", default=default, minimum=minimum, maximum=maximum,
                description=description)


def _choice(default: str, options: list[str], description: str) -> dict:
    return dict(type="string", default=default, enum=options, description=description)


def _name(default: str) -> dict:
    return dict(type="string", default=default, pattern="^[a-z][a-z0-9_-]{0,23}$",
                minLength=1, maxLength=24, description="Long option name without the two dashes.")


def _field(default: str) -> dict:
    return dict(type="string", default=default, pattern="^[a-z][a-z0-9_]{0,23}$",
                minLength=1, maxLength=24, description="A single literal field name.")


def _probe(key: str, package: str, label: str, text: str, releases: str, **properties) -> dict:
    return {
        "id": key, "package": package, "label": label, "description": text,
        "parameters": {
            "type": "object", "additionalProperties": False, "properties": properties,
        },
        "defaults": {k: v["default"] for k, v in properties.items()},
        "releases": releases.split(),
    }


_JSONPATH = "1.7.0 1.8.0 1.9.0 1.9.1 1.18.0"
_CLICK_82 = "8.1.8 8.2.0 8.2.1 8.3.2 8.5.1"
_CLICK_84 = "8.3.3 8.4.0 8.4.1 8.4.2 8.5.0 8.5.1"
_PYDASH = "8.0.4 8.0.5 8.0.6 8.1.0"

_CATALOG = [
    _probe("jsonpath-nonmapping", "jsonpath-ng", "Named fields on lists and strings",
           "Updating or filtering a field on a non-mapping should leave it unchanged. "
           "Verify the same operation still works on a dictionary.", _JSONPATH,
           field=_field("c"),
           operations=_choice("both", ["both", "update", "filter"], "Method to invoke."),
           inputs=_choice("both", ["both", "list", "string"], "Non-mapping input type.")),
    _probe("click-typed-flag", "click", "Boolean flag with an explicit type",
           "A supplied boolean flag should be True. Compare the result when the flag "
           "is omitted and when Click infers its type.", _CLICK_82,
           name=_name("verbose"),
           typed=dict(type="boolean", default=True, description="Declare type=click.BOOL explicitly.")),
    _probe("click-optional-value", "click", "Option without an explicit value",
           "A bare option with is_flag=False and flag_value set should use that value. "
           "Compare the omitted option and an explicit argument.",
           "8.2.1 8.3.0 8.3.1 8.3.2 8.5.1",
           name=_name("number"),
           kind=_choice("integer", ["integer", "string"], "Use 0 / 1 or Default / Flag.")),
    _probe("pydash-sample-size", "pydash", "Sample count on a collection",
           "sample_size should return exactly the requested number of items, capped by "
           "the collection size. Check lists and tuples, an empty input and omitted count.",
           _PYDASH, size=_integer(3, 1, 32, "Number of input items."),
           count=_integer(0, 0, 64, "Requested sample count.")),
    _probe("click-float-clamp", "click", "FloatRange with integer boundaries",
           "Clamping should return a float even when the lower and upper limits are "
           "integers. Compare in-range and out-of-range conversions.", _CLICK_84,
           minimum=_integer(0, -1000, 1000, "Lower limit, strictly below the upper limit."),
           maximum=_integer(1, -1000, 1000, "Upper limit, strictly above the lower limit.")),
    _probe("click-exit-stderr", "click", "Captured stderr on early exit",
           "CliRunner should capture stderr in Result.output when a command calls "
           "sys.exit with a nonzero code. Compare stdout on the same exit.", _CLICK_82,
           exit_code=_integer(1, 1, 127, "Nonzero exit status.")),
    _probe("click-parameter-source", "click", "Parameter source during conversion",
           "A custom ParamType.convert should see whether a value came from a default "
           "or the command line. Check the source again in the command callback.",
           _CLICK_84, name=_name("value")),
    _probe("jsonpath-negative-index", "jsonpath-ng", "Negative array index",
           "A negative index outside the array should yield no matches. Compare valid "
           "indices and a positive index past the end.", _JSONPATH,
           size=_integer(1, 1, 32, "Length of the input array."),
           index=_integer(-2, -128, -1, "Negative index to look up.")),
    _probe("jsonpath-full-path", "jsonpath-ng", "Full paths as dictionary keys",
           "Paths from array wildcard matches should work as dictionary keys. Compare "
           "the values from those matches without hashing.", _JSONPATH,
           field=_field("name")),
    _probe("pydash-range-index", "pydash", "Index lookup in a range",
           "index_of on a range should agree with the list equivalent, both with and "
           "without a starting offset.", _PYDASH,
           start=_integer(10, -1000, 1000, "First value in the range."),
           stop=_integer(20, -1000, 1000, "Exclusive end of a range with up to 100 items."),
           step=_integer(2, 1, 100, "Positive step between values."),
           target=_integer(14, -1000, 1000, "Value to look up."),
           from_index=_integer(3, 0, 100, "Starting index of the second lookup.")),
]


def catalog() -> list[dict]:
    """Return independent, JSON-serializable probe definitions for the UI and planner."""
    return copy.deepcopy(_CATALOG)


def find_probe(probe_id: str) -> dict:
    if isinstance(probe_id, str):
        for probe in _CATALOG:
            if probe["id"] == probe_id:
                return probe
    raise ValueError("Unknown probe.")


def validate_params(probe_id: str, params: dict) -> dict:
    """Validate a partial parameter object and return a fresh, default-filled copy."""
    probe = find_probe(probe_id)
    specs = probe["parameters"]["properties"]
    if type(params) is not dict or params.keys() - specs.keys():
        raise ValueError("Expected an object with only this probe's parameters.")
    values = {**probe["defaults"], **params}
    for key, value in values.items():
        spec = specs[key]
        expected = {"integer": int, "boolean": bool, "string": str}[spec["type"]]
        if type(value) is not expected:
            raise ValueError(f"{key} must be a {spec['type']}.")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"Unsupported value for {key}.")
        if "pattern" in spec and not re.fullmatch(spec["pattern"], value):
            raise ValueError(f"Invalid {key}. Use a short, lowercase identifier.")
        if "minimum" in spec and not spec["minimum"] <= value <= spec["maximum"]:
            raise ValueError(f"{key} must be between {spec['minimum']} and {spec['maximum']}.")
    if probe_id == "click-float-clamp" and values["minimum"] >= values["maximum"]:
        raise ValueError("minimum must be less than maximum.")
    if probe_id == "pydash-range-index":
        n = len(range(values["start"], values["stop"], values["step"]))
        if not 1 <= n <= 100:
            raise ValueError("The range must contain 1 to 100 items.")
    return values
