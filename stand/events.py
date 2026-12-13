"""Журнал жизненного цикла экземпляров."""

import json
import time
from pathlib import Path


def write_event(path: Path, event: str, instance: str, running: int, registered: int) -> None:
    record = {
        "t_epoch": time.time(),
        "event": event,
        "instance": instance,
        "n_running": running,
        "n_registered": registered,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")
        stream.flush()
