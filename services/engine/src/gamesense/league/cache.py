"""On-disk cache of finished matches. A match never changes once it has ended.

    ~/.gamesense/league/matches/NA1_1234567890.json            # Match-V5 match
    ~/.gamesense/league/matches/NA1_1234567890.timeline.json   # its timeline
    ~/.gamesense/league/accounts.json                          # Riot ID -> PUUID

Only the player's own matches are fetched. Files hold what Riot returns; reviews
show other players by champion only, never by name.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..coaching.feedback import default_data_dir

_SAFE_ID = re.compile(r"^[A-Za-z0-9_]+$")


def default_league_dir() -> Path:
    return default_data_dir() / "league"


class MatchCache:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or default_league_dir()
        self.matches = self.root / "matches"

    def _path(self, match_id: str, suffix: str) -> Path:
        if not _SAFE_ID.match(match_id):
            raise ValueError(f"bad match id {match_id!r}")
        return self.matches / f"{match_id}{suffix}.json"

    def _read(self, path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        try:
            data: dict[str, Any] = json.loads(path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return data

    def _write(self, path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, separators=(",", ":")), "utf-8")
        tmp.replace(path)

    def get_match(self, match_id: str) -> dict[str, Any] | None:
        return self._read(self._path(match_id, ""))

    def get_timeline(self, match_id: str) -> dict[str, Any] | None:
        return self._read(self._path(match_id, ".timeline"))

    def put_match(self, match_id: str, data: dict[str, Any]) -> None:
        self._write(self._path(match_id, ""), data)

    def put_timeline(self, match_id: str, data: dict[str, Any]) -> None:
        self._write(self._path(match_id, ".timeline"), data)

    def match_ids(self) -> list[str]:
        """Cached match ids, newest first (by game start time)."""
        if not self.matches.is_dir():
            return []
        found: list[tuple[int, str]] = []
        for path in self.matches.glob("*.json"):
            if path.name.endswith(".timeline.json"):
                continue
            match = self._read(path)
            if match is None:
                continue
            start = int(match.get("info", {}).get("gameStartTimestamp", 0) or 0)
            found.append((start, path.stem))
        return [mid for _, mid in sorted(found, reverse=True)]

    def get_puuid(self, riot_id: str) -> str | None:
        accounts = self._read(self.root / "accounts.json") or {}
        value = accounts.get(riot_id.lower())
        return value if isinstance(value, str) else None

    def put_puuid(self, riot_id: str, puuid: str) -> None:
        path = self.root / "accounts.json"
        accounts = self._read(path) or {}
        accounts[riot_id.lower()] = puuid
        self._write(path, accounts)
