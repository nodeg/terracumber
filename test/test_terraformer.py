from terracumber import terraformer
from terracumber import terraformer as terraformer_module
import gzip
import json
import os
import shutil
import subprocess
from subprocess import PIPE
import tempfile
import unittest
from unittest.mock import ANY, MagicMock, patch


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
            mock_run_command.assert_called_with(["/usr/bin/terraform", "apply", "-auto-approve", "-parallelism=20"],
                                                timeline=ANY)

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


class FakeProcess:
    """A process whose output is produced line by line, calling a function after each one is read"""
    def __init__(self, lines, after_each_line=None):
        self.lines = lines
        self.after_each_line = after_each_line
        self.stdout = self

    def readline(self):
        if self.after_each_line and self.read:
            self.after_each_line(self.read)
        if self.read == len(self.lines):
            return ""
        self.read += 1
        return self.lines[self.read - 1]

    read = 0

    def close(self):
        pass

    def wait(self):
        return 0


R1 = 'module.a.libvirt_domain.domain[0]'
R2 = 'module.b.terraform_data.provisioning[0]'
APPLY_OUTPUT = [R1 + ': Creating...\n',
                R2 + ': Creating...\n',
                R1 + ': Creation complete after 44s [id=1]\n',
                R2 + ': Creation complete after 5m37s [id=2]\n',
                'Apply complete! Resources: 2 added, 0 changed, 0 destroyed.\n']


