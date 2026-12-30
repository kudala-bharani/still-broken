"""Handwritten summaries of public reports, with the original sources linked.

These are editable starting points. There are no predetermined release outcomes.
"""

EXAMPLES = [
    {
        "id": "jsonpath-fields",
        "title": "Update and filter fail on lists and strings",
        "short": "Update and filter fail",
        "body": (
            "jsonpath-ng raises TypeError when I try to update a named field or filter it "
            "on a list or string. I expected those values to be left unchanged.\n\n"
            "parse('c').update(['c'], 2)\nparse('c').filter(lambda value: True, ['c'])\n"
            "parse('c').update('c', 2)\nparse('c').filter(lambda value: True, 'c')"
        ),
        "package": "jsonpath-ng",
        "repository": "jsonpath-ng/jsonpath-ng",
        "number": 104,
        "url": "https://github.com/jsonpath-ng/jsonpath-ng/issues/104",
    },
    {
        "id": "click-flag",
        "title": "Explicit boolean flags always return False",
        "short": "Boolean flag stays off",
        "body": (
            "Click 8.2.0 on Python 3.12.8. Passing --version still gives me False. "
            "The same flag worked on 8.1.8.\n\n"
            "@click.option('--version', type=click.BOOL, default=False, is_flag=True)\n\n"
            "I expect True when the option is present and False when it is omitted."
        ),
        "package": "click",
        "repository": "pallets/click",
        "number": 2897,
        "url": "https://github.com/pallets/click/issues/2897",
    },
    {
        "id": "pydash-samples",
        "title": "Requesting zero samples returns one item",
        "short": "Zero samples returns one",
        "body": (
            "pydash.sample_size([1, 2, 3], 0) returns one item. When the sample count "
            "is zero I expect an empty list, for lists and tuples alike."
        ),
        "package": "pydash",
        "repository": "dgilland/pydash",
        "number": 278,
        "url": "https://github.com/dgilland/pydash/pull/278",
        "kind": "pull",
    },
    {
        "id": "click-linked",
        "title": "Option parsing regression in Click 8.3.1",
        "short": "Optional value rejected",
        "body": (
            "After moving to Click 8.3.1 I still see the problem from #3130. Which release addresses this?"
        ),
        "package": "click",
        "repository": "pallets/click",
        "number": 3185,
        "url": "https://github.com/pallets/click/issues/3185",
        "linked": [
            {
                "title": "A bare option should use its flag value",
                "body": (
                    "@click.option('--number', is_flag=False, flag_value=1, default=0)\n\n"
                    "With no option I see 0. Providing a number works too. But --number "
                    "by itself requires an argument when it should print 1."
                ),
                "url": "https://github.com/pallets/click/issues/3130",
                "number": 3130,
            }
        ],
    },
]
