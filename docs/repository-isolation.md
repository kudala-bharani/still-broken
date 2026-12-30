# Running a local Python observation

A checkout can execute code as soon as Python imports it. The workbench stages selected source bytes and validates one explicit call. A fresh, isolated worker imports the staged package, makes the call and exits. Each repeat gets a new interpreter and a new temporary directory.

Run this check from the project root to verify the default backend on your machine.

```sh
python3 -B -c 'from workbench.isolate import available; print(available())'
```

A positive check means a toy package actually ran under the configured controls. A missing or unusable backend returns `unavailable`. There is no unsandboxed retry, dependency installation, repository build, registry pull or fallback to a network service.

## Choose a runtime

On macOS, `auto` uses the current CPython interpreter and the operating system's Seatbelt sandbox. On Linux it prefers a local Docker Unix socket, then native Podman. Pass `backend="macos"`, `"docker"` or `"podman"` to `run` to explicitly choose one. An explicit selection always fails closed if that backend is unavailable.

### macOS

The trusted worker starts under `python -IBS -X utf8`. It applies a deny-by-default profile **before** adding the staged directory to Python's import path. The profile grants read access to staged source and the interpreter's standard library, excluding `site-packages`. Executable file mappings are limited to the standard library's dynamic modules. It grants no network, file-write, process-launch or fork permission. Each startup checks that reading a known file outside the source tree, opening a device for writing and binding a loopback socket are denied.