@patch('terracumber.terraformer.copy')
@patch('terracumber.terraformer.symlink')
@patch('terracumber.terraformer.unlink')
class TestTerraformerOutput(unittest.TestCase):
    """The output of terraform is passed on line by line, not in blocks, and its timings are recorded"""
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.output_file = os.path.join(self.folder, 'sumaform.log')
        self.timings_file = os.path.join(self.folder, 'timings.jsonl')

    def tearDown(self):
        shutil.rmtree(self.folder)

    def terraformer(self, **kwargs):
        terraformer = terraformer_module.Terraformer(self.folder, 'main.tf', 'libvirt', output_file=self.output_file,
                                                     terraform_bin='tofu', **kwargs)
        terraformer.clock = iter(range(0, 1000, 10)).__next__  # A line is received every 10 seconds
        return terraformer

    def test_each_line_is_flushed_to_the_console_and_to_the_file(self, mock_unlink, mock_symlink, mock_copy):
        in_file_after_each_line = []

        def check_file(read):
            with open(self.output_file) as f:
                in_file_after_each_line.append(f.read())

        with patch('terracumber.terraformer.Popen', return_value=FakeProcess(APPLY_OUTPUT, check_file)):
            with patch('builtins.print') as mock_print:
                self.assertEqual(self.terraformer().apply(parallelism=2), 0)
        # When the next line is asked for, all the previous ones are already in the file, without closing it
        for read, content in enumerate(in_file_after_each_line, start=1):
            self.assertEqual(content, ''.join(APPLY_OUTPUT[:read]))
        printed = [call for call in mock_print.call_args_list if call[0] and call[0][0] in APPLY_OUTPUT]
        self.assertEqual([call[0][0] for call in printed], APPLY_OUTPUT)
        self.assertTrue(all(call[1].get('flush') for call in mock_print.call_args_list))

    def test_a_line_is_timed_when_it_is_received_not_when_it_was_forwarded(self, mock_unlink, mock_symlink,
                                                                           mock_copy):
        now = [0.0]

        def blocked_console(*args, **kwargs):
            now[0] += 100  # the console takes 100 s to accept each line

        terraformer = self.terraformer(timings_file=self.timings_file)
        terraformer.clock = lambda: now[0]
        with patch('terracumber.terraformer.Popen', return_value=FakeProcess(APPLY_OUTPUT)):
            with patch('builtins.print', side_effect=blocked_console):
                terraformer.apply()
        with open(self.timings_file) as f:
            events = [json.loads(line) for line in f]
        # The lines are received at the same time as they are written: 0, 100, 200 and 300 s, not one write later
        self.assertEqual([e['ts'][:19] for e in events],
                         ['1970-01-01T00:00:00', '1970-01-01T00:01:40', '1970-01-01T00:03:20', '1970-01-01T00:05:00'])

    def test_summary_is_printed_and_added_to_the_file(self, mock_unlink, mock_symlink, mock_copy):
        with patch('terracumber.terraformer.Popen', return_value=FakeProcess(APPLY_OUTPUT)):
            with patch('builtins.print') as mock_print:
                self.terraformer().apply(parallelism=2)
        printed = ''.join(call[0][0] for call in mock_print.call_args_list)
        with open(self.output_file) as f:
            content = f.read()
        for text in (printed, content):
            self.assertIn('Apply summary (terracumber):', text)
            self.assertIn('Resources: 2 created', text)
            self.assertIn('5m37s  created   ' + R2, text)
        self.assertTrue(content.startswith(''.join(APPLY_OUTPUT)))

    def test_summary_can_be_disabled(self, mock_unlink, mock_symlink, mock_copy):
        with patch('terracumber.terraformer.Popen', return_value=FakeProcess(APPLY_OUTPUT)):
            with patch('builtins.print'):
                self.terraformer(apply_summary=False).apply()
        with open(self.output_file) as f:
            self.assertEqual(f.read(), ''.join(APPLY_OUTPUT))

    def test_timings_file(self, mock_unlink, mock_symlink, mock_copy):
        with patch('terracumber.terraformer.Popen', return_value=FakeProcess(APPLY_OUTPUT)):
            with patch('builtins.print'):
                self.terraformer(timings_file=self.timings_file).apply()
        with open(self.timings_file) as f:
            events = [json.loads(line) for line in f]
        self.assertEqual([(e['event'], e['resource']) for e in events],
                         [('start', R1), ('start', R2), ('complete', R1), ('complete', R2)])
        self.assertEqual(events[3]['seconds'], 337)

    def graph_result(self, text='digraph {\n  "a" -> "b"\n}\n', returncode=0, stderr=''):
        return MagicMock(returncode=returncode, stdout=text, stderr=stderr)

    def apply_with_graph(self, graph_file, result, tfvars_files=('a.tfvars', 'b.tfvars'), **kwargs):
        """Apply with a fake terraform graph, and return the output of the apply with what the graph was asked"""
        terraformer = self.terraformer(graph_file=graph_file, tfvars_files=list(tfvars_files),
                                       variables={'TF_VAR_X': 'y'}, **kwargs)
        with patch('terracumber.terraformer.Popen', return_value=FakeProcess(APPLY_OUTPUT)) as popen, \
                patch('terracumber.terraformer.run', return_value=result) as mock_run, patch('builtins.print') as p:
            status = terraformer.apply()
        printed = ''.join(call[0][0] for call in p.call_args_list if call[0])
        return status, mock_run, popen, printed

    def test_graph_file_is_written_with_the_environment_of_the_apply(self, mock_unlink, mock_symlink, mock_copy):
        graph_file = os.path.join(self.folder, 'results', 'sumaform-graph.dot')  # the folder does not exist yet
        status, mock_run, popen, printed = self.apply_with_graph(graph_file, self.graph_result())
        self.assertEqual(status, 0)
        with open(graph_file, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'digraph {\n  "a" -> "b"\n}\n')
        command, kwargs = mock_run.call_args[0][0], mock_run.call_args[1]
        # No -var-file: the graph needs no variable, and terraform does not accept it for this command
        # -type=plan: what Terraform prints by default is a simplified graph, not the one of OpenTofu
        self.assertEqual(command, ['tofu', 'graph', '-type=plan', '-no-color'])
        self.assertEqual(kwargs['cwd'], self.folder)
        self.assertEqual(kwargs['env']['TF_VAR_X'], 'y')  # the environment of the apply
        # Only the standard output is the graph, and a graph that hangs does not hold the deployment forever
        self.assertIs(kwargs['stderr'], PIPE)
        self.assertIsNotNone(kwargs['timeout'])
        self.assertIn('Graph of the configuration written to ' + graph_file, printed)
        with open(self.output_file) as f:
            self.assertIn('Graph of the configuration written', f.read())

    def test_graph_file_is_gzipped_when_its_name_ends_in_gz(self, mock_unlink, mock_symlink, mock_copy):
        graph_file = os.path.join(self.folder, 'sumaform-graph.dot.gz')
        text = 'digraph {\n' + '  "module.a" -> "module.b"\n' * 1000 + '}\n'
        self.apply_with_graph(graph_file, self.graph_result(text))
        with gzip.open(graph_file, 'rt', encoding='utf-8') as f:
            self.assertEqual(f.read(), text)
        self.assertLess(os.path.getsize(graph_file), len(text) // 10)

    def test_the_graph_is_made_before_the_apply(self, mock_unlink, mock_symlink, mock_copy):
        order = []
        terraformer = self.terraformer(graph_file=os.path.join(self.folder, 'g.dot'))
        with patch('terracumber.terraformer.Popen', side_effect=lambda *a, **k: order.append('apply') or
                   FakeProcess(APPLY_OUTPUT)), \
                patch('terracumber.terraformer.run', side_effect=lambda *a, **k: order.append('graph') or
                      self.graph_result()), patch('builtins.print'):
            terraformer.apply()
        self.assertEqual(order, ['graph', 'apply'])

    def test_the_summary_is_printed_when_the_apply_is_interrupted(self, mock_unlink, mock_symlink, mock_copy):
        class Interrupted(FakeProcess):
            def readline(self):
                if self.read == 3:  # R1 started, R2 started, R1 finished: and Ctrl-C comes
                    raise KeyboardInterrupt
                return FakeProcess.readline(self)

        terraformer = self.terraformer(timings_file=self.timings_file)
        with patch('terracumber.terraformer.Popen', return_value=Interrupted(APPLY_OUTPUT)), \
                patch('builtins.print') as mock_print:
            with self.assertRaises(KeyboardInterrupt):
                terraformer.apply(parallelism=2)
        printed = ''.join(call[0][0] for call in mock_print.call_args_list if call[0])
        # R1 started and finished, R2 started and did not: the summary says so, and the file has what was received
        self.assertIn('Apply summary (terracumber):', printed)
        self.assertIn('Started and never finished', printed)
        self.assertIn(R2, printed.split('Started and never finished')[1])
        with open(self.timings_file) as f:
            self.assertEqual(len(f.readlines()), 3)
        with open(self.output_file) as f:
            self.assertIn('Apply summary (terracumber):', f.read())
        # Without a summary asked, an interruption prints none
        terraformer = self.terraformer(apply_summary=False)
        with patch('terracumber.terraformer.Popen', return_value=Interrupted(APPLY_OUTPUT)), \
                patch('builtins.print') as mock_print:
            with self.assertRaises(KeyboardInterrupt):
                terraformer.apply()
        self.assertNotIn('Apply summary', ''.join(call[0][0] for call in mock_print.call_args_list if call[0]))

    def test_no_graph_file_no_graph(self, mock_unlink, mock_symlink, mock_copy):
        status, mock_run, popen, printed = self.apply_with_graph(None, self.graph_result())
        self.assertEqual(status, 0)
        mock_run.assert_not_called()
        self.assertNotIn('graph', printed.lower())

    def test_a_graph_that_fails_does_not_stop_the_apply(self, mock_unlink, mock_symlink, mock_copy):
        graph_file = os.path.join(self.folder, 'sumaform-graph.dot.gz')
        for result in (self.graph_result('', 1, 'Error: Unsupported argument\nthe last line of the error'),
                       OSError('no such binary'), subprocess.TimeoutExpired('tofu', 600)):
            kwargs = {'side_effect': result} if isinstance(result, Exception) else {'return_value': result}
            terraformer = self.terraformer(graph_file=graph_file)
            with patch('terracumber.terraformer.Popen', return_value=FakeProcess(APPLY_OUTPUT)), \
                    patch('terracumber.terraformer.run', **kwargs), patch('builtins.print') as p:
                status = terraformer.apply()
            printed = ''.join(call[0][0] for call in p.call_args_list if call[0])
            self.assertEqual(status, 0)  # the deployment went on
            self.assertIn('WARNING: the graph of the configuration was not written to ' + graph_file, printed)
            self.assertFalse(os.path.exists(graph_file))
        self.assertIn('the last line of the error', self.last_warning(graph_file))

    def last_warning(self, graph_file):
        with open(self.output_file) as f:
            return [line for line in f.read().splitlines() if 'WARNING: the graph' in line][0]

    def test_no_output_file(self, mock_unlink, mock_symlink, mock_copy):
        terraformer = terraformer_module.Terraformer(self.folder, 'main.tf', 'libvirt', terraform_bin='tofu')
        with patch('terracumber.terraformer.Popen', return_value=FakeProcess(APPLY_OUTPUT)):
            with patch('builtins.print') as mock_print:
                self.assertEqual(terraformer.apply(), 0)
        printed = [call[0][0] for call in mock_print.call_args_list if call[0] and call[0][0] in APPLY_OUTPUT]
        self.assertEqual(printed, APPLY_OUTPUT)
