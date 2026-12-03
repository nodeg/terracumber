import os

import pygit2
import pytest

# Taken before the fixture below replaces it
REAL_CLONE = pygit2.clone_repository


@pytest.fixture(autouse=True)
def no_real_clone(monkeypatch):
    """Guard against cloning a repository from the network: the tests that go through a clone patch it.

    Only the clone is guarded. Git fetches, SSH/SFTP and HTTP are not blocked by this fixture."""
    def forbidden(*args, **kwargs):
        raise AssertionError("A unit test cloned a repository, pygit2.clone_repository must be patched")
    monkeypatch.setattr(pygit2, 'clone_repository', forbidden)


@pytest.fixture
def local_clone(monkeypatch):
    """Allow cloning from a folder of this machine, for the tests that build their own repository. A URL is refused."""
    def only_local(url, *args, **kwargs):
        if not os.path.isdir(url):
            raise AssertionError("Only a folder of this machine can be cloned in a unit test, not " + str(url))
        return REAL_CLONE(url, *args, **kwargs)
    monkeypatch.setattr(pygit2, 'clone_repository', only_local)
