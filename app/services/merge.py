"""Combine the changes two devices made to the same starting data.

Every row that only one device added, changed or deleted is taken from that device. If both changed
the same row differently, nobody can tell which is right, so the merge is refused.
"""

from pydantic import BaseModel
from sqlalchemy import Table

from app.models import GoalContribution, PlanLine, PlanStatus, ReserveEntry, Transaction
from app.services.planning import TARGET_MODELS
from app.services.transfer import TABLES, DataFile

# Set by each device on its own, so these do not count as a difference.
OWN_FIELDS = {"id", "created_at", "updated_at"}
# Two equal rows here are two real entries, such as the same bus fare paid twice.
ENTRIES = {
    Transaction.__tablename__,
    GoalContribution.__tablename__,
    ReserveEntry.__tablename__,
}

type Rows = dict[int, BaseModel]
# For each table, the new id of every row the second device added.
type NewIds = dict[str, dict[int, int]]


def merge_data(base: BaseModel, first: BaseModel, second: BaseModel) -> BaseModel:
    """Raises ValueError when the two sides contradict each other."""
    if not _closed_months(base) == _closed_months(first) == _closed_months(second):
        raise ValueError("one device closed a month")

    merged = {}
    new_ids: NewIds = {}
    for table in TABLES:  # each table comes after the ones its rows refer to
        old, ours, theirs = (_rows(side, table) for side in (base, first, second))
        theirs = {row_id: _with_new_ids(row, table, new_ids) for row_id, row in theirs.items()}

        kept = {
            row_id: _changed_row(table, row, ours.get(row_id), theirs.get(row_id))
            for row_id, row in old.items()
        }
        ours_added = _added(ours, old)
        theirs_added, new_ids[table.name] = _renumber(
            table, _added(theirs, old), ours_added, max([0, *old, *ours, *theirs])
        )
        rows = {row_id: row for row_id, row in kept.items() if row} | ours_added | theirs_added
        merged[table.name] = [rows[row_id].model_dump() for row_id in sorted(rows)]
    return DataFile.model_validate(merged)


def content(row: BaseModel) -> dict[str, object]:
    """What was entered, without the parts each device fills in by itself."""
    return row.model_dump(exclude=OWN_FIELDS)


def _rows(data: BaseModel, table: Table) -> Rows:
    return {row.id: row for row in getattr(data, table.name)}


def _added(rows: Rows, old: Rows) -> Rows:
    return {row_id: row for row_id, row in rows.items() if row_id not in old}


def _changed_row(
    table: Table, old: BaseModel, ours: BaseModel | None, theirs: BaseModel | None
) -> BaseModel | None:
    """The row as the device that changed it left it. None means deleted."""
    before, our_content, their_content = (row and content(row) for row in (old, ours, theirs))
    if their_content in (before, our_content):
        return ours
    if our_content == before:
        return theirs
    name = getattr(old, "name", f"number {old.id}")
    raise ValueError(f"both changed {name} in {table.name.replace('_', ' ')}")


def _renumber(
    table: Table, theirs: Rows, ours: Rows, highest_id: int
) -> tuple[Rows, dict[int, int]]:
    """Both devices gave their new rows the same ids, so the second one's get fresh ids."""
    rows: Rows = {}
    new_ids = {}
    for row_id, row in theirs.items():
        same = [ours_id for ours_id, our_row in ours.items() if content(our_row) == content(row)]
        if same and table.name not in ENTRIES:
            new_ids[row_id] = same[0]
            continue
        highest_id += 1
        new_ids[row_id] = highest_id
        rows[highest_id] = row.model_copy(update={"id": highest_id})
    return rows, new_ids


def _with_new_ids(row: BaseModel, table: Table, new_ids: NewIds) -> BaseModel:
    """Point the row at the renumbered rows it refers to."""
    targets = {key.parent.name: key.column.table.name for key in table.foreign_keys}
    if table is PlanLine.__table__:  # a line can refer to one of three tables
        targets["target_id"] = TARGET_MODELS[row.target_type].__tablename__
    changes = {}
    for column, target in targets.items():
        old_id = getattr(row, column)
        changes[column] = new_ids.get(target, {}).get(old_id, old_id)
    return row.model_copy(update=changes)


def _closed_months(data: BaseModel) -> set[str]:
    return {plan.month for plan in data.allocation_plans if plan.status == PlanStatus.closed}
