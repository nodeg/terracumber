"""Load HCL files with python-hcl2 7 and 8, which return the same data in the same shape"""
import io
import re

import hcl2

try:
    from hcl2.utils import SerializationOptions
except ImportError:  # python-hcl2 7 and earlier: there are no options, and no need for them
    SerializationOptions = None

# python-hcl2 7 does not decode them: "A" is loaded as A, as is "\\u0041", the two cannot be told apart
UNICODE_ESCAPE = re.compile(r'\\[uU][0-9a-fA-F]{4}')


def load(file):
    """Return what hcl2.load returns with python-hcl2 7, whatever the version installed.

    python-hcl2 8 adds the comments of the file (__comments__, __inline_comments__) and a __is_block__ marker to the
    data, gives the strings as they are written in the file (with their quotes and escapes: "say \\"hi\\""), and keeps
    the delimiters of the heredocs. Its options turn it all off, so that the callers do not need to know the version.
    They work as expected from python-hcl2 8.1.3: the releases before do not decode the escapes.
    """
    if SerializationOptions is None:
        text = file.read()
        if UNICODE_ESCAPE.search(text):
            raise ValueError('python-hcl2 7 does not decode the unicode escapes (\\uXXXX) of the strings, the values '
                             'would change: install python-hcl2 8.1.3 or newer')
        return hcl2.load(io.StringIO(text))
    return hcl2.load(file, serialization_options=SerializationOptions(
        with_comments=False, explicit_blocks=False, strip_string_quotes=True, preserve_heredocs=False))
