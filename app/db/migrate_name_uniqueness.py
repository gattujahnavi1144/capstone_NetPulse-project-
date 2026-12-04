import argparse
import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Connection, Engine
from sqlalchemy.schema import CreateIndex

from app.db.models import DEVICE_NAME_INDEX


class NameConflictsError(Exception):
    def __init__(self, conflicts: dict[str, list[str]]) -> None:
        super().__init__("Existing device names conflict; no migration was applied")
        self.conflicts = conflicts


# Read device IDs and names, grouping them with the same strip().casefold() rule
# used by the backend and database index. Return only groups with multiple records,
# so an operator can identify conflicts. This check never modifies existing data.
def find_name_conflicts(connection: Connection) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for device_id, name in connection.exec_driver_sql(
        "SELECT device_id, name FROM devices"
    ):
        groups.setdefault(name.strip().casefold(), []).append(device_id)
    return {
        name: device_ids for name, device_ids in groups.items() if len(device_ids) > 1
    }


# Acquire a SQLite write reservation before rechecking existing names, preventing
# another writer from introducing a conflict between the check and index creation.
# Raise NameConflictsError if duplicates exist, leaving records and schema unchanged.
# Otherwise add the index and commit; IF NOT EXISTS makes repeat application safe
# for an index previously installed by this migration. No records are rewritten.
def migrate_name_uniqueness(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        conflicts = find_name_conflicts(connection)
        if conflicts:
            raise NameConflictsError(conflicts)
        connection.execute(CreateIndex(DEVICE_NAME_INDEX, if_not_exists=True))
        connection.commit()


# CLI entry point: require an existing database path, then inspect it read-only.
# Report conflicting normalized names and IDs with exit code 2; never fix them silently.
# Without --apply, a clean check exits 0 without changing the database.
# With --apply, recheck under a write reservation before creating the unique index;
# data-owner review and a backup should precede applying this schema migration.
def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check or apply normalized device-name uniqueness"
    )
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument(
        "--apply", action="store_true", help="Apply only if no conflicting names exist"
    )
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error("The database must be an existing SQLite file")

    read_engine = create_engine(
        URL.create(
            "sqlite+pysqlite",
            database=args.database.resolve().as_uri(),
            query={"mode": "ro", "uri": "true"},
        )
    )
    try:
        with read_engine.connect() as connection:
            conflicts = find_name_conflicts(connection)
    finally:
        read_engine.dispose()
    if conflicts:
        print(
            json.dumps({"conflicts": conflicts, "migration_applied": False}, indent=2)
        )
        return 2
    if not args.apply:
        print("No conflicts found. No changes made; use --apply after taking a backup.")
        return 0

    write_engine = create_engine(
        URL.create("sqlite+pysqlite", database=str(args.database.resolve()))
    )
    try:
        try:
            migrate_name_uniqueness(write_engine)
        except NameConflictsError as error:
            print(
                json.dumps(
                    {"conflicts": error.conflicts, "migration_applied": False}, indent=2
                )
            )
            return 2
    finally:
        write_engine.dispose()
    print("Normalized device-name uniqueness is installed. No records were changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
