"""Share data between devices through a folder that another tool keeps in sync.

Each change writes a complete new version. A version lists the ones it replaces, so two devices that
changed the same version leave two latest versions. Those are merged. If they contradict each other,
the sync stops and the user decides.
"""

import os
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import CycleStatus, SyncState
from app.services.merge import content, merge_data
from app.services.transfer import (
    DataFile,
    clear_data,
    export_data,
    has_data,
    import_data,
    read_file,
    write_file,
)

# Replaced versions kept in the folder, in case an old one is needed.
KEPT_VERSIONS = 20
# Any fixed number works. It makes two commands started together sync one after the other.
LOCK_NUMBER = 7_366_429


class Version(BaseModel):
    id: str
    replaces: list[str]
    device: str
    saved_at: datetime
    data: DataFile

    @property
    def name(self) -> str:
        """Short enough to type."""
        return self.id[:6]


@dataclass
class Shared:
    """The folder and who is using it."""

    folder: Path
    device: str
    now: datetime


@dataclass
class Difference:
    table: str
    row_name: str
    values: dict[str, object]


def sync(session: Session, shared: Shared) -> Version | None:
    """Share local changes, then load a newer version. Returns the version if one was loaded."""
    session.execute(select(func.pg_advisory_xact_lock(LOCK_NUMBER)))
    versions = read_versions(shared.folder)
    state = session.get(SyncState, 1)
    local = export_data(session)
    digest = _digest(local)

    same = next((v for v in latest(versions) if _digest(v.data) == digest), None)
    if same:
        state = _remember(session, same.id, digest)
    elif has_data(session) and _is_unshared(state, digest, versions):
        version = _new_version(shared, local, _replaced_by_local(state, versions))
        write_version(shared.folder, version)
        versions.append(version)
        state = _remember(session, version.id, digest)

    while len(latest(versions)) > 1:
        merged = _merge(session, versions)
        write_version(shared.folder, merged)
        versions.append(merged)
    newest = latest(versions)
    _remove_old(shared.folder, versions)
    if not newest or (state and state.version_id == newest[0].id):
        return None
    _load(session, newest[0].data)
    _remember(session, newest[0].id, _digest(newest[0].data))
    return newest[0]


def keep(shared: Shared, name: str) -> None:
    """Settle a conflict: the chosen version replaces every other latest one."""
    newest = latest(read_versions(shared.folder))
    chosen = [version for version in newest if version.name == name]
    if len(newest) < 2:
        raise ValueError("There is no conflict to settle")
    if len(chosen) != 1:
        raise ValueError(f"{name!r} not found. Known: {', '.join(v.name for v in newest)}")
    replaces = {old for version in newest for old in [version.id, *version.replaces]}
    write_version(shared.folder, _new_version(shared, chosen[0].data, sorted(replaces)))


def compare(version: Version, newest: list[Version]) -> tuple[list[BaseModel], list[Difference]]:
    """Transactions only this version has, and how its other rows differ from the other versions."""
    others = [other for other in newest if other.id != version.id]
    known = [content(row) for other in others for row in other.data.transactions]
    transactions = [row for row in version.data.transactions if content(row) not in known]
    differences = [
        difference
        for table in DataFile.model_fields
        if table != "transactions"
        for difference in _differences(table, version, others)
    ]
    return transactions, differences


def _differences(table: str, version: Version, others: list[Version]) -> list[Difference]:
    """A row that another version does not have at all counts as different in every field."""
    found = []
    for row in getattr(version.data, table):
        if getattr(row, "status", None) == CycleStatus.upcoming:
            continue  # planned by Pennywise, not entered by the user
        values: dict[str, object] = {}
        for other in others:
            other_row = next((r for r in getattr(other.data, table) if r.id == row.id), None)
            other_values = content(other_row) if other_row else {}
            values |= {k: v for k, v in content(row).items() if other_values.get(k) != v}
        if values:
            name = getattr(row, "name", f"number {row.id}")
            found.append(Difference(table.replace("_", " "), name, values))
    return found


