import os
import tempfile
import unittest
from unittest.mock import patch, mock_open
from terracumber import hcl_loader, tfvars_cleaner


class TestTfvarsCleaner(unittest.TestCase):

    def test_to_hcl_simple_types(self):
        """Test basic HCL conversion for strings, bools, and nulls."""
        self.assertEqual(tfvars_cleaner.to_hcl("value"), '"value"')
        self.assertEqual(tfvars_cleaner.to_hcl(True), 'true')
        self.assertEqual(tfvars_cleaner.to_hcl(False), 'false')
        self.assertEqual(tfvars_cleaner.to_hcl(None), 'null')
        self.assertEqual(tfvars_cleaner.to_hcl(123), '123')

    def test_to_hcl_lists(self):
        """Test HCL conversion for lists."""
        data = ["a", "b", 1]
        expected = '["a", "b", 1]'
        self.assertEqual(tfvars_cleaner.to_hcl(["a", "b"]), '["a", "b"]')
        self.assertEqual(tfvars_cleaner.to_hcl(data), expected)

    def test_to_hcl_dictionaries(self):
        """Test HCL conversion for dictionaries (nested blocks)."""
        data = {
            "key1": "value1",
            "key2": {
                "nested": "value2"
            }
        }
        expected = 'key1 = "value1"\nkey2 = {\n  nested = "value2"\n}'
        self.assertEqual(tfvars_cleaner.to_hcl(data).strip(), expected.strip())

    def test_get_default_keep_list_delete_all_false(self):
        """Test default retention when delete_all is False (keep infrastructure)."""
        env_config = {
            "controller": {},
            "server": {},
            "proxy": {},
            "sles15_minion": {},
            "ubuntu_client": {}
        }
        # Should exclude 'minion' and 'client' keywords
        expected = {'controller', 'server', 'proxy'}
        result = tfvars_cleaner.get_default_keep_list(env_config, delete_all=False)
        self.assertEqual(result, expected)

    def test_get_default_keep_list_delete_all_true(self):
        """Test default retention when delete_all is True (keep only core)."""
        env_config = {
            "controller": {},
            "server": {},
            "proxy": {},  # Should be removed
            "monitoring_server": {},  # Should be removed
            "sles15_minion": {},  # Should be removed
            "sles15_buildhost": {}  # Should be removed
        }
        # Should exclude proxies, monitoring, buildhosts, terminals, minions, clients
        expected = {'controller', 'server'}
        result = tfvars_cleaner.get_default_keep_list(env_config, delete_all=True)
        self.assertEqual(result, expected)

    @patch('terracumber.tfvars_cleaner.hcl_loader.load')
    @patch('builtins.open', new_callable=mock_open)
    @patch('terracumber.tfvars_cleaner.logger')
    def test_clean_tfvars(self, mock_logger, mock_file, mock_hcl_load):
        """Test the full clean_tfvars process."""
        # Mock input data found in the tfvars file
        input_data = {
            'ENVIRONMENT_CONFIGURATION': {
                'controller': {'mac': 'aa:bb:cc'},
                'sles15_minion': {'mac': '11:22:33'},
                'rocky_minion': {'mac': '44:55:66'}
            },
            'BASE_CONFIGURATIONS': {
                'base_core': {}
            }
        }
        mock_hcl_load.return_value = input_data
        explicit_keep = ['rocky_minion']
        tfvars_cleaner.clean_tfvars('dummy.tfvars', explicit_keep, delete_all=False)
        handle = mock_file()
        written_content = "".join(call.args[0] for call in handle.write.call_args_list)
        self.assertIn('controller = {', written_content)
        self.assertIn('rocky_minion = {', written_content)
        self.assertNotIn('sles15_minion = {', written_content)
        self.assertIn('BASE_CONFIGURATIONS', written_content)

    def test_to_hcl_escapes_what_a_string_needs(self):
        """What the loader decoded is escaped again: the quote, the backslash and the control characters."""
        self.assertEqual(tfvars_cleaner.to_hcl('say "hi"'), '"say \\"hi\\""')
        self.assertEqual(tfvars_cleaner.to_hcl('back\\slash'), '"back\\\\slash"')
        self.assertEqual(tfvars_cleaner.to_hcl('a\nb\tc'), '"a\\nb\\tc"')
        # A value that has quotes of its own keeps them
        self.assertEqual(tfvars_cleaner.to_hcl('"x"'), '"\\"x\\""')


