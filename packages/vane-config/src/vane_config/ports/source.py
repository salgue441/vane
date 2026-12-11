"""Port for reading raw settings content.

The protocol is declared in the domain, which uses it and imports nothing from
this layer; adapters find it here with the other ports.
"""

from vane_config.domain.source import SettingsSource

__all__ = ["SettingsSource"]
