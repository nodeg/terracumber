import pygit2
import pytest


@pytest.fixture(autouse=True)
def no_real_clone(monkeypatch):
    """Guard against cloning a repository from the network: the tests that go through a clone patch it.

    Only the clone is guarded. Git fetches, SSH/SFTP and HTTP are not blocked by this fixture."""
    def forbidden(*args, **kwargs):
        raise AssertionError("A unit test cloned a repository, pygit2.clone_repository must be patched")
    monkeypatch.setattr(pygit2, 'clone_repository', forbidden)
