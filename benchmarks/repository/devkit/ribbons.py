"""Small package for development prompts. Only the isolated worker may import it."""


def stamp(text: str, *, prefix: str = "#") -> str:
    """Prefix the stripped label."""
    return prefix + text.strip()


def group(values, size=3):
    """Yield consecutive groups. Include the last partial group."""
    if size < 1:
        raise ValueError("size")
    for offset in range(0, len(values), size):
        yield values[offset : offset + size]


def split_label(text: str, separator=":"):
    """Return the two halves as a tuple, using the first separator."""
    left, _, right = text.partition(separator)
    return left, right


def repeat(label: str, times: int):
    """Repeat a label, trimming only whitespace around the result."""
    return (label * times).strip()


def width(label: str):
    """Count characters, excluding surrounding whitespace."""
    return len(label.strip())


class Tags:
    """Project labels used for searching."""

    def __init__(self, items):
        self.items = items

    def contains(self, tag, *, strict=False):
        """An exact or case-insensitive membership check."""
        return tag in self.items if strict else tag.lower() in [s.lower() for s in self.items]

    def join(self, sep=" "):
        """Return a single label using this separator."""
        return sep.join(self.items)
