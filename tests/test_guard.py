import pytest

from netguard import resolve


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "10.0.0.1", "169.254.169.254", "::1"])
def test_private_addresses_are_refused(host):
    with pytest.raises(PermissionError):
        resolve(host, 80, False)


def test_odd_ports_are_refused():
    with pytest.raises(PermissionError):
        resolve("8.8.8.8", 22, False)


def test_public_address_is_allowed():
    assert resolve("8.8.8.8", 443, False) == ["8.8.8.8"]
