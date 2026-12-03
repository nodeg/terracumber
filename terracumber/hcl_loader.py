"""Load HCL files with python-hcl2 7 and 8, which return the same data in the same shape"""
import hcl2

try:
    from hcl2.utils import SerializationOptions
except ImportError:  # python-hcl2 7 and earlier: there are no options, and no need for them
    SerializationOptions = None


def load(file):
    """Return what hcl2.load returns with python-hcl2 7, whatever the version installed.

    python-hcl2 8 adds the comments of the file (__comments__, __inline_comments__) and a __is_block__ marker to the
    data, and gives the strings as they are written in the file: with their quotes, with their escapes ("say \\"hi\\"").
    Its options turn it all off, so that the callers do not need to know the version.
    """
    if SerializationOptions is None:
        return hcl2.load(file)
    return hcl2.load(file, serialization_options=SerializationOptions(
        with_comments=False, explicit_blocks=False, strip_string_quotes=True))
