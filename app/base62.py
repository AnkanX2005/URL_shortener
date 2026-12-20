"""Base62 encoding: turns a big integer into a short string of 0-9 A-Z a-z."""

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
BASE = len(ALPHABET)  # 62
_INDEX = {ch: i for i, ch in enumerate(ALPHABET)}


def encode(number: int) -> str:
    if number < 0:
        raise ValueError("number must be >= 0")
    if number == 0:
        return ALPHABET[0]
    chars = []
    while number:
        number, remainder = divmod(number, BASE)
        chars.append(ALPHABET[remainder])
    return "".join(reversed(chars))


def decode(text: str) -> int:
    number = 0
    for ch in text:
        if ch not in _INDEX:
            raise ValueError(f"invalid base62 character: {ch!r}")
        number = number * BASE + _INDEX[ch]
    return number
