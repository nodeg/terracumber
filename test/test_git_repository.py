"""The Git class against real repositories, created in a temporary folder: no network, nothing mocked"""
import os

import pygit2
import pytest

from terracumber.git import Git, ReferenceNotFoundError

SIGNATURE = pygit2.Signature('Test', 'test@example.com', 1700000000, 0)


class Origin:
    """A repository to clone from, with the commits 'one' (tagged v1, and the branch feature) and 'two' on master"""

    def __init__(self, folder):
        self.folder = str(folder)
        self.repo = pygit2.init_repository(self.folder, initial_head='master')
        first = self.commit('1', 'one', [])
        self.commit('2', 'two', [first])
        self.repo.create_reference('refs/tags/v1', first)
        self.repo.create_branch('feature', self.repo[first])

    def commit(self, text, message, parents):
        with open(os.path.join(self.folder, 'a.txt'), 'w', encoding='utf-8') as f:
            f.write(text)
        self.repo.index.add('a.txt')
        self.repo.index.write()
        return self.repo.create_commit('refs/heads/master', SIGNATURE, SIGNATURE, message,
                                       self.repo.index.write_tree(), parents)

    def tip(self):
        return self.repo.lookup_reference('refs/heads/master').target


@pytest.fixture
def origin(tmp_path):
    return Origin(tmp_path / 'origin')


@pytest.fixture
def clone_folder(tmp_path):
    return str(tmp_path / 'clone')


def content(folder):
    with open(os.path.join(folder, 'a.txt'), encoding='utf-8') as f:
        return f.read()


def test_a_new_folder_is_a_clone_of_the_branch(local_clone, origin, clone_folder):
    git = Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    assert content(clone_folder) == '2'
    assert git.cloning
    assert git.get_last_commit().id == origin.tip()


def test_a_new_folder_can_be_a_clone_of_a_tag(local_clone, origin, clone_folder):
    Git(origin.folder, 'v1', clone_folder, auth={}, auto=True)
    assert content(clone_folder) == '1'


def test_a_new_folder_can_be_a_clone_of_a_branch_that_is_not_the_default(local_clone, origin, clone_folder):
    git = Git(origin.folder, 'feature', clone_folder, auth={}, auto=True)
    assert content(clone_folder) == '1'
    assert git.get_last_commit().message == 'one'


def test_without_auto_nothing_is_cloned(origin, clone_folder):
    git = Git(origin.folder, 'master', clone_folder, auth={})
    assert git.repo is None
    assert not os.path.exists(clone_folder)


def test_the_credentials_depend_on_the_authentication(origin, clone_folder):
    user = Git(origin.folder, 'master', clone_folder, auth={'user': 'u', 'password': 'p'})
    assert isinstance(user.credentials, pygit2.credentials.UserPass)
    key = Git(origin.folder, 'master', clone_folder,
              auth={'private': '/k', 'public': '/k.pub', 'passphrase': 'x'})
    assert isinstance(key.credentials, pygit2.credentials.Keypair)
    assert isinstance(Git(origin.folder, 'master', clone_folder, auth={}).credentials, pygit2.KeypairFromAgent)


def test_the_last_commits(local_clone, origin, clone_folder):
    git = Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    assert [c.message for c in git.get_a_given_number_of_commits(1)] == ['two']
    assert [c.message for c in git.get_a_given_number_of_commits(5)] == ['two', 'one']
    assert git.get_a_given_number_of_commits(0) == []


def test_there_is_no_last_commit_for_a_reference_that_is_not_a_remote_branch(local_clone, origin, clone_folder):
    git = Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    git.ref = 'does-not-exist'
    assert git.get_last_commit() is None


class BrokenRepository:
    """What pygit2 raises when the repository cannot be read"""
    head = type('Head', (), {'target': None})()

    def lookup_branch(self, *args):
        raise pygit2.GitError('broken')

    def walk(self, *args):
        raise KeyError('broken')


