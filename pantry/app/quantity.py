"""Reads piece counts from the free text of a Bring! item.

"2x", "3 Stück" or "2 Dosen" are counts. "500 g" or "1,5 l" describe the package and mean one piece.
"""

import re

_UNITS = (r"x|×|mal|stk\.?|stück|st\.?|pck\.?|pkg\.?|packung(?:en)?|packs?|dosen?|flaschen?|glas|gläser|becher|"
          r"tüten?|beutel|bund|netze?|kisten?|tafeln?|rollen?|tuben?")
_COUNT = re.compile(rf"\s*(?:(\d{{1,3}})\s*(?:{_UNITS})?|[x×]\s*(\d{{1,3}}))\s*", re.IGNORECASE)


def parse_quantity(description: str | None, maximum: int) -> int:
    match = _COUNT.fullmatch(description or "")
    return max(1, min(int(match[1] or match[2]), maximum)) if match else 1
