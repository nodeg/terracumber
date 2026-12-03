from terracumber import cucumber
import paramiko
import stat
import unittest
from unittest.mock import MagicMock, patch


class TestCucumber(unittest.TestCase):
    def setUp(self):
        self.conn_data = {'hostname': None, 'username': 'root', 'port': 22, 'password': 'linux'}

    @patch('terracumber.cucumber.paramiko.SSHClient')
    def test_connection(self, mock_sshclient):
        client = mock_sshclient.return_value
        # By default, unknown hosts are added and the system host keys are loaded
        cucumber.Cucumber(self.conn_data)
        self.assertIsInstance(client.set_missing_host_key_policy.call_args[0][0], paramiko.AutoAddPolicy)
        client.load_system_host_keys.assert_called_once()
        client.connect.assert_called_once_with(**self.conn_data)
        # Unknown hosts can be refused, and the system host keys left alone
        client.reset_mock()
        cucumber.Cucumber(self.conn_data, load_system_host_keys=False, MissingHostKeyPolicy="RejectPolicy")
        self.assertIsInstance(client.set_missing_host_key_policy.call_args[0][0], paramiko.RejectPolicy)
        client.load_system_host_keys.assert_not_called()
        client.connect.assert_called_once_with(**self.conn_data)

    @patch('terracumber.cucumber.paramiko.SSHClient')
    @patch('builtins.open')
    def test_run_command(self, mock_open, mock_sshclient):
        self.cucumber = cucumber.Cucumber(self.conn_data)
        mock_sshclient.return_value.get_transport.return_value.open_session.return_value.recv_exit_status.return_value = 0
        self.assertEqual(self.cucumber.run_command('true'), 0)
        mock_sshclient.return_value.get_transport.return_value.open_session.return_value.recv_exit_status.return_value = 1
        self.assertEqual(self.cucumber.run_command('false'), 1)
        mock_sshclient.return_value.get_transport.return_value.open_session.return_value.makefile.return_value = [
            'VAR=555']
        self.cucumber.run_command('echo VAR=$VAR', {'VAR': '555'}, '/tmp/data.json')
        mock_open.assert_called_with('/tmp/data.json', 'a')
        mock_open.return_value.write.assert_called_with('VAR=555')
        mock_open.return_value.close.assert_called()

    @patch('terracumber.cucumber.paramiko.SSHClient')
    @patch('terracumber.cucumber.paramiko.sftp_attr')
    @patch('terracumber.cucumber.os.utime')
    def test_copy_atime_mtime(self, mock_utime, mock_sftp_attr, mock_sshclient):
        mock_sftp_attr.st_atime = 1
        mock_sftp_attr.st_mtime = 2
        mock_sshclient.return_value.open_sftp.return_value.stat.return_value = mock_sftp_attr
        self.cucumber = cucumber.Cucumber(self.conn_data)
        self.cucumber.copy_atime_mtime('/remote_path/file', '/local_path/file')
        mock_utime.assert_called_with('/local_path/file', (1, 2))
        # The session it opened is closed, and the remote file is read once
        sftp = mock_sshclient.return_value.open_sftp.return_value
        sftp.close.assert_called_once()
        sftp.stat.assert_called_once_with('/remote_path/file')
        # A session that is given is reused and left open for its owner
        sftp.reset_mock()
        mock_sshclient.return_value.open_sftp.reset_mock()
        self.cucumber.copy_atime_mtime('/remote_path/file', '/local_path/file', sftp)
        mock_sshclient.return_value.open_sftp.assert_not_called()
        sftp.close.assert_not_called()
        # The session is closed when the remote file cannot be read
        sftp.stat.side_effect = IOError
        with self.assertRaises(IOError):
            self.cucumber.copy_atime_mtime('/remote_path/file', '/local_path/file')
        sftp.close.assert_called_once()

    @patch('terracumber.cucumber.paramiko.SSHClient')
    @patch('terracumber.cucumber.Cucumber.copy_atime_mtime')
    def test_get(self, mock_copy_atime_mtime, mock_sshclient):
        # No matches
        mock_sshclient.return_value.open_sftp.return_value.listdir.return_value = ['file']
        self.cucumber = cucumber.Cucumber(self.conn_data)
        with self.assertRaises(FileNotFoundError):
            self.cucumber.get('/remote_path/invalid', '/local_path/')
        # Get one file
        mock_sshclient.return_value.open_sftp.return_value.listdir.return_value = ['file']
        self.cucumber.get('/remote_path/file', '/local_path/')
        sftp = mock_sshclient.return_value.open_sftp.return_value
        sftp.get.assert_called_once_with('/remote_path/file', '/local_path/file')
        self.assertEqual(sftp.close.call_count, 2)  # one session per call, also when nothing matched
        mock_copy_atime_mtime.assert_called_once_with('/remote_path/file', '/local_path/file', sftp)
        # The folder can be given without the slash at the end
        sftp.get.reset_mock()
        self.cucumber.get('/remote_path/file', '/local_path')
        sftp.get.assert_called_once_with('/remote_path/file', '/local_path/file')
        # Get several files using a regex
        sftp.get.reset_mock()
        mock_sshclient.return_value.open_sftp.return_value.listdir.return_value = ['file', 'afile', 'aafile', 'file2']
        self.assertEqual(self.cucumber.get('/remote_path/.?file.*', '/local_path/'),
                         ['/remote_path/file', '/remote_path/afile', '/remote_path/file2'])
        self.assertEqual([call[0] for call in sftp.get.call_args_list],
                         [('/remote_path/file', '/local_path/file'), ('/remote_path/afile', '/local_path/afile'),
                          ('/remote_path/file2', '/local_path/file2')])
        # Get a whole directory
        self.assertEqual(self.cucumber.get('/remote_path/.*', '/local_path/'),
                         ['/remote_path/file', '/remote_path/afile', '/remote_path/aafile', '/remote_path/file2'])

    @patch('terracumber.cucumber.paramiko.SSHClient')
    @patch('terracumber.cucumber.Cucumber.copy_atime_mtime')
    @patch('terracumber.cucumber.os.path.isdir')
    @patch('terracumber.cucumber.os.mkdir')
    def test_get_recursive(self, mock_mkdir, mock_isdir, mock_copy_atime_mtime, mock_sshclient):
        # A folder exists once it is created, as on a disk
        existing = set()
        mock_mkdir.side_effect = existing.add
        mock_isdir.side_effect = existing.__contains__

        def entry(name, is_dir=False):
            e = MagicMock()
            e.filename = name
            e.st_mode = stat.S_IFDIR if is_dir else stat.S_IFREG
            return e

        remote_tree = {'/remote_path': [entry('file'), entry('file2'), entry('folder', True)],
                       '/remote_path/folder': [entry('file3'), entry('subfolder', True)],
                       '/remote_path/folder/subfolder': [entry('file4')]}
        sftp = mock_sshclient.return_value.open_sftp.return_value
        sftp.listdir_attr.side_effect = lambda remotedir: remote_tree[remotedir]
        self.cucumber = cucumber.Cucumber(self.conn_data)
        self.cucumber.get_recursive('/remote_path', '/local_path')
        self.assertEqual(sorted(call[0] for call in sftp.get.call_args_list),
                         [('/remote_path/file', '/local_path/file'),
                          ('/remote_path/file2', '/local_path/file2'),
                          ('/remote_path/folder/file3', '/local_path/folder/file3'),
                          ('/remote_path/folder/subfolder/file4', '/local_path/folder/subfolder/file4')])
        # Every folder is created once
        self.assertEqual(sorted(call[0][0] for call in mock_mkdir.call_args_list),
                         ['/local_path', '/local_path/folder', '/local_path/folder/subfolder'])
        # One session for the whole tree, closed at the end
        mock_sshclient.return_value.open_sftp.assert_called_once()
        sftp.close.assert_called_once()
        # The times of the 4 files and of the 2 sub folders are copied with that session
        self.assertEqual(sorted(call[0][:2] for call in mock_copy_atime_mtime.call_args_list),
                         [('/remote_path/file', '/local_path/file'), ('/remote_path/file2', '/local_path/file2'),
                          ('/remote_path/folder', '/local_path/folder'),
                          ('/remote_path/folder/file3', '/local_path/folder/file3'),
                          ('/remote_path/folder/subfolder', '/local_path/folder/subfolder'),
                          ('/remote_path/folder/subfolder/file4', '/local_path/folder/subfolder/file4')])
        self.assertTrue(all(call[0][2] is sftp for call in mock_copy_atime_mtime.call_args_list))

    @patch('terracumber.cucumber.paramiko.SSHClient')
    @patch('terracumber.cucumber.Cucumber.copy_atime_mtime')
    @patch('terracumber.cucumber.os.path.isdir', return_value=True)
    @patch('terracumber.cucumber.os.mkdir', side_effect=OSError)
    def test_get_recursive_goes_on_when_a_folder_cannot_be_created(self, mock_mkdir, mock_isdir,
                                                                   mock_copy_atime_mtime, mock_sshclient):
        def entry(name, is_dir=False):
            e = MagicMock()
            e.filename = name
            e.st_mode = stat.S_IFDIR if is_dir else stat.S_IFREG
            return e

        tree = {'/remote': [entry('folder', True), entry('file')], '/remote/folder': [entry('inside')]}
        sftp = mock_sshclient.return_value.open_sftp.return_value
        sftp.listdir_attr.side_effect = lambda remotedir: tree[remotedir]
        cucumber.Cucumber(self.conn_data).get_recursive('/remote', '/local')
        # The folder that exists already is not a reason to stop: what is in it, and the rest, is downloaded
        self.assertEqual(sorted(call[0] for call in sftp.get.call_args_list),
                         [('/remote/file', '/local/file'), ('/remote/folder/inside', '/local/folder/inside')])
        # The times of that folder were not copied, as the creation failed
        self.assertNotIn('/remote/folder', [call[0][0] for call in mock_copy_atime_mtime.call_args_list])

    @patch('terracumber.cucumber.paramiko.SSHClient')
    @patch('terracumber.cucumber.Cucumber.copy_atime_mtime')
    @patch('terracumber.cucumber.os.mkdir')
    def test_get_recursive_closes_its_session_on_failure(self, mock_mkdir, mock_copy_atime_mtime, mock_sshclient):
        sftp = mock_sshclient.return_value.open_sftp.return_value
        sftp.listdir_attr.side_effect = IOError
        self.cucumber = cucumber.Cucumber(self.conn_data)
        with self.assertRaises(IOError):
            self.cucumber.get_recursive('/remote_path', '/local_path')
        sftp.close.assert_called_once()
        # A session that is given stays open: it belongs to the caller
        sftp.close.reset_mock()
        with self.assertRaises(IOError):
            self.cucumber.get_recursive('/remote_path', '/local_path', sftp)
        sftp.close.assert_not_called()

    @patch('terracumber.cucumber.paramiko.SSHClient')
    def test_put_file(self, mock_sshclient):
        # Put one file
        mock_sshclient.return_value.open_sftp.return_value.listdir.return_value = ['file']
        self.cucumber = cucumber.Cucumber(self.conn_data)
        self.cucumber.put_file('/local_path/file', '/remote_path/')
        mock_sshclient.return_value.open_sftp.return_value.put.assert_called_once_with('/local_path/file', '/remote_path/')
        mock_sshclient.return_value.open_sftp.return_value.close.assert_called_once()

    @patch('terracumber.cucumber.paramiko.SSHClient')
    def test_close(self, mock_sshclient):
        self.cucumber = cucumber.Cucumber(self.conn_data)
        self.cucumber.close()
        mock_sshclient.return_value.close.assert_called_once()

    @patch('terracumber.cucumber.paramiko.SSHClient')
    @patch('terracumber.cucumber.Cucumber.copy_atime_mtime')
    def test_get_by_extensions(self, mock_copy_atime_mtime, mock_sshclient):
        def make_entry(name, is_dir=False):
            e = MagicMock()
            e.filename = name
            e.st_mode = stat.S_IFDIR if is_dir else stat.S_IFREG
            return e

        self.cucumber = cucumber.Cucumber(self.conn_data)
        mock_sftp = mock_sshclient.return_value.open_sftp.return_value

        # Downloads .html and .json, skips .txt and subdirectories
        mock_sftp.listdir_attr.return_value = [
            make_entry('output_core.html'),
            make_entry('output_core.json'),
            make_entry('notes.txt'),
            make_entry('subdir', is_dir=True),
        ]
        result = self.cucumber.get_by_extensions('/remote/results', '/local/out', ['.html', '.json'])
        self.assertEqual(sorted(result), sorted([
            '/remote/results/output_core.html',
            '/remote/results/output_core.json',
        ]))
        self.assertEqual(mock_sftp.get.call_count, 2)
        mock_sftp.close.assert_called_once()

        # Empty directory returns empty list
        mock_sftp.reset_mock()
        mock_sftp.listdir_attr.return_value = []
        result = self.cucumber.get_by_extensions('/remote/results', '/local/out', ['.html', '.json'])
        self.assertEqual(result, [])
        mock_sftp.get.assert_not_called()


if __name__ == '__main__':
    unittest.main()
