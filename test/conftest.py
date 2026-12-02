import pygit2
import pytest


@pytest.fixture(autouse=True)
def no_real_clone(monkeypatch):
    """The unit tests must not clone a repository from the network: the tests that go through a clone patch it"""
    def forbidden(*args, **kwargs):
        raise AssertionError("A unit test cloned a repository, pygit2.clone_repository must be patched")
    monkeypatch.setattr(pygit2, 'clone_repository', forbidden)
