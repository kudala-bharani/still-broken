"""Unsupported release APIs are distinct from observations and worker errors."""


class Unavailable(ImportError):
    """The adapter cannot perform the requested measurement on this release."""
