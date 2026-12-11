"""Process-level settings every service reads from its environment."""

from collections.abc import Callable, Mapping
from pathlib import Path

_TRUE = {"1", "true", "yes", "on"}


def polling_from(env: Mapping[str, str]) -> bool:
    """Report whether ``VANE_CONFIG_POLL`` asks the settings watcher to poll.

    Container bind mounts often deliver no change notifications, so the
    containers set this to a true value.
    """
    return env.get("VANE_CONFIG_POLL", "").strip().lower() in _TRUE


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def heartbeat_from(env: Mapping[str, str]) -> Callable[[], None]:
    """Return a function that signals liveness through ``VANE_HEARTBEAT_FILE``.

    Each call creates the file or refreshes its modification time, which a
    container healthcheck compares with the clock. Without the variable the
    returned function does nothing.
    """
    name = env.get("VANE_HEARTBEAT_FILE")
    if not name:
        return lambda: None
    path = Path(name)

    def beat() -> None:
        _touch(path)

    return beat
