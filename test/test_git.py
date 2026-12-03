from terracumber import git
import pygit2
import unittest
from unittest.mock import MagicMock, patch


class TestGit(unittest.TestCase):
    def setUp(self):
        self.repo_url = 'https://github.com/uyuni-project/terracumber.git'
        self.ref = 'master'
        self.folder = '/tmp/folder'
        self.username = 'myuser'
        self.password = 'mypassword'
        self.auto = True

    def test_init_credentials_user_password(self):
        credentials = pygit2.credentials.UserPass(self.username, self.password)
        self.repo = git.Git(self.repo_url, self.ref, self.folder, {'user': self.username, 'password': self.password})
        self.assertEqual(vars(self.repo.credentials), vars(credentials))

    def test_init_credentials_private(self):
        credentials = pygit2.credentials.Keypair('git', 'mykeypath', 'mypublicpath', 'mypassphrase')
        self.repo = git.Git(self.repo_url, self.ref, self.folder,
                            {'public': 'mypublicpath', 'private': 'mykeypath', 'passphrase': 'mypassphrase'})
        self.assertEqual(vars(self.repo.credentials), vars(credentials))

    @patch('terracumber.git.os.path.isdir', return_value=False)
    @patch('terracumber.git.pygit2.Repository')
    @patch('terracumber.git.pygit2.clone_repository')
    def test_clone(self, mock_clone_repository, mock_pygit2, mock_isdir):
        self.repo = git.Git(self.repo_url, self.ref, self.folder, {'user': self.username, 'password': self.password},
                            self.auto)
        self.assertTrue(self.repo.cloning)

    def git_with_repository(self, url=None, ref='mytag'):
        """A Git object that does not clone, with a mock as local repository"""
        repo = git.Git(url or self.repo_url, ref, self.folder, {'user': self.username, 'password': self.password})
        repo.repo = MagicMock()
        return repo

    def test_ref_is_tag(self):
        self.repo = self.git_with_repository()
        self.repo.repo.listall_references.return_value = ['refs/heads/master', 'refs/tags/mytag']
        self.assertTrue(self.repo.ref_is_tag())
        self.assertTrue(self.repo.tag)
        self.repo = self.git_with_repository(ref='mybranch')
        self.repo.repo.listall_references.return_value = ['refs/heads/master', 'refs/tags/mytag']
        self.assertFalse(self.repo.ref_is_tag())
        self.assertFalse(self.repo.tag)

    def test_is_remote(self):
        remote = MagicMock()
        remote.name = 'origin'
        remote.url = 'https://github.com/uyuni-project/terracumber.git'
        self.repo = self.git_with_repository()
        self.repo.repo.remotes = [remote]
        self.assertEqual(self.repo.is_remote(), 'origin')
        self.repo = self.git_with_repository('https://github.com/uyuni-project/terracumber2.git')
        self.repo.repo.remotes = [remote]
        self.assertFalse(self.repo.is_remote())

    def test_remove_all_tags(self):
        self.repo = self.git_with_repository()
        self.repo.repo.listall_references.return_value = ['refs/heads/master', 'refs/tags/mytag']
        self.assertTrue(self.repo.remove_all_tags())
        self.repo.repo.references.delete.assert_called_once_with('refs/tags/mytag')
        self.repo.repo.references.delete.reset_mock()
        self.repo.repo.listall_references.return_value = ['refs/heads/master']
        self.assertFalse(self.repo.remove_all_tags())
        self.repo.repo.references.delete.assert_not_called()

    def test_create_remote_from_url(self):
        url = 'https://github.com/uyuni-project/terracumber2.git'
        self.repo = self.git_with_repository(url)
        self.assertEqual(self.repo.create_remote_from_url(), 'https---github-com-uyuni-project-terracumber2-git')
        self.repo.repo.remotes.create.assert_called_once_with('https---github-com-uyuni-project-terracumber2-git', url)

    @patch('terracumber.git.os.path.isdir', return_value=True)
    @patch('terracumber.git.pygit2.Repository')
    @patch('terracumber.git.Git.refresh_local_repo', return_value=('https---github-com-uyuni-project-terracumber-git',
                                                                   'https://github.com/uyuni-project/terracumber.git'))
    def test_refresh_local_repo(self, mock_refres_local_repo, mock_repository, mock_is_dir):
        mock_repository.return_value.listall_references.return_value = ['ref/heads/master', 'refs/tags/mytag']
        # Simulate invalid references
        mock_repository.return_value.lookup_reference.side_effect = KeyError()
        # Tag exists locally but not on the remote
        mock_repository.return_value.lookup_reference.side_effect = KeyError()
        with self.assertRaises(Exception) as e:
            self.repo = git.Git('https://github.com/uyuni-project/terracumber.git', 'mytag', self.folder,
                                {'user': self.username, 'password': self.password}, self.auto)
        self.assertEqual(str(e.exception),
                         "Could not find reference refs/tags/mytag (remote URL https://github.com/uyuni-project/terracumber.git)")
        # Branch exists locally but not on the remote
        with self.assertRaises(Exception) as e:
            self.repo = git.Git('https://github.com/uyuni-project/terracumber.git', 'master', self.folder,
                                {'user': self.username, 'password': self.password}, self.auto)
        self.assertEqual(str(e.exception),
                         "Could not find reference refs/remotes/https---github-com-uyuni-project-terracumber-git/master (remote URL https://github.com/uyuni-project/terracumber.git)")
        # Simulate valid references
        mock_repository.return_value.lookup_reference.side_effect = None
        # Tag exists locally and on the remote
        self.repo = git.Git('https://github.com/uyuni-project/terracumber.git', 'mytag', self.folder,
                            {'user': self.username, 'password': self.password}, self.auto)
        self.assertFalse(self.repo.reset_hard)
        # Branch exists locally and on the remote
        self.repo = git.Git('https://github.com/uyuni-project/terracumber.git', 'mybranch', self.folder,
                            {'user': self.username, 'password': self.password}, self.auto)
        self.assertTrue(self.repo.reset_hard)

    @patch('terracumber.git.os.path.isdir', return_value=True)
    @patch('terracumber.git.pygit2.Repository')
    @patch('terracumber.git.Git.refresh_local_repo', return_value=('origin', 'https://github.com/uyuni-project/terracumber.git'))
    def test_reference_not_found_has_its_own_exception(self, mock_refresh_local_repo, mock_repository, mock_isdir):
        mock_repository.return_value.lookup_reference.side_effect = KeyError()
        with self.assertRaises(git.ReferenceNotFoundError) as e:
            git.Git(self.repo_url, 'master', self.folder, {'user': self.username, 'password': self.password}, True)
        self.assertIsInstance(e.exception, Exception)
        self.assertIn('Could not find reference refs/remotes/origin/master', str(e.exception))


if __name__ == '__main__':
    unittest.main()
