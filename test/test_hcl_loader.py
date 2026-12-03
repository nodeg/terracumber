import io
import unittest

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
            # python-hcl2 7 loads "\\u0041" like "\\\\u0041": the values would change, so it is refused
            with self.assertRaises(ValueError):
                hcl_loader.load(io.StringIO(text))
            self.assertEqual(hcl_loader.load(io.StringIO('b = "back\\\\slash"\n')), {'b': 'back\\slash'})
        else:
            self.assertEqual(hcl_loader.load(io.StringIO(text)), {'a': 'Aé', 'b': 'back\\slash'})


if __name__ == '__main__':
    unittest.main()
