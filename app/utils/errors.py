class ConversionError(RuntimeError):
    """The conversion failed. The message is safe to return to the caller."""


class ConversionTimeout(ConversionError):
    """The conversion ran past its time limit and was killed."""


class InvalidOptionError(ValueError):
    """A submitted option value is not acceptable. The message is safe to return."""
