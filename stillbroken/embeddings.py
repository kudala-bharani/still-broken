"""Offline, 64-dimensional Potion embeddings. See docs/embedding-notices.txt."""

import hashlib
import math
import re
import string
import struct
import unicodedata
from collections import Counter
from collections.abc import Iterator
from functools import cache
from importlib import resources

MODEL = "minishlab/potion-base-2M"
REVISION = "389b9f64be5aa4ae7a6bc6fe95ef20ce485ae5da"
DIMENSIONS = 64
PACK_SHA256 = "d361ff840d898b2bc4d10d239b628cbcdf63b08d3e7cab54f63072996db3f7da"

# Fixed header, one little-endian scale + 64 signed bytes per row, then UTF-8
# tokens separated by LF in the original row order. No executable serialization.
_MAGIC = b"SBPOT1\0\0"
_ROW = struct.Struct("<f64b")
_ROWS = 29_528
_SIZE = 2_227_601
_ZERO = (0.0,) * DIMENSIONS


@cache
def _model() -> tuple[dict[str, int], bytes]:
    with resources.files(__package__).joinpath("potion-int8.bin").open("rb") as source:
        data = source.read(_SIZE + 1)
    if len(data) != _SIZE or hashlib.sha256(data).hexdigest() != PACK_SHA256:
        raise ValueError("potion-int8.bin failed its SHA-256 check")
    words = data[len(_MAGIC) + _ROW.size * _ROWS :].decode("utf-8").split("\n")
    return {word: index for index, word in enumerate(words)}, data


# Match the pinned BERT tokenizer's clean_text and punctuation boundaries.
_ASCII = {i: None for i in range(128) if (i < 32 and i not in (9, 10, 13)) or i == 127}
_ASCII.update({ord(c): f" {c} " for c in string.punctuation})
_SPECIAL = re.compile(r"(\[(?:PAD|UNK|CLS|SEP|MASK)\])")
_CJK = re.compile(
    "[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
    "\U00020000-\U0002a6df\U0002a700-\U0002b73f\U0002b740-\U0002b81f"
    "\U0002b820-\U0002ceaf\U0002f800-\U0002fa1f]"
)


def _words(text: str) -> list[str]:
    if text.isascii():
        return text.translate(_ASCII).lower().split()
    # Approximate BERT normalization with Python's Unicode database.
    cleaned = []
    for char in unicodedata.normalize("NFD", text):
        category = unicodedata.category(char)
        if char in "\t\n\r":
            cleaned.append(" ")
        elif char == "\ufffd" or category == "Mn" or category.startswith("C"):
            continue
        elif char in string.punctuation or category.startswith("P") or _CJK.fullmatch(char):
            cleaned.append(f" {char} ")
        else:
            cleaned.append(char.lower())
    return "".join(cleaned).split()


def _pieces(word: str, vocab: dict[str, int]) -> list[int]:
    """Greedy WordPiece. A failed suffix makes the entire word unknown."""
    if len(word) > 100:
        return []
    pieces = []
    start = 0
    while start < len(word):
        prefix = "##" if start else ""
        # The longest entry in this vocabulary is 18 characters.
        for end in range(min(start + 18, len(word)), start, -1):
            index = vocab.get(prefix + word[start:end])
            if index is not None:
                pieces.append(index)
                start = end
                break
        else:
            return []
    return pieces


def _token_ids(text: str) -> Iterator[int]:
    vocab, _ = _model()
    # Recognize literal added tokens before normalization. Do not add CLS/SEP.
    for offset, part in enumerate(_SPECIAL.split(text)):
        if offset % 2:
            if part != "[UNK]":
                yield vocab[part]
        else:
            for word in _words(part):
                yield from _pieces(word, vocab)


def encode(text: str) -> tuple[float, ...]:
    """Return a unit vector, or 64 zeros for empty or wholly unknown text."""
    if not text:
        return _ZERO
    _, data = _model()
    total = [0.0] * DIMENSIONS
    for index, count in Counter(_token_ids(text)).items():
        scale, *values = _ROW.unpack_from(data, len(_MAGIC) + index * _ROW.size)
        weight = scale * count
        for i, value in enumerate(values):
            total[i] += value * weight
    # Normalizing the sum gives the same direction as normalizing the mean.
    norm = math.hypot(*total)
    return tuple(value / norm for value in total) if norm else _ZERO
