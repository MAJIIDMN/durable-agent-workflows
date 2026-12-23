"""The two kinds of failure a tool can report, plus mistakes in the settings."""


class TransientError(Exception):
    """Trying again may help: a timeout, a rate limit, a server error."""


class PermanentError(Exception):
    """Trying again cannot help: the other side understood the request and refused it."""


class SettingsError(ValueError):
    """A setting names something that does not exist or cannot work."""
