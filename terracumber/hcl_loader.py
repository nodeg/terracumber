"""Load HCL files with python-hcl2 7 and 8, which return the same data in the same shape"""
import io
import re

import hcl2

try:
    from hcl2.utils import SerializationOptions
except ImportError:  # python-hcl2 7 and earlier: there are no options, and no need for them
    SerializationOptions = None

UNICODE_ESCAPE = re.compile(r'\\[uU][0-9a-fA-F]{4}')
HEREDOC = re.compile(r'<<-?([A-Za-z_][\w-]*)[ \t]*\r?\n')


def has_unicode_escape(text):
    """Tell if a quoted string of the HCL text has a unicode escape (\\uXXXX or \\UXXXXXXXX).

    python-hcl2 7 does not decode them. Comments and heredocs, where a backslash has no meaning, are not looked at,
    and "\\\\u0041" (an escaped backslash, then u0041) is not an escape.
    """
    stack = []  # 'string' (between quotes), 'expr' (inside ${ } of a string), 'brace' (a { } inside an expr)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        top = stack[-1] if stack else None
        if top == 'string':
            if c == '\\':
                if UNICODE_ESCAPE.match(text, i):
                    return True
                i += 2
                continue
            if c == '"':
                stack.pop()
            elif text.startswith(('$${', '%%{'), i):
                i += 3
                continue
            elif text.startswith(('${', '%{'), i):
                stack.append('expr')
                i += 2
                continue
        else:
            if c == '"':
                stack.append('string')
            elif top is not None and c == '{':
                stack.append('brace')
            elif top is not None and c == '}':
                stack.pop()
            elif top is None:
                if c == '#' or text.startswith('//', i):
                    end = text.find('\n', i)
                    i = n if end < 0 else end
                    continue
                if text.startswith('/*', i):
                    end = text.find('*/', i + 2)
                    i = n if end < 0 else end + 2
                    continue
                heredoc = HEREDOC.match(text, i)
                if heredoc:
                    closing = re.compile(r'^[ \t]*%s[ \t]*$' % re.escape(heredoc.group(1)), re.M)
                    end = closing.search(text, heredoc.end())
                    i = n if end is None else end.end()
                    continue
        i += 1
    return False


def load(file):
    """Return what hcl2.load returns with python-hcl2 7, whatever the version installed.

    python-hcl2 8 adds the comments of the file (__comments__, __inline_comments__) and a __is_block__ marker to the
    data, gives the strings as they are written in the file (with their quotes and escapes: "say \\"hi\\""), and keeps
    the delimiters of the heredocs. Its options turn it all off, so that the callers do not need to know the version.
    They work as expected from python-hcl2 8.1.3: the releases before do not decode the escapes.
    """
    if SerializationOptions is None:
        text = file.read()
        if has_unicode_escape(text):
            raise ValueError('python-hcl2 7 does not decode the unicode escapes (\\uXXXX) of the strings, the values '
                             'would change: install python-hcl2 8.1.3 or newer')
        return hcl2.load(io.StringIO(text))
    return hcl2.load(file, serialization_options=SerializationOptions(
        with_comments=False, explicit_blocks=False, strip_string_quotes=True, preserve_heredocs=False))
