import importlib
import io
import sys
import unittest
from unittest.mock import patch

from terracumber import hcl_loader

CONTENT = '''# A comment
variable "SCC_USER" {
  default = "say \\"hi\\" # not a comment" # a comment
}

variable "PATHS" {
  default = "C:\\\\dir\\nnext"
}

ENVIRONMENT = {
  controller = {
    mac = "aa:bb" # inline
  }
}
'''


class TestHclLoader(unittest.TestCase):
    """The same data with python-hcl2 7 and 8"""

    def setUp(self):
        self.data = hcl_loader.load(io.StringIO(CONTENT))

    def test_there_is_nothing_but_the_configuration(self):
        self.assertEqual(sorted(self.data), ['ENVIRONMENT', 'variable'])
        self.assertEqual(self.data['ENVIRONMENT'], {'controller': {'mac': 'aa:bb'}})

    def test_blocks_are_named_without_quotes_and_have_no_marker(self):
        self.assertEqual([list(block) for block in self.data['variable']], [['SCC_USER'], ['PATHS']])
        self.assertEqual(list(self.data['variable'][0]['SCC_USER']), ['default'])

    def test_strings_are_decoded(self):
        self.assertEqual(self.data['variable'][0]['SCC_USER']['default'], 'say "hi" # not a comment')
        self.assertEqual(self.data['variable'][1]['PATHS']['default'], 'C:\\dir\nnext')

    def test_heredocs_are_their_text(self):
        data = hcl_loader.load(io.StringIO('a = <<EOT\nline one\nline "two"\nEOT\nb = <<-EOT\n    indented\n    EOT\n'))
        self.assertEqual(data, {'a': 'line one\nline "two"', 'b': 'indented'})

    def test_unicode_escapes(self):
        text = 'a = "\\u0041\\u00e9"\nb = "back\\\\slash"\n'
        if hcl_loader.SerializationOptions is None:
            # python-hcl2 7 does not decode "\\u0041": the value would change, so the file is refused
            with self.assertRaises(ValueError):
                hcl_loader.load(io.StringIO(text))
            self.assertEqual(hcl_loader.load(io.StringIO('b = "back\\\\slash"\n')), {'b': 'back\\slash'})
        else:
            self.assertEqual(hcl_loader.load(io.StringIO(text)), {'a': 'Aé', 'b': 'back\\slash'})

    def test_unicode_escape_guard_looks_at_quoted_strings_only(self):
        guard = hcl_loader.has_unicode_escape
        self.assertTrue(guard('a = "\\u0041"\n'))
        self.assertTrue(guard('a = "x \\U0001F600 y"\n'))
        self.assertTrue(guard('a = "${var.x}-\\u00e9"\n'))
        self.assertTrue(guard('a = "${f("q")}\\u00e9"\n'))
        # Braces inside an expression do not end it early
        self.assertTrue(guard('a = "${merge({a = 1}, {b = 2})}\\u00e9"\n'))
        self.assertFalse(guard('a = "${merge({a = 1}, {b = 2})}" # \\u00e9\n'))
        # An escaped backslash is not the start of an escape
        self.assertFalse(guard('a = "\\\\u0041"\n'))
        self.assertFalse(guard('a = "\\\\\\\\u0041"\n'))
        self.assertTrue(guard('a = "\\\\\\u0041"\n'))
        # Comments, heredocs and what is not a unicode escape
        self.assertFalse(guard('# \\u0041 in a comment\na = 1\n'))
        self.assertFalse(guard('a = 1 // \\u0041\nb = 2 /* \\u0041 */\n'))
        self.assertFalse(guard('a = <<EOT\n\\u0041 and "quotes\nEOT\nb = "x"\n'))
        self.assertFalse(guard('a = <<-EOT\n    \\u0041\n    EOT\n'))
        self.assertFalse(guard('a = "\\n \\t \\" $${x} \\\\"\nb = "u0041"\n'))
        # A string after a heredoc or a comment is looked at again
        self.assertTrue(guard('a = <<EOT\nx\nEOT\nb = "\\u0041"\n'))
        self.assertTrue(guard('# "\nb = "\\u0041"\n'))

    def test_files_with_the_text_of_an_escape_outside_of_a_string_are_loaded(self):
        text = '# \\u0041\na = <<EOT\n\\u0041\nEOT\nb = "\\\\u0041"\n'
        self.assertEqual(hcl_loader.load(io.StringIO(text)), {'a': '\\u0041', 'b': '\\u0041'})

    def test_python_hcl2_7_loads_the_text_it_was_given(self):
        # The path of python-hcl2 7, which has no options: with the version installed it is the same call
        with patch.object(hcl_loader, 'SerializationOptions', None), \
                patch.object(hcl_loader.hcl2, 'load', return_value={'a': 1}) as mock_load:
            self.assertEqual(hcl_loader.load(io.StringIO('a = 1\n')), {'a': 1})
            self.assertEqual(mock_load.call_args[0][0].read(), 'a = 1\n')
            with self.assertRaises(ValueError) as error:
                hcl_loader.load(io.StringIO('a = "\\u0041"\n'))
            self.assertIn('8.1.3', str(error.exception))
            self.assertEqual(mock_load.call_count, 1)  # the file with the escape was not given to python-hcl2

    def test_there_are_no_options_when_python_hcl2_has_none(self):
        try:
            with patch.dict(sys.modules, {'hcl2.utils': None}):  # import hcl2.utils then fails, as with python-hcl2 7
                importlib.reload(hcl_loader)
                self.assertIsNone(hcl_loader.SerializationOptions)
        finally:
            importlib.reload(hcl_loader)
        # The module is as before for the other tests
        self.assertEqual(hcl_loader.SerializationOptions is None, 'hcl2.utils' not in sys.modules)


if __name__ == '__main__':
    unittest.main()
