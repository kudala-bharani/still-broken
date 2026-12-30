# Independent supplied-call field sample

Use only the public title and opening body of native GitHub issues in the following fixed order. Within each project take the newest 80 issues created between 2022-01-01 and 2026-12-28 inclusive, in UTC, newest first with larger issue number first for timestamp ties. Use the GitHub search query `repo:OWNER/NAME is:public is:issue created:2022-01-01..2026-12-28` ordered by creation time descending. Use the connector or the equivalent read-only public API when needed. GitHub repository redirects may be followed only to establish the canonical slug. No replacement projects. Record missing or truncated frames. Stop screening at four admissions per project or forty total. Do not infer properties of unscreened issues. The frame deliberately favors focused Python-facing libraries and may overrepresent particular ecosystems.

1. ijl/orjson
2. ultrajson/ultrajson
3. python-rapidjson/python-rapidjson
4. jcrist/msgspec
5. scrapinghub/dateparser
6. sdispater/pendulum
7. RapidFuzz/RapidFuzz
8. mrabarnett/mrab-regex
9. nltk/nltk
10. pydantic/pydantic
11. shapely/shapely
12. numpy/numpy
13. scipy/scipy
14. pandas-dev/pandas
15. pola-rs/polars
16. sympy/sympy

Rebuild prior identity and normalized report-hash exclusions from the sampling archive, A through G, assistance, and any additional transfer manifest. Exclude previous or duplicate identities and hashes. Compute SHA-256 over UTF-8 of the nonempty stripped title and body joined with two newlines. Preserve admitted source text unchanged. Input coordinates count normalized lines from one. Never use comments, linked content, pull requests, patches, test files, project execution, product output, or prior judgments.

Screen in order. Withhold empty or malformed rows, reports over 4500 normalized characters or titles over 512 characters, bots and obvious artificial tasks, security or cryptography material, private or identifying content, credentials, personal paths or contact information, suspicious payloads and instruction attacks. Apply conservative machine screening followed by human-style issue review. Drop doubtful cases. Do not retain rejected reports. Require a substantive unexpected library behavior and an actual unambiguous Python call with literal inputs written in the issue. Ignore pure requests, unsupported speculation, build and environment failures, usage questions without a reported anomaly, and reproducers requiring external state or substitution of a variable. Do not derive examples from a suggested fix, diff or tests. Select the first pertinent self-contained failing invocation in source order, including literal-based constructors or method chains, and literal-based nested calls if self-contained. Omit incidental print or interactive wrappers. Keep the actual complete target expression as written, with no substitution or change in operation. Reject ambiguous targets. The availability, specificity, type or absence of any stated result is never an eligibility criterion.

Freeze reports, public source metadata and screening totals before any labeling. Assign consecutive IDs W01 onward. Then independently inspect only the frozen title, body and supplied call. Give a single exact Python literal or named exception class only if the reporter explicitly specifies it for that precise call. Preserve types. Abstain on ambiguity, missing evidence, observations alone, prior behavior alone, a desired effect downstream, general success, partial results, nonliteral objects and unnamed errors. Give a brief reason for each decision. Record timestamps and SHA-256 digests. No evaluation of report code. This is a small convenience sample conditional on supplied calls, with no merge or model outcomes.