def latest(versions: list[Version]) -> list[Version]:
    """Versions that no other one replaces. More than one means a conflict."""
    replaced = {old for version in versions for old in version.replaces}
    return [version for version in versions if version.id not in replaced]


def read_versions(folder: Path) -> list[Version]:
    """Oldest first."""
    if not folder.is_dir():
        raise ValueError(f"the sync folder {folder} does not exist")
    versions = [read_file(path, Version) for path in folder.glob("*.json")]
    return sorted(versions, key=lambda version: version.saved_at)


def write_version(folder: Path, version: Version) -> None:
    """Appears under its final name only once complete, so no device reads half a file."""
    unfinished = folder / f".{version.id}.tmp"
    write_file(unfinished, version)
    os.replace(unfinished, _path(folder, version))


def _merge(session: Session, versions: list[Version]) -> Version:
    """Every device gets exactly the same result, so two devices may do this at the same time."""
    first, second = sorted(latest(versions), key=lambda version: version.id)[:2]
    try:
        data = merge_data(_common_base(first, second, versions).data, first.data, second.data)
        _check_fits(session, data)
    except ValueError as error:
        raise ValueError(
            f"Two devices made changes that cannot be combined: {error}. Nothing is lost. "
            "Compare them with: pennywise sync status"
        ) from error
    return Version(
        id=sha256(f"{first.id}{second.id}".encode()).hexdigest()[:32],
        replaces=sorted({first.id, second.id, *first.replaces, *second.replaces}),
        device=" + ".join(sorted({first.device, second.device})),
        saved_at=max(first.saved_at, second.saved_at),
        data=data,
    )


def _common_base(first: Version, second: Version, versions: list[Version]) -> Version:
    """The last version both devices had."""
    shared_ids = {*first.replaces} & {*second.replaces}
    bases = [version for version in versions if version.id in shared_ids]
    if not bases:
        raise ValueError("they have no earlier version in common")
    return max(bases, key=lambda version: len(version.replaces))


def _check_fits(session: Session, data: BaseModel) -> None:
    """Try the data on the real tables, whose rules catch what a merge cannot see."""
    attempt = session.begin_nested()
    try:
        _load(session, data)
    except IntegrityError as error:
        raise ValueError("together they break a rule of the database") from error
    finally:
        attempt.rollback()


def _load(session: Session, data: BaseModel) -> None:
    clear_data(session)
    import_data(session, data)


def _is_unshared(state: SyncState | None, digest: str, versions: list[Version]) -> bool:
    if state is None or state.data_digest != digest:
        return True
    known = {name for version in versions for name in [version.id, *version.replaces]}
    return state.version_id not in known


def _replaced_by_local(state: SyncState | None, versions: list[Version]) -> list[str]:
    if state is None:
        return []
    older = next((v.replaces for v in versions if v.id == state.version_id), [])
    return [*older, state.version_id]


def _new_version(shared: Shared, data: BaseModel, replaces: list[str]) -> Version:
    return Version(
        id=uuid4().hex, replaces=replaces, device=shared.device, saved_at=shared.now, data=data
    )


def _remember(session: Session, version_id: str, digest: str) -> SyncState:
    return session.merge(SyncState(id=1, version_id=version_id, data_digest=digest))


def _remove_old(folder: Path, versions: list[Version]) -> None:
    newest = {version.id for version in latest(versions)}
    replaced = [version for version in versions if version.id not in newest]
    for version in replaced[:-KEPT_VERSIONS]:
        _path(folder, version).unlink(missing_ok=True)


def _path(folder: Path, version: Version) -> Path:
    return folder / f"{version.id}.json"


def _digest(data: BaseModel) -> str:
    return sha256(data.model_dump_json().encode()).hexdigest()
