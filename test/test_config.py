from terracumber import config
import os
import tempfile
import unittest


class TestUtils(unittest.TestCase):
    def test_read_config(self):
        # SCC_USER and SCC_PASSWORD do not have value on the TF
        variables = {"URL_PREFIX": "https://ci.suse.de/view/Manager/view/Uyuni/job/uyuni-master-cucumber-pipeline-NUE",
                     "CUCUMBER_COMMAND": "export PRODUCT='Uyuni' && cd /root/spacewalk/testsuite && rake cucumber:testsuite",
                     "CUCUMBER_BRANCH": "master",
                     "CUCUMBER_RESULTS": "/root/spacewalk/testsuite",
                     "MAIL_SUBJECT": "Results Uyuni-Master $status: $tests scenarios ($failures failed, $errors errors, $skipped skipped, $passed passed)",
                     "MAIL_TEMPLATE": "test/resources/templates/mail-template-jenkins.txt",
                     "MAIL_SUBJECT_ENV_FAIL": "Results Uyuni-Master: Environment setup failed",
                     "MAIL_TEMPLATE_ENV_FAIL": "test/resources/templates/mail-template-jenkins-env-fail.txt",
                     "MAIL_FROM": "galaxy-ci@suse.de",
                     "MAIL_TO": "juliogonzalez@localhost",
                     "GIT_USER": "null",
                     "GIT_PASSWORD": "null"}
        self.maxDiff = None
        self.assertDictEqual(config.read_config('test/resources/test.tf'), variables)

    def test_read_config_with_escaped_strings(self):
        content = ('variable "A" {\n  default = "echo \\"hi\\""\n}\n'
                   'variable "B" {\n  default = "back\\\\slash"\n}\n'
                   'variable "C" {\n  default = "plain"\n}\n'
                   'variable "D" {\n  default = null\n}\n'
                   'variable "E" {\n  default = 5\n}\n'
                   'variable "F" {\n  default = "\\"x\\""\n}\n')
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'test.tf')
            with open(path, 'w') as f:
                f.write(content)
            self.assertEqual(config.read_config(path),
                             {'A': 'echo "hi"', 'B': 'back\\slash', 'C': 'plain', 'D': 'null', 'E': 5, 'F': '"x"'})

    def test_read_config_values_and_what_has_no_value(self):
        content = ('variable "WITH_DEFAULT" {\n  default = "x"\n}\n'
                   'variable "NO_DEFAULT" {\n  description = "no value"\n}\n'
                   'variable "LIST" {\n  default = ["a", "b"]\n}\n'
                   'variable "FLAG" {\n  default = false\n}\n')
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'test.tf')
            with open(path, 'w') as f:
                f.write(content)
            # A variable without default is not in the result, a list is a list, false is not null
            self.assertEqual(config.read_config(path), {'WITH_DEFAULT': 'x', 'LIST': ['a', 'b'], 'FLAG': False})

    def test_read_config_of_a_file_without_variables(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'test.tfvars')
            with open(path, 'w') as f:
                f.write('name_prefix = "x"\n')
            self.assertEqual(config.read_config(path), {})


if __name__ == '__main__':
    unittest.main()
