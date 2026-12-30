#!/usr/bin/env python3
"""Rebuild or verify the offline Potion pack from pinned local inputs."""

import argparse
import hashlib
import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(ROOT))

from stillbroken import embeddings as model  # noqa: E402

DESTINATION = ROOT / "stillbroken" / "potion-int8.bin"
INPUTS = {
    "tokenizer.json": (683_666, "e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50"),
    "model.safetensors": (7_559_256, "f95ffde02ad06f63ae38eb9d400038cd5ccaf8411ec3cb650c6025113f96cbb8"),
}
FLOAT_ROW = struct.Struct("<64f")


def read_pinned(directory: Path, filename: str) -> bytes:
    size, digest = INPUTS[filename]
    with (directory / filename).open("rb") as source:
        data = source.read(size + 1)
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"{filename} failed its SHA-256 check for {model.MODEL}@{model.REVISION}")
    return data


def float_rows(directory: Path) -> memoryview:
    """Only accept the pinned safetensors file with its single dense F32 tensor."""
    data = read_pinned(directory, "model.safetensors")
    start = 8 + struct.unpack_from("<Q", data)[0]
    size = model._ROWS * FLOAT_ROW.size
    expected = {"dtype": "F32", "shape": [model._ROWS, model.DIMENSIONS], "data_offsets": [0, size]}
    if json.loads(data[8:start]) != {"embeddings": expected} or len(data) != start + size:
        raise ValueError("Unexpected Potion tensor layout")
    return memoryview(data)[start:]


def build(directory: Path, rows: memoryview) -> bytes:
    vocab = json.loads(read_pinned(directory, "tokenizer.json"))["model"]["vocab"]
    if sorted(vocab.values()) != list(range(model._ROWS)):
        raise ValueError("Expected one token per row")
    data = bytearray(model._MAGIC)
    for row in FLOAT_ROW.iter_unpack(rows):
        # Symmetric per-row quantization, ties to even. Every source row is nonzero.
        scale = max(map(abs, row)) / 127
        data.extend(model._ROW.pack(scale, *(round(value / scale) for value in row)))
    data.extend("\n".join(sorted(vocab, key=vocab.get)).encode("utf-8"))
    if hashlib.sha256(data).hexdigest() != model.PACK_SHA256:
        raise ValueError("Rebuilt pack differs from its pinned SHA-256")
    return bytes(data)


def fidelity(rows: memoryview, packed: bytes) -> None:
    """Compare every decoded row against the original, including scale rounding."""
    cosines = []
    max_relative_error = 0.0
    for i, row in enumerate(FLOAT_ROW.iter_unpack(rows)):
        scale, *values = model._ROW.unpack_from(packed, len(model._MAGIC) + i * model._ROW.size)
        decoded = [value * scale for value in values]
        norm = math.hypot(*row)
        dot = math.fsum(x * y for x, y in zip(row, decoded))
        cosines.append(dot / (norm * math.hypot(*decoded)))
        error = math.hypot(*(x - y for x, y in zip(row, decoded))) / norm
        max_relative_error = max(max_relative_error, error)
    print(f"Compared {len(cosines):,} rows × {model.DIMENSIONS} dimensions with the original F32 tensor")
    print(f"Cosine similarity  mean {math.fsum(cosines) / len(cosines):.8f}  minimum {min(cosines):.8f}")
    print(f"Maximum relative L2 error  {max_relative_error:.8f}")
    if min(cosines) < 0.9999 or max_relative_error > 0.013:
        raise ValueError("Quantization exceeded the error budget")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source_url = f"https://huggingface.co/{model.MODEL}/tree/{model.REVISION}"
    parser.add_argument(
        "directory", type=Path, help=f"Local tokenizer.json and model.safetensors from {source_url}"
    )
    parser.add_argument("--check", action="store_true", help="Verify the existing pack without writing")
    args = parser.parse_args()
    rows = float_rows(args.directory)
    packed = build(args.directory, rows)
    fidelity(rows, packed)
    if args.check:
        if DESTINATION.read_bytes() != packed:
            raise SystemExit(f"{DESTINATION} differs from the rebuilt pack")
    else:
        DESTINATION.write_bytes(packed)
    print(f"{DESTINATION.name}  {len(packed):,} bytes  SHA-256 {model.PACK_SHA256}")


if __name__ == "__main__":
    main()
