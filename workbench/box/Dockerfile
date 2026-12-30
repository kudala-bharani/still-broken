# Optional wrapper around a reviewed, locally available CPython base.
# No repository content, package manager, shell step or external frontend.
ARG BASE=python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
FROM ${BASE}
ENV LANG=C.UTF-8 TZ=UTC
USER 65534:65534
ENTRYPOINT ["/usr/local/bin/python3", "-IBS", "-X", "utf8", "/payload/probe_worker.py", "container"]