def test_errors_reading_the_commits_are_logged_and_give_nothing(origin, clone_folder):
    messages = []
    logger = type('Logger', (), {'error': staticmethod(messages.append)})()
    git = Git(origin.folder, 'master', clone_folder, auth={}, logger=logger)
    git.repo = BrokenRepository()
    assert git.get_last_commit() is None
    assert git.get_a_given_number_of_commits(3) is None
    assert len(messages) == 2
    assert 'last commit' in messages[0] and 'commits' in messages[1]
    # Without a logger it is the same, without a message
    git.logger = None
    assert git.get_last_commit() is None
    assert git.get_a_given_number_of_commits(3) is None


def test_an_existing_folder_is_moved_to_the_state_of_the_remote(local_clone, origin, clone_folder):
    Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    # The remote moves on, and the clone has a change of its own that must not survive
    third = origin.commit('3', 'three', [origin.tip()])
    with open(os.path.join(clone_folder, 'a.txt'), 'w', encoding='utf-8') as f:
        f.write('local change')
    git = Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    assert content(clone_folder) == '3'
    assert git.reset_hard
    assert git.repo.head.target == third


def test_an_existing_folder_can_change_to_another_branch(local_clone, origin, clone_folder):
    Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    git = Git(origin.folder, 'feature', clone_folder, auth={}, auto=True)
    assert content(clone_folder) == '1'
    assert git.repo.head.shorthand == 'feature'


def test_an_existing_folder_can_change_to_a_tag(local_clone, origin, clone_folder):
    Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    git = Git(origin.folder, 'v1', clone_folder, auth={}, auto=True)
    assert content(clone_folder) == '1'
    assert git.tag
    assert not git.reset_hard


def test_a_reference_that_is_not_on_the_remote_is_an_error(local_clone, origin, clone_folder):
    Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    with pytest.raises(ReferenceNotFoundError) as error:
        Git(origin.folder, 'does-not-exist', clone_folder, auth={}, auto=True)
    assert 'does-not-exist' in str(error.value)
    assert origin.folder in str(error.value)


def test_tags_are_removed_and_fetched_again(local_clone, origin, clone_folder):
    git = Git(origin.folder, 'v1', clone_folder, auth={}, auto=True)
    git.checkout()
    assert git.ref_is_tag()
    assert git.remove_all_tags()
    assert not git.ref_is_tag()
    assert not git.remove_all_tags()  # there is none left
    git.refresh_local_repo()
    assert git.ref_is_tag()


def test_a_tag_that_moved_on_the_remote_is_followed(local_clone, origin, clone_folder):
    Git(origin.folder, 'v1', clone_folder, auth={}, auto=True)
    assert content(clone_folder) == '1'
    origin.repo.references.delete('refs/tags/v1')
    origin.repo.create_reference('refs/tags/v1', origin.tip())
    Git(origin.folder, 'v1', clone_folder, auth={}, auto=True)
    assert content(clone_folder) == '2'


def test_a_tag_that_is_gone_from_the_remote_is_removed_by_a_refresh(local_clone, origin, clone_folder):
    git = Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    git.repo.create_reference('refs/tags/stale', origin.tip())
    assert 'refs/tags/stale' in git.repo.listall_references()
    git.refresh_local_repo()
    assert 'refs/tags/stale' not in git.repo.listall_references()
    assert 'refs/tags/v1' in git.repo.listall_references()


def test_the_remote_of_the_url_is_found_or_created(local_clone, origin, clone_folder):
    git = Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    assert git.is_remote() == 'origin'
    assert git.refresh_local_repo() == ('origin', origin.folder)
    other = Git('https://example.com/some.group/repo.git', 'master', clone_folder, auth={})
    other.repo = git.repo
    assert other.is_remote() is False
    assert other.create_remote_from_url() == 'https---example-com-some-group-repo-git'
    assert other.is_remote() == 'https---example-com-some-group-repo-git'


def test_a_remote_that_the_clone_does_not_have_is_created_when_refreshing(local_clone, tmp_path, origin, clone_folder):
    other = Origin(tmp_path / 'other')
    git = Git(origin.folder, 'master', clone_folder, auth={}, auto=True)
    git.url = other.folder
    remote, url = git.refresh_local_repo()
    assert url == other.folder
    assert remote != 'origin'
    assert remote in [r.name for r in git.repo.remotes]
    assert git.repo.lookup_reference('refs/remotes/%s/master' % remote).target == other.tip()
