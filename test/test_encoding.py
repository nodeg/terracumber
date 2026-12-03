import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The files of terracumber are UTF-8, whatever the locale of the machine that reads them
CONFIG = 'variable "MAIL_SUBJECT" {\n  default = "Résultats: café, 日本語, naïve"\n}\n'
TEMPLATE = 'Hello $name, the build of Zoë ✓ is done: ünïcödé\n'


def run_without_utf8(code, *args):
    """Run python the way a worker with the C locale does: without UTF-8 mode, text files are read as ASCII.

    The code and the arguments are ASCII: python cannot decode a command line with other characters in that locale."""
    env = dict(os.environ, LC_ALL='C', LANG='C', PYTHONUTF8='0', PYTHONCOERCECLOCALE='0')
    result = subprocess.run([sys.executable, '-c', code, *args], env=env, cwd=ROOT, check=False,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class TestEncoding(unittest.TestCase):
    def test_the_environment_of_these_tests_does_not_read_utf8_by_default(self):
        """Without it, the other tests would prove nothing"""
        path = os.path.join(tempfile.mkdtemp(), 'file')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(TEMPLATE)
        code = 'import sys, json\ntry:\n    open(sys.argv[1]).read()\n    print(json.dumps("read"))\n' \
               'except UnicodeDecodeError:\n    print(json.dumps("ascii"))\n'
        self.assertEqual(run_without_utf8(code, path), 'ascii')

    def test_read_config_with_non_ascii_values(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'test.tf')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(CONFIG)
            code = 'import sys, json\nfrom terracumber import config\n' \
                   'print(json.dumps(config.read_config(sys.argv[1])))\n'
            self.assertEqual(run_without_utf8(code, path), {'MAIL_SUBJECT': 'Résultats: café, 日本語, naïve'})

    def test_mail_template_with_non_ascii_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'template.txt')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(TEMPLATE)
            code = 'import sys, json\nfrom terracumber import mailer\n' \
                   'm = mailer.Mailer(sys.argv[1], "a@b", "c@d", "R\\u00e9sultat $name", {"name": "Zo\\u00eb"})\n' \
                   'print(json.dumps([m.get_subject(), m.get_message().get_payload(decode=True).decode("utf-8")]))\n'
            self.assertEqual(run_without_utf8(code, path),
                             ['Résultat Zoë', 'Hello Zoë, the build of Zoë ✓ is done: ünïcödé\n'])


if __name__ == '__main__':
    unittest.main()
