import pytest

from control_tower.local import LocalBackend


@pytest.fixture(scope="session")
def backend():
    return LocalBackend(":memory:")
