from terracumber import terraformer
import unittest
from unittest.mock import patch


@patch('terracumber.terraformer.copy')
@patch('terracumber.terraformer.path')
@patch('terracumber.terraformer.symlink')
@patch('terracumber.terraformer.unlink')
class TestTerraformer(unittest.TestCase):
    def setUp(self):
        self.terraform_path = 'test/resources'
        self.maintf = 'test/resources/test.tf'
        self.backend = 'libvirt'
        self.variables = {'CUCUMBER_BRANCH': 'test'}
        self.output_file = 'test/resources/output.log'

    def test_manage_backend_symlink(self, mock_unlink, mock_symlink, mock_path, mock_copy):
        mock_path.exists.return_value = True
        mock_path.abspath.return_value = '/tmp'
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend)
        self.terraformer.prepare_environment()
        mock_unlink.assert_called_once_with('test/resources/modules/backend')
        mock_symlink.assert_called_once_with('/tmp/backend_modules/libvirt', 'test/resources/modules/backend')

    def test_get_hostname(self, mock_unlink, mock_symlink, mock_path, mock_copy):
        # Test an invalid machine
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend)
        self.assertEqual(self.terraformer.get_hostname('controller'), 'uyuni-master-ctl.mgr.suse.de')
        self.assertIsNone(self.terraformer.get_hostname('invalid'))
        # Test a valid machine
        self.terraformer = terraformer.Terraformer('/tmp', self.maintf, self.backend)
        with self.assertRaises(FileNotFoundError):
            self.assertIsNone(self.terraformer.get_hostname('controller'))

    def test_get_resources(self, mock_unlink, mock_symlink, mock_path, mock_copy):
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend)
        with patch.object(self.terraformer, '_Terraformer__run_command') as mock_run_command:
            mock_run_command.return_value = ['module.base.module.base_backend.libvirt_network.additional_network[0]',
                                             'module.base.module.base_backend.libvirt_volume.volumes["opensuse152o"]',
                                             'module.proxy.module.proxy.module.host.data.template_file.network_config',
                                             'module.proxy.module.proxy.module.host.data.template_file.user_data',
                                             'module.proxy.module.proxy.module.host.libvirt_cloudinit_disk.cloudinit_disk[0]',
                                             'module.proxy.module.proxy.module.host.libvirt_domain.domain[0]',
                                             'module.proxy.module.proxy.module.host.libvirt_volume.main_disk[0]',
                                             'module.proxy.module.proxy.module.host.null_resource.provisioning[0]',
                                             'module.server.module.server.module.host.data.template_file.network_config',
                                             'module.server.module.server.module.host.data.template_file.user_data',
                                             'module.server.module.server.module.host.libvirt_cloudinit_disk.cloudinit_disk[0]',
                                             'module.server.module.server.module.host.libvirt_domain.domain[0]',
                                             'module.server.module.server.module.host.libvirt_volume.main_disk[0]',
                                             'module.server.module.server.module.host.null_resource.provisioning[0]']
            expected_result = ['module.proxy.module.proxy.module.host.libvirt_domain.domain[0]',
                               'module.proxy.module.proxy.module.host.libvirt_volume.main_disk[0]',
                               'module.server.module.server.module.host.libvirt_domain.domain[0]',
                               'module.server.module.server.module.host.libvirt_volume.main_disk[0]']
            self.assertEqual(self.terraformer._Terraformer__get_resources('.*(domain|main_disk).*'), expected_result)
            self.assertFalse(self.terraformer._Terraformer__get_resources('.*invalid.*'))

    @patch('builtins.open')
    @patch('terracumber.terraformer.Popen')
    def test_run_command(self, mock_popen, mock_open, mock_unlink, mock_symlink, mock_path, mock_copy):
        mock_popen.return_value.wait.return_value = 0
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend, None,
                                                   self.output_file)
        with patch.object(self.terraformer, '_Terraformer__run_command_iterator') as mock_cmd_iterator:
            # Test log output
            mock_cmd_iterator.return_value = iter(["TEST"])
            self.assertEqual(self.terraformer._Terraformer__run_command('echo TEST', False), 0)
            mock_open.assert_called_once_with('test/resources/output.log', 'a')
            mock_open.return_value.write.assert_called_once_with('TEST')
            mock_open.return_value.close.assert_called_once()
            # Test return values
            mock_cmd_iterator.return_value = iter(["TEST"])
            mock_open.reset_mock()
            self.assertEqual(self.terraformer._Terraformer__run_command('echo TEST', get_output=True), ['TEST'])
            mock_open.assert_not_called()
            mock_open.return_value.write.assert_not_called()
            mock_open.return_value.close.assert_not_called()
            # Test a command failure
            mock_cmd_iterator.return_value = iter([])
            mock_open.reset_mock()
            mock_popen.return_value.wait.return_value = 1
            self.assertEqual(self.terraformer._Terraformer__run_command('false', get_output=True), 1)
            mock_open.assert_not_called()
            mock_open.return_value.write.assert_not_called()
            mock_open.return_value.close.assert_not_called()

    @patch('terracumber.terraformer.Popen')
    def test_run_command_iterator(self, mock_popen, mock_unlink, mock_symlink, mock_path, mock_copy):
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend, {}, self.output_file)
        iterator = self.terraformer._Terraformer__run_command_iterator(mock_popen)
        with self.assertRaises(StopIteration):
            mock_popen.stdout.readline.return_value = "TEST"
            self.assertEqual(next(iterator), "TEST")
            mock_popen.stdout.readline.return_value = ""
            next(iterator)

    def apply_with_cleaner(self, mock_path, **kwargs):
        mock_path.isfile.return_value = True
        mock_path.basename.side_effect = lambda f: f
        mock_path.join.side_effect = lambda *parts: '/'.join(parts)
        with patch.object(self.terraformer, '_Terraformer__run_command'):
            self.terraformer.apply(use_tf_resource_cleaner=True, **kwargs)

    @patch('terracumber.terraformer.remove_unselected_tfvars_resources')
    def test_apply_without_resources_to_keep(self, mock_remove, mock_unlink, mock_symlink, mock_path, mock_copy):
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend, None,
                                                   self.output_file, tfvars_files=['test.tfvars'])
        self.apply_with_cleaner(mock_path)
        mock_remove.assert_called_once_with('test/resources/test.tfvars', [], False)
        # What a call does with the list it gets does not reach the next call: with a default of [] in the
        # signature, the second call would start with the 'leaked' of the first
        mock_remove.call_args[0][1].append('leaked')
        self.apply_with_cleaner(mock_path)
        first, second = [call[0][1] for call in mock_remove.call_args_list]
        self.assertEqual(second, [])
        self.assertIsNot(first, second)

    @patch('terracumber.terraformer.remove_unselected_tfvars_resources')
    def test_apply_forwards_the_resources_to_keep(self, mock_remove, mock_unlink, mock_symlink, mock_path, mock_copy):
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend, None,
                                                   self.output_file, tfvars_files=['test.tfvars'])
        self.apply_with_cleaner(mock_path, tf_resources_to_keep=['sles15_minion', 'rocky_minion'], delete_all=True)
        mock_remove.assert_called_once_with('test/resources/test.tfvars', ['sles15_minion', 'rocky_minion'], True)

    def test_apply(self, mock_unlink, mock_symlink, mock_path, mock_copy):
        # Arrange
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend, None,
                                                   self.output_file)
        with patch.object(self.terraformer, '_Terraformer__run_command') as mock_run_command:

            # Act
            self.terraformer.apply(20)

            # Assert
            mock_run_command.assert_called_with(["/usr/bin/terraform", "apply", "-auto-approve", "-parallelism=20"])

    def test_tfvars_are_copied_unless_they_are_already_in_the_folder(self, mock_unlink, mock_symlink,
                                                                     mock_path, mock_copy):
        mock_path.abspath.side_effect = lambda p: p
        mock_path.basename.side_effect = lambda p: p.rsplit('/', 1)[-1]
        mock_path.join.side_effect = lambda *parts: '/'.join(parts)
        mock_path.isfile.return_value = False
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend, None,
                                                   self.output_file,
                                                   tfvars_files=['/elsewhere/a.tfvars', 'test/resources/b.tfvars'])
        self.terraformer.prepare_environment()
        mock_copy.assert_any_call(self.maintf, 'test/resources/main.tf')
        mock_copy.assert_any_call('/elsewhere/a.tfvars', 'test/resources')
        self.assertEqual(mock_copy.call_count, 2)  # b.tfvars is in the folder already
        # What terraform is given are the names in the folder, and a second call does not copy again
        self.assertEqual(self.terraformer.tfvars_files, ['a.tfvars', 'b.tfvars'])
        self.terraformer.prepare_environment()
        self.assertEqual(mock_copy.call_count, 2)

    def test_init(self, mock_unlink, mock_symlink, mock_path, mock_copy):
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend)
        with patch.object(self.terraformer, '_Terraformer__run_command') as mock_run_command:
            mock_run_command.return_value = 0
            self.assertEqual(self.terraformer.init(), 0)
            mock_run_command.assert_called_once_with(['/usr/bin/terraform', 'init'])

    def test_taint_taints_each_resource_that_matches(self, mock_unlink, mock_symlink, mock_path, mock_copy):
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend)
        with patch.object(self.terraformer, '_Terraformer__get_resources') as mock_resources, \
                patch.object(self.terraformer, '_Terraformer__run_command') as mock_run_command:
            mock_resources.return_value = ['module.a.libvirt_domain.domain[0]', 'module.b.libvirt_domain.domain[0]']
            self.terraformer.taint('.*domain.*')
            mock_resources.assert_called_once_with('.*domain.*')
            self.assertEqual([call[0][0] for call in mock_run_command.call_args_list],
                             [['/usr/bin/terraform', 'taint', 'module.a.libvirt_domain.domain[0]'],
                              ['/usr/bin/terraform', 'taint', 'module.b.libvirt_domain.domain[0]']])
            # Nothing that matches: nothing is tainted
            mock_run_command.reset_mock()
            mock_resources.return_value = []
            self.terraformer.taint('.*nothing.*')
            mock_run_command.assert_not_called()

    def test_destroy(self, mock_unlink, mock_symlink, mock_path, mock_copy):
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend,
                                                   tfvars_files=['a.tfvars', 'b.tfvars'])
        with patch.object(self.terraformer, '_Terraformer__run_command') as mock_run_command:
            self.terraformer.destroy()
            mock_run_command.assert_called_once_with(['/usr/bin/terraform', 'destroy', '-auto-approve',
                                                      '-var-file=a.tfvars', '-var-file=b.tfvars'])

    def test_get_hostname_of_a_resource_with_several_hosts_is_the_first(self, mock_unlink, mock_symlink,
                                                                        mock_path, mock_copy):
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend)
        self.assertEqual(self.terraformer.get_hostname('suse-minion'), 'uyuni-master-min-sles15.mgr.suse.de')
        # A resource of the state that has neither hostname nor hostnames
        self.assertIsNone(self.terraformer.get_hostname('base'))

    def test_a_single_node_ipaddr_is_none_when_the_state_has_none(self, mock_unlink, mock_symlink,
                                                                  mock_path, mock_copy):
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend)
        self.assertIsNone(self.terraformer.get_single_node_ipaddr())

    def test_get_resources_without_state_or_filter(self, mock_unlink, mock_symlink, mock_path, mock_copy):
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend)
        with patch.object(self.terraformer, '_Terraformer__run_command') as mock_run_command:
            # No terraform.tfstate: terraform is not even asked
            mock_path.isfile.return_value = False
            self.assertEqual(self.terraformer._Terraformer__get_resources('.*'), [])
            mock_run_command.assert_not_called()
            mock_path.isfile.return_value = True
            # Everything, when there is no filter
            mock_run_command.return_value = ['a.b', 'c.d']
            self.assertEqual(self.terraformer._Terraformer__get_resources(), ['a.b', 'c.d'])
            mock_run_command.assert_called_once_with(['/usr/bin/terraform', 'state', 'list'], True)
            # Nothing, when terraform did not give a list
            mock_run_command.return_value = 1
            self.assertEqual(self.terraformer._Terraformer__get_resources('.*'), [])


@patch('terracumber.terraformer.copy')
@patch('terracumber.terraformer.path')
@patch('terracumber.terraformer.symlink')
@patch('terracumber.terraformer.unlink')
class TestTerraformerSaltShaker(unittest.TestCase):
    def setUp(self):
        self.terraform_path = 'test/resources/salt-shaker'
        self.maintf = 'test/resources/salt-shaker/test-salt-shaker.tf'
        self.backend = 'libvirt'

    def test_get_single_node_ipaddr(self, mock_unlink, mock_symlink, mock_path, mock_copy):
        # Test an invalid machine
        self.terraformer = terraformer.Terraformer(self.terraform_path, self.maintf, self.backend)
        self.assertEqual(self.terraformer.get_single_node_ipaddr(), '192.168.122.100')
        # Test a valid machine
        self.terraformer = terraformer.Terraformer('/tmp', self.maintf, self.backend)
        with self.assertRaises(FileNotFoundError):
            self.assertIsNone(self.terraformer.get_single_node_ipaddr())


if __name__ == '__main__':
    unittest.main()
