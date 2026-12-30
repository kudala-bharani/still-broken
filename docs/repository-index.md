# How local repository search works

A maintainer can point Still Broken? at a Python checkout and ask which API and existing tests might explain a report. The index reads a bounded set of local files once. It keeps the original source bytes, their project-relative locations, and a searchable description of each public definition. Searching this snapshot never imports a module, runs a test, or executes a snippet from a report.

## Inspect a checkout

Run this from the Still Broken? project with Python 3.11 or later on macOS or Linux. Replace the example path and query with the project and symptom you want to inspect.

~~~python
from pathlib import Path
from workbench.index import scan

project = Path("/path/to/a/local/python/project")
current = scan(project)
print(current.info())

hits = current.search("books.Engine.decode([2]) returns the wrong unit", limit=3)
for hit in hits["symbols"]:
    print(hit["path"], hit["line"], hit["signature"], hit["signals"])
for hit in hits["tests"]:
    print(hit["name"], hit["calls"])
    print(current.source(hit["path"], hit["line"], hit["end"]))
~~~

The display path for a definition may be `src/books/engine.py`. The matching entry in `current.files` would be `books/engine.py`, relative to the Python import root. This read-only mapping contains source modules only. Test files remain searchable and available for display. `source()` requires an exact indexed display path, uses inclusive 1-based line numbers and returns at most 80 lines or 12 KiB. It never reopens the checkout.

The SHA-256 snapshot digest covers each accepted file's display path, import path and original bytes, including tests. Editing an excluded file leaves the digest unchanged. An edit made after scanning is picked up on the next scan. Results refer to a specific snapshot, so keep the digest alongside any saved decision.

## Compare a local commit

~~~python
from workbench.git_tree import scan_ref

base, commit = scan_ref(project, "HEAD~1")
print(commit, base.digest, current.digest)
~~~

Choose a revision directly when starting the local comparison. Valid inputs include `HEAD`, `HEAD~N` up to 1,000 generations, a local branch or tag such as `release/one` or `v1.0`, and a commit ID of at least seven hexadecimal digits. If a branch and a tag share a name, specify `refs/heads/name` or `refs/tags/name`. An annotated tag resolves to its commit. A missing commit or blob produces an error. Fetching, changing branches, mutating the index, and writing into the selected repository are outside this reader.

The reader requires a standard checkout root with a real `.git` directory and a trusted system Git at `/usr/bin/git`. It reads the selected loose or packed ref, then invokes Git with a fresh private metadata directory and only the selected local object database. It ignores repository and user Git configuration, hooks, replacement refs, external filters, attributes and inherited Git environment variables. Raw blobs are checked against their object IDs and go straight into the same in-memory snapshot builder. Only generated metadata and batch object IDs enter the temporary directory.

Use a stable local object store while scanning. Bare repositories, linked worktree pointer files, shared object alternates, object-store symlinks, special files, and nonstandard ref stores are unsupported. The reader skips committed symlinks and submodules. It limits packed ref metadata to 8 MiB, tree output to 16 MiB, object-store and tree listings to 100,000 entries each, and the comparison read to 25 seconds. It accepts SHA-1 and SHA-256 repositories where system Git supports the format.

## How candidates are selected

1. **Find importable source.** The scanner handles individual modules, package roots, namespace packages, common `src/`, `lib/` and `python/` layouts, and nested source roots such as `packages/name/src/`. Import roots are inferred from paths and package markers. No package setup script or project configuration runs. Ambiguous normalized module names are counted and only the first candidate is retained.
2. **Describe definitions.** An isolated Python process parses static syntax. It records file and line ranges, parameters, default expressions, annotations, method binding, constructor signatures, docstrings and a few literal call examples. A function or class in a private implementation module can have public re-export aliases. Class constructors use explicit `__init__` or `__new__` signatures and simple dataclass fields. Unknown inherited or generated signatures carry `signature_known=False`.
3. **Connect tests.** Static import, re-export and assignment tracing recognizes ordinary calls, common constructor-to-instance-method patterns, and simple literal `__all__` exports. Examples keep bounded literal arguments. Calls with computed arguments can still contribute a link without producing an example. These links describe source references. They do not prove execution or coverage.
4. **Rank the evidence.** Weighted BM25 uses identifiers, aliases, parameters, module names, docstrings and a short body excerpt. An offline, pinned [Potion model](embedding-notices.txt) adds 64-dimensional similarity for phrasing such as “automobile” and “car”. The index centers vectors separately for symbols and tests in corpora of at least four entries. It combines both scores and reciprocal ranks with qualified names, import aliases and traceback file or line references. A single pass boosts tests linked to highly ranked symbols and symbols referenced by explicitly named tests.

Each hit carries `signals` including BM25, cosine similarity, reference strength, file or line matches, and any link used for the final boost. Scores sort candidates within a query. They can exceed one and have no probability interpretation. A top result by itself cannot establish a reproduction or a fix.

## Inspect limits before drawing conclusions

`info()` exposes source and test file counts, separate byte totals, symbol and test counts, the digest, a per-reason `skipped` map, and `truncated`. A skipped directory counts once during a filesystem scan. A Git tree listing counts each excluded file separately. Hitting a size, depth, parser complexity or metadata cap sets `truncated`. Routine exclusions and syntax failures also appear under `skipped`, including when that flag is false.

| Scope | Bound |
| --- | --- |
| Files and input bytes | 1,500 files, 12 MiB combined, 512 KiB per file. Source gets priority over tests. |
| Local traversal | 100,000 entries, 24 directory levels |
| Static parsing | 80,000 AST nodes per file, 12 CPU seconds, 18 seconds of parser wall time |
| Indexed definitions | 6,000 public symbols and 6,000 tests, with an 18 MiB row budget before linking |
| Per definition | 48 ordinary parameters, 16 aliases, four literal examples |
| Retrieval | First 32,768 query characters, 160 lexical tokens, up to 50 results of each kind |

Only regular UTF-8 or ASCII Python files are eligible. The scanner excludes hidden paths, symlinks, linked files, virtual environments, vendored code, fixtures, generated and example directories, common setup scripts, sensitive filenames and several recognizable credential patterns. These heuristics can omit useful code and cannot detect every secret. Keep private snapshots and source excerpts local.

Dynamic imports, runtime monkey patches, generated APIs, custom packaging rules, complex inheritance and third-party dependencies may prevent a useful match. The static index can surface a callable that the isolated execution backend cannot load. Check the reported exclusions and source lines before interpreting a missing match.

## Verify locally

~~~sh
python3 -EsBS -m unittest discover -s tests -p 'test_repo_index*.py'
~~~

The tests create disposable Python packages and local Git histories. They cover snapshot immutability, path and size checks, directory swaps, re-exports, example extraction, ambiguous API names, traceback lines, semantic-only retrieval, Git history, ignored user settings, raw blob integrity and unchanged checkout contents. No remote repository is needed.
