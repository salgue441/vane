"""Expected failures of a cycle."""


class PublishError(Exception):
    """A snapshot could not be published; nothing was made visible to readers."""
