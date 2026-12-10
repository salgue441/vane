"""Errors raised by the settings domain."""


class ConfigError(Exception):
    """Base class for all settings errors."""


class SourceError(ConfigError):
    """The settings source could not be read."""


class InvalidSettingsError(ConfigError):
    """No valid settings exist to start from."""
