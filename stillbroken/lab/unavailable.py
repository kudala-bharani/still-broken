"""Unsupported release APIs are distinct from observations and worker errors."""


class Unavailable(ImportError):
    """The adapter cannot perform the requested measurement on this release."""


class CalendarOverflow(ValueError):
    """A bounded calendar operation produced an out-of-range date."""