CONTENT = '''# The environment
name_prefix = "test_" # a prefix
count = 3
flags = [true, false]
tags = ["a", "b"]
quoted = "say \\"hi\\" and back\\\\slash"
multiline = "line one\\nline two"

ENVIRONMENT_CONFIGURATION = {
  # Core Infrastructure
  controller = {
    mac = "aa:bb:cc" # the controller
    memory = 4096
    roles = ["controller", "x__y"]
  }
  # Standard Minions
  sles15_minion = {
    mac = "11:22:33"
  }
  rocky_minion = {
    mac = "44:55:66"
  }
  proxy = {
    mac = "77:88:99"
  }
}
'''


class TestCleanRealFiles(unittest.TestCase):
    """With the python-hcl2 installed, whatever its version, the files are written back as valid HCL."""

    def clean(self, content, keep, delete_all=False):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'test.tfvars')
            with open(path, 'w') as f:
                f.write(content)
            tfvars_cleaner.clean_tfvars(path, keep, delete_all=delete_all)
            with open(path) as f:
                cleaned = f.read()
            with open(path) as f:
                reloaded = hcl_loader.load(f)
        return cleaned, reloaded

    def test_the_default_keeps_what_is_not_a_minion(self):
        cleaned, reloaded = self.clean(CONTENT, [])
        self.assertNotIn('__comments__', cleaned)
        self.assertNotIn('__inline_comments__', cleaned)
        self.assertNotIn('__is_block__', cleaned)
        self.assertEqual(sorted(reloaded['ENVIRONMENT_CONFIGURATION']), ['controller', 'proxy'])
        # What is kept is the same after the round trip
        original = hcl_loader.load(__import__('io').StringIO(CONTENT))
        for key in ('name_prefix', 'count', 'flags', 'tags', 'quoted', 'multiline'):
            self.assertEqual(reloaded[key], original[key], key)
        self.assertEqual(reloaded['ENVIRONMENT_CONFIGURATION']['controller'],
                         {'mac': 'aa:bb:cc', 'memory': 4096, 'roles': ['controller', 'x__y']})
        self.assertEqual(reloaded['quoted'], 'say "hi" and back\\slash')

    def test_explicit_keep_with_comments(self):
        cleaned, reloaded = self.clean(CONTENT, ['rocky_minion'])
        self.assertEqual(sorted(reloaded['ENVIRONMENT_CONFIGURATION']), ['controller', 'proxy', 'rocky_minion'])
        self.assertEqual(reloaded['ENVIRONMENT_CONFIGURATION']['rocky_minion'], {'mac': '44:55:66'})
        self.assertNotIn('# ', cleaned)

    def test_delete_all_with_comments(self):
        cleaned, reloaded = self.clean(CONTENT, [], delete_all=True)
        self.assertEqual(sorted(reloaded['ENVIRONMENT_CONFIGURATION']), ['controller'])
        self.assertNotIn('proxy', cleaned)

    def test_heredocs_and_escapes_are_the_same_after_the_round_trip(self):
        content = 'text = <<EOT\nline one\nline "two"\nEOT\nquoted = "a \\\\ b \\"c\\""\n'
        cleaned, reloaded = self.clean(content, [])
        self.assertEqual(reloaded, {'text': 'line one\nline "two"', 'quoted': 'a \\ b "c"'})
        self.assertNotIn('EOT', cleaned)

    def test_a_list_of_objects_is_written_and_read_back(self):
        content = 'disks = [{ size = 10, name = "a" }, { size = 20, name = "b" }]\nnames = ["x", "y"]\nempty = []\n'
        cleaned, reloaded = self.clean(content, [])
        self.assertEqual(reloaded, {'disks': [{'size': 10, 'name': 'a'}, {'size': 20, 'name': 'b'}],
                                    'names': ['x', 'y'], 'empty': []})

    def test_a_double_underscore_in_a_value_or_a_name_is_kept(self):
        """Only the metadata of the parser is not written, not what the user wrote"""
        cleaned, reloaded = self.clean('name__prefix = "a__b"\n__comments__ = "mine"\n', [])
        self.assertEqual(reloaded, {'name__prefix': 'a__b', '__comments__': 'mine'})


if __name__ == '__main__':
    unittest.main()
