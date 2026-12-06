"""Whitespace-token parser for numeric OR-Library capacitated instances."""

from hashlib import sha256
from pathlib import Path

from .models import FacilityLocationProblem

# Fingerprints identify the exact locally acquired files, not their filenames.
REFERENCE_BY_SHA256 = {
    "31fa9f6ad3c684c66392f0ad5dfa3dcd0262a404ea02a79238f9a1200071358e": ("cap41", 1040444.375),
    "fa065519070061e3eb897b5b91e22e053cc6a15e76297906294a56d90cfba27e": ("cap42", 1098000.450),
    "a19afbd39576615f9ecc69f1a4667c80ddb77878c09a656db9500e39763a8e46": ("cap43", 1153000.450),
    "d0ee030dbdc08e3d5f57cfc3337c546d85635b4ea9e14507bab91590696c3279": ("cap44", 1235500.450),
    "519deaa93fa8000e73a5d0f06149ef157b5b6a96d2711690178693f2547735ea": ("cap51", 1025208.225),
    "25242994e36e377b16fb9f943bb201641ee03682e84842764db6ab66d931214c": ("cap61", 932615.750),
    "dda7a533a674bd5c82766f58aa3ccb995f9cf7f776210f9aa1a7a49406ded8dc": ("cap71", 932615.750),
    "ebee3fd87144278f5559e80a87f1ab057147059f6b7f6b13e3691a2e73d03c70": ("cap81", 838499.288),
    "720045eef844a6515670deebd5e6ab0462294a204ea90c51bc536572989f51f6": ("cap91", 796648.438),
    "7f1d0e32808b8c1bd9e3f49ee42dd758abb5a157da63ed52182f22bd14919ebe": ("cap101", 796648.437),
    "16b09017bb73164a5490fe9cd71a36da9269c702e8559b542e23a84d4e25774a": ("cap111", 826124.713),
    "9fae6b8dc3ec29b75632615fda44ae97454f5bc2fb764b1a32cad86c80e78ff9": ("cap121", 793439.563),
    "3ea70c64d029f21a2065b588c4ffa7b0d60cab6ee82fd7775360e0f7e007b36a": ("cap131", 793439.562),
    "847111ac2d177ec63d992c107070c00136a92b43ca0e6c42bde92edc29bee542": ("capa_8000", 19240822.449),
    "8b5a21c69774590d4fe7f32c225da78282a024e1b857ef60ab8ab35ead52758e": ("capb_5000", 13656379.578),
    "d6809ad951343b135849a4802e1bb5731d15dd1155b8697a5cf16b0756f84b85": ("capc_5000", 11646596.974),
}


def identify_reference(data: bytes) -> dict[str, object] | None:
    reference = REFERENCE_BY_SHA256.get(sha256(data).hexdigest())
    if reference is None:
        return None
    return {"instance_id": reference[0], "objective": reference[1], "published_decimals": 3,
            "source": "https://people.brunel.ac.uk/~mastjjb/jeb/orlib/files/capopt.txt"}


def parse_or_library(text: str) -> FacilityLocationProblem:
    tokens = text.split()
    if any(token.lower() == "capacity" for token in tokens):
        raise ValueError("Capacity placeholders in capa, capb and capc are unsupported.")
    try:
        if len(tokens) < 2:
            raise ValueError("Missing dimensions")
        m, n = int(tokens[0]), int(tokens[1])
        if m <= 0 or n <= 0:
            raise ValueError("Dimensions must be positive")
        if len(tokens) != 2 + 2 * m + n * (m + 1):
            raise ValueError("Truncated instance or unexpected extra tokens")
        values = [float(token) for token in tokens[2:]]
        capacities = tuple(values[2 * i] for i in range(m))
        fixed = tuple(values[2 * i + 1] for i in range(m))
        offset = 2 * m
        demands = tuple(values[offset + j * (m + 1)] for j in range(n))
        costs = tuple(tuple(values[offset + j * (m + 1) + 1:offset + (j + 1) * (m + 1)]) for j in range(n))
        return FacilityLocationProblem(capacities, fixed, demands, costs)
    except (ValueError, OverflowError) as error:
        raise ValueError(f"Invalid OR-Library instance: {error}") from error


def load_or_library(path: str | Path) -> FacilityLocationProblem:
    return parse_or_library(Path(path).read_text(encoding="ascii"))