"""Champion facts from Riot's Data Dragon (class tags and attack range), cached on disk.

Data Dragon is Riot's free static-data CDN; it needs no API key. The first lookup
downloads ``champion.json`` for the latest patch (about 150 KB) into
``~/.gamesense/league/ddragon/<version>/`` and later lookups read the cached file.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .cache import default_league_dir

DDRAGON = "https://ddragon.leagueoflegends.com"
MELEE_RANGE = 300  # attack range at or below this is melee


@dataclass(frozen=True, slots=True)
class Champion:
    id: str  # Data Dragon id, e.g. "MonkeyKing"
    name: str  # display name, e.g. "Wukong"
    tags: tuple[str, ...]  # Riot classes: Assassin, Fighter, Mage, Marksman, Support, Tank
    attack_range: int
    resource: str

    @property
    def melee(self) -> bool:
        return self.attack_range <= MELEE_RANGE

    @property
    def primary(self) -> str:
        return self.tags[0] if self.tags else "Unknown"


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


class ChampionData:
    def __init__(self, champions: dict[str, Champion], version: str) -> None:
        self.version = version
        self._by_key: dict[str, Champion] = {}
        for c in champions.values():
            self._by_key[_key(c.id)] = c
            self._by_key[_key(c.name)] = c

    def __len__(self) -> int:
        return len({c.id for c in self._by_key.values()})

    def find(self, name: str) -> Champion | None:
        return self._by_key.get(_key(name))

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> ChampionData:
        champs = {
            cid: Champion(
                id=cid,
                name=str(c.get("name", cid)),
                tags=tuple(c.get("tags") or ()),
                attack_range=int((c.get("stats") or {}).get("attackrange", 0) or 0),
                resource=str(c.get("partype", "")),
            )
            for cid, c in (data.get("data") or {}).items()
        }
        return cls(champs, str(data.get("version", "")))

    @classmethod
    def load(
        cls,
        root: Path | None = None,
        *,
        offline: bool = False,
        client: httpx.Client | None = None,
    ) -> ChampionData | None:
        """Latest cached champion data, downloading it first unless ``offline``.

        Returns None when there's no cache and the download fails.
        """
        root = root or default_league_dir() / "ddragon"
        if not offline:
            try:
                return cls._download(root, client or httpx.Client(timeout=5.0))
            except (httpx.HTTPError, ValueError, KeyError):
                pass
        cached = sorted(root.glob("*/champion.json"), key=lambda p: p.stat().st_mtime)
        if not cached:
            return None
        return cls.from_json(json.loads(cached[-1].read_text("utf-8")))

    @classmethod
    def _download(cls, root: Path, client: httpx.Client) -> ChampionData:
        versions = client.get(f"{DDRAGON}/api/versions.json").raise_for_status().json()
        version = str(versions[0])
        path = root / version / "champion.json"
        if not path.is_file():
            url = f"{DDRAGON}/cdn/{version}/data/en_US/champion.json"
            data = client.get(url).raise_for_status().json()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data), "utf-8")
        return cls.from_json(json.loads(path.read_text("utf-8")))
