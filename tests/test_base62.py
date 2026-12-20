import pytest

from app import base62


def test_known_values():
    assert base62.encode(0) == "0"
    assert base62.encode(61) == "z"
    assert base62.encode(62) == "10"
    assert base62.encode(62**5) == "100000"


@pytest.mark.parametrize("n", [0, 1, 61, 62, 12345, 62**5, 2**63 - 1])
def test_roundtrip(n):
    assert base62.decode(base62.encode(n)) == n


def test_rejects_bad_input():
    with pytest.raises(ValueError):
        base62.encode(-1)
    with pytest.raises(ValueError):
        base62.decode("ab-c")
