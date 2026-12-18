"""One optional directory selected by the service launcher, never by a request."""
from dataclasses import dataclass
import os
from pathlib import Path

from workbench.execution.local_directory import local_scope


def _identity(raw):
    try:
        scope = local_scope(raw)
    except (OSError, ValueError):
        return None
    if scope is None or len(scope['directories']) < 2:
        return None
    return scope['path'], tuple((dev, ino) for _, dev, ino in scope['directories'])


@dataclass(frozen=True, repr=False)
class CodexGitRoot:
    instance_id: str
    status: str
    identity: tuple | None = None

    @classmethod
    def capture(cls, instance_id, raw):
        if raw is None:
            return cls(instance_id, 'unset')
        # Inspect the original spelling before Path can normalize dot segments or links.
        identity = None
        if not any(c in raw for c in '*?"<>|\0') and ':' not in raw[2:]:
            identity = _identity(raw)
        if identity is None:
            return cls(instance_id, 'invalid')
        return cls(instance_id, 'registered', identity)

    def decision(self, directory: Path, instance_id: str) -> str:
        if not instance_id or instance_id != self.instance_id:
            return 'unverified'
        if self.identity is None:
            return self.status
        if os.path.normcase(str(directory)) != self.identity[0]:
            return 'other'
        return 'matched' if _identity(str(directory)) == self.identity else 'unverified'
