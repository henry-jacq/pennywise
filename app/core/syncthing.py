"""Ask the Syncthing program on this device whether the sync folder is up to date."""

import json
import time
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen

from pydantic import BaseModel, Field, TypeAdapter

from app.core.config import SyncthingSettings

TIMEOUT_SECONDS = 3
# How long to wait for files that are still arriving.
MAX_WAIT_SECONDS = 15


class SharedWith(BaseModel):
    device_id: str = Field(alias="deviceID")


class Folder(BaseModel):
    id: str
    path: str
    devices: list[SharedWith]


class Device(BaseModel):
    id: str = Field(alias="deviceID")
    name: str


class Connection(BaseModel):
    connected: bool


class LastSeen(BaseModel):
    last_seen: datetime = Field(alias="lastSeen")


class Progress(BaseModel):
    missing: int = Field(alias="needTotalItems")


def wait_for_files(settings: SyncthingSettings, path: Path) -> str | None:
    """Wait until everything has arrived. Returns a warning if newer data may be missing."""
    try:
        folder = _find_folder(settings, path)
        if folder is None:
            return f"Syncthing does not share {path}, so newer data may be missing."
        if not _all_received(settings, folder):
            return "Syncthing is still receiving files, so newer data may be missing."
        return _nobody_connected(settings, folder)
    except (OSError, ValueError) as error:
        return f"Syncthing could not be asked ({error}), so newer data may be missing."


def _find_folder(settings: SyncthingSettings, path: Path) -> Folder | None:
    folders = TypeAdapter(list[Folder]).validate_python(_get(settings, "config/folders"))
    matches = [f for f in folders if Path(f.path).expanduser().resolve() == path.resolve()]
    return matches[0] if matches else None


def _all_received(settings: SyncthingSettings, folder: Folder) -> bool:
    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while Progress.model_validate(_get(settings, f"db/status?folder={folder.id}")).missing:
        if time.monotonic() > deadline:
            return False
        time.sleep(1)
    return True


def _nobody_connected(settings: SyncthingSettings, folder: Folder) -> str | None:
    """One connected device is enough, as it passes on what it got from the others."""
    # Syncthing lists every device here except the one it runs on.
    connections = TypeAdapter(dict[str, Connection]).validate_python(
        _get(settings, "system/connections")["connections"]
    )
    others = [d.device_id for d in folder.devices if d.device_id in connections]
    if any(connections[device_id].connected for device_id in others):
        return None
    names = {
        device.id: device.name
        for device in TypeAdapter(list[Device]).validate_python(_get(settings, "config/devices"))
    }
    seen = TypeAdapter(dict[str, LastSeen]).validate_python(_get(settings, "stats/device"))
    details = ", ".join(
        f"{names[device_id]} {_last_seen(seen.get(device_id))}" for device_id in others
    )
    return f"No other device is connected ({details}), so newer data may be missing."


def _last_seen(seen: LastSeen | None) -> str:
    if seen is None or seen.last_seen.year <= 1970:  # how Syncthing writes "never"
        return "never seen"
    return f"last seen {seen.last_seen.astimezone():%Y-%m-%d %H:%M}"


def _get(settings: SyncthingSettings, question: str) -> object:
    request = Request(f"{settings.url}/rest/{question}", headers={"X-API-Key": settings.api_key})
    with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.load(response)
