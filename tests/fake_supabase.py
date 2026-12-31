"""En minimal Supabase-klient i minnet, för offline-tester.

Stöder bara de anrop som `app/db/repository.py` gör.
"""
from copy import deepcopy
from types import SimpleNamespace


class FakeSupabase:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict]] = {
            "companies": [],
            "documents": [],
            "chunks": [],
            "company_summaries": [],
        }
        self.fail_on: set[tuple[str, str]] = set()  # t.ex. {("chunks", "insert")}
        self._next_id = 0

    def table(self, name: str) -> "_Query":
        return _Query(self, name)

    def add(self, table: str, **row: object) -> dict:
        """Lägger in en rad direkt, som databasen skulle ha gjort."""
        self._next_id += 1
        stored = {"id": f"{table}-{self._next_id}", "created_at": f"{self._next_id:06}", **row}
        self.tables[table].append(stored)
        return stored


class _Query:
    def __init__(self, db: FakeSupabase, table: str) -> None:
        self._db = db
        self._table = table
        self._action = "select"
        self._columns = "*"
        self._payload: list[dict] = []
        self._on_conflict: str | None = None
        self._filters: list[tuple[str, object]] = []
        self._allowed: list[tuple[str, list]] = []
        self._orders: list[tuple[str, bool]] = []
        self._limit: int | None = None

    def select(self, columns: str) -> "_Query":
        self._columns = columns
        return self

    def insert(self, rows: dict | list[dict]) -> "_Query":
        self._action = "insert"
        self._payload = rows if isinstance(rows, list) else [rows]
        return self

    def upsert(self, row: dict, on_conflict: str) -> "_Query":
        self._action, self._payload, self._on_conflict = "upsert", [row], on_conflict
        return self

    def delete(self) -> "_Query":
        self._action = "delete"
        return self

    def eq(self, column: str, value: object) -> "_Query":
        self._filters.append((column, value))
        return self

    def in_(self, column: str, values: list) -> "_Query":
        self._allowed.append((column, values))
        return self

    def limit(self, count: int) -> "_Query":
        self._limit = count
        return self

    def order(self, column: str, desc: bool = False, nullsfirst: bool | None = None) -> "_Query":
        self._orders.append((column, desc))
        return self

    def execute(self) -> SimpleNamespace:
        if (self._table, self._action) in self._db.fail_on:
            raise ConnectionError(f"{self._action} mot {self._table} misslyckades")
        return SimpleNamespace(data=deepcopy(getattr(self, f"_{self._action}")()))

    def _matching(self) -> list[dict]:
        return [
            row
            for row in self._db.tables[self._table]
            if all(row.get(column) == value for column, value in self._filters)
            and all(row.get(column) in values for column, values in self._allowed)
        ]

    def _select(self) -> list[dict]:
        rows = self._matching()
        for column, desc in reversed(self._orders):
            present = [row for row in rows if row.get(column) is not None]
            missing = [row for row in rows if row.get(column) is None]
            rows = sorted(present, key=lambda row: row[column], reverse=desc) + missing
        rows = rows[: self._limit]
        if self._columns == "*":
            return rows
        columns = [column.strip() for column in self._columns.split(",")]
        return [{column: row.get(column) for column in columns} for row in rows]

    def _insert(self) -> list[dict]:
        return [self._db.add(self._table, **row) for row in self._payload]

    def _upsert(self) -> list[dict]:
        row = self._payload[0]
        for existing in self._db.tables[self._table]:
            if existing[self._on_conflict] == row[self._on_conflict]:
                existing.update(row)
                return [existing]
        return self._insert()

    def _delete(self) -> list[dict]:
        removed = self._matching()
        self._db.tables[self._table] = [
            row for row in self._db.tables[self._table] if row not in removed
        ]
        return removed