Apple has deprecated the [sandbox interfaces](https://developer.apple.com/forums/thread/661939). The worker invokes Seatbelt in-process, which avoids granting permission to launch an interpreter after lockdown. A platform change or a host already inside another sandbox can make this backend unavailable. Keep those restrictions in place and use a supported machine or isolated Linux VM if needed.

The supervisor samples resident bytes and thread count using Darwin's [process task information](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/proc_info.h). A sample above 384 MiB or 32 threads terminates the worker. Short spikes can occur between samples. An unreadable live process also fails the run. For hard memory enforcement, use the Linux container backend.

### Local Docker or Podman

Use a trusted, preloaded Linux CPython image with `/usr/local/bin/python3`, cgroup v2 and the engine's default seccomp filter. Use a dedicated local runtime with no injected secrets. The optional [Dockerfile](../workbench/box/Dockerfile) pins the tested Python 3.12 slim Bookworm base by digest. The wrapper copies no project files and has no package installation step. You can also select an approved base image directly.

With the pinned base already available to the local Docker engine, prepare the wrapper and select the resulting full **image ID**. Adjust the Unix socket for a rootless engine if needed.

```sh
docker --host unix:///var/run/docker.sock build --network=none --pull=false \
  --tag stillbroken-probe:local workbench/box
export STILLBROKEN_BOX_IMAGE="$(docker --host unix:///var/run/docker.sock \
  image inspect --format '{{.Id}}' stillbroken-probe:local)"
```

For native Linux Podman with an approved image already loaded, use its local image ID. Substitute your local image name for `stillbroken-probe:local`.

```sh
image_id="$(podman --remote=false image inspect --format '{{.Id}}' stillbroken-probe:local)"
export STILLBROKEN_BOX_IMAGE="sha256:${image_id#sha256:}"
```

The runner accepts exactly `sha256:` followed by 64 lowercase hexadecimal characters. Tags and registry references are rejected. The Docker client receives an explicit local Unix endpoint and an empty private configuration directory. Podman runs locally with remote mode and HTTP proxy forwarding disabled. Every run uses `--pull=never`.

The container uses UID and GID 65534, drops all capabilities, disallows privilege escalation, disables health checks and persistent logs, and has a read-only root and one read-only payload bind mount. The payload contains the trusted worker, the validated request and staged source. The worker checks mount inventory, effective controls and cgroup limits before import. Unexpected volumes, writable root or payload, missing seccomp, extra network interfaces or ineffective limits prevent the call. The isolated network can have loopback only. See the [Docker run reference](https://docs.docker.com/reference/cli/docker/container/run/), [Docker network isolation](https://docs.docker.com/engine/network/drivers/none/), [resource limits](https://docs.docker.com/engine/containers/resource_constraints/) and [Podman run reference](https://docs.podman.io/en/latest/markdown/podman-run.1.html).

## What crosses the boundary

`run(files, spec, *, backend="auto", timeout=6.0, cancel=None)` receives a mapping of normalized import paths to frozen source bytes. No checkout directory, symlinks, Git metadata, environment file, daemon socket or host dependency cache is mounted. The runner stages only validated `.py` paths. The caller controls which approved modules are included. Package code can read all staged source, so exclude secrets before calling it.

```python
from workbench.isolate import run, validate_spec

files = {"example.py": b"def pair(a, b):\n    return (a, b)\n"}
spec = {"module": "example", "function": "pair", "args": [1, 2], "kwargs": {}}
validate_spec(spec)
result = run(files, spec)
# On success, result["value"] == {"$kind": "tuple", "items": [1, 2]}
```

The module must belong to the snapshot. Public aliases and re-exports of local Python definitions work. Nested implementation modules such as `package._core` are allowed. Private package roots, dunder segments, private callable names, builtins and aliases to external definitions are rejected. The request has no expression, script, shell or arbitrary import field. Regular strings are passed as data. A package may interpret its own arguments, which is one reason the OS boundary matters.

- `module`, `function`, `args` and `kwargs` are required. The worker checks argument binding before invoking a Python function or class.
- With `method`, the function must be a class. The worker constructs an instance and calls one public Python instance method using optional `method_args` and `method_kwargs`.
- Omit `observe` for a direct return. Choose `list` for bounded iteration, `sorted` for a bounded collection of one scalar type, `str` for explicit string conversion, or `attr:name` for one public attribute. These operations can execute package code.
- JSON values preserve type. Numbers must be finite and integers must fit within ±(2⁵³ − 1). Use `{"$kind":"tuple","items":[1,2]}` and `{"$kind":"bytes","hex":"00ff"}` for nested tuples and lowercase hexadecimal bytes in either direction. On input, `$kind` is reserved. On output, dictionaries with non-string keys or that reserved key use `{"$kind":"dict","items":[[key,value]]}` to avoid ambiguity.

| Limit | Per run |
| --- | --- |
| Snapshot runner | 2,000 files, 1 MiB each, 16 MiB total. The checkout index can apply stricter limits. |
| Request and reply | 16 KiB and 32 KiB UTF-8 JSON |
| Values | 128 items per collection, depth 12, 2,048 nodes per traversed tree |
| Worker | 4 CPU seconds, 48 open descriptors, no core dumps or regular file output, one process per UID limit for this worker |
| Container | One CPU, 384 MiB memory, 32 PIDs, private cgroup namespace |
| Host deadline | Six seconds by default, at most 60. Cancellation uses a callable returning true. Cleanup can add time. |

## Interpreting results

Only `ok` carries a measured value. `exception` carries the exception class name from a valid call. During a method probe, an exception from the constructor is an error, so it cannot be attributed to the method. Import failures, missing symbols, signature mismatches, OS errors, resource exhaustion and unsupported results are inconclusive. An unsupported object or oversized result yields `error` with `Unsupported return value.` The other statuses are `unavailable`, `timeout` and `cancelled`.

The supervisor discards standard output, standard error, exception messages and tracebacks. It bounds and validates a separate reply and permits only fixed diagnostics. Each result includes the backend and elapsed milliseconds. On interruption, the supervisor stops the local process and requests forced removal of its own uniquely named container. The engine also runs with automatic removal. Engine cleanup can be asynchronous. In a disposable Linux VM, Docker showed no entries immediately after timeout tests. Two Podman entries were visible briefly and were gone at the next check 30 seconds later. Their state during that interval was not recorded.

**Treat successful observations as untrusted data.** A package shares its interpreter with the measurement code and can influence the answer or catch a denied operation. A result applies to this snapshot, runtime and explicit call. It cannot attest to the package's integrity or establish that an entire issue is fixed. For unfamiliar or potentially hostile code, prefer a disposable VM with no secrets. Keep human review in the loop.

## Verification

```sh
STILLBROKEN_TEST_BOX=macos python3 -B -m unittest discover \
  -s tests -p 'test_repository_box*.py' -v
```

Set `STILLBROKEN_TEST_BOX` to `docker` or `podman` with the local image ID configured to exercise those engines. Naming the required backend makes unavailability a test failure. Without a selection, the live suite skips on unsupported hosts and the protocol, launch and supervisor checks still run.

The authored fixture covers package re-exports, methods, aliases, repeatability, typed results, censored diagnostics, bounded iterators, denied file access, process launching, network restrictions, cancellation, timeout and temporary-file cleanup. The supervisor tests include the Darwin race where process accounting disappears just before exit.
