"""A synthetic Match-V5 match and timeline for demos and tests (no API key needed).

    uv run gamesense-league sample --out /tmp/lol
    uv run gamesense-league review-file /tmp/lol/sample_match.json \
        --timeline /tmp/lol/sample_timeline.json

The shapes follow Riot's Match-V5 schema, but the game itself is made up: Ahri mid
into Zed on blue side. ``rough=True`` (default) gives a game with clear mistakes
(early ganks, a lost lane, a death before Dragon, no control wards); ``rough=False``
gives a clean, well-farmed win.
"""

from __future__ import annotations

from typing import Any

ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
BLUE = ("Garen", "Vi", "Ahri", "Jinx", "Lulu")
RED = ("Darius", "LeeSin", "Zed", "Caitlyn", "Thresh")
# Rough home positions per role (blue side; red is mirrored).
HOME = {"TOP": (2000, 12000), "JUNGLE": (4000, 7000), "MIDDLE": (7000, 7000),
        "BOTTOM": (12000, 2000), "UTILITY": (12300, 2300)}  # fmt: skip
ME = 3  # participantId of the reviewed player (Ahri)
OPP = 8  # Zed
ENEMY_JG = 7  # Lee Sin


def sample_puuid(pid: int) -> str:
    return f"sample-puuid-{pid:02d}"


def make_sample_match(*, rough: bool = True) -> tuple[dict[str, Any], dict[str, Any], str]:
    duration = 1880 if rough else 1710  # seconds
    minutes = duration // 60
    start_ms = 1_766_000_000_000 if rough else 1_765_900_000_000
    match_id = "NA1_5000000001" if rough else "NA1_5000000002"

    # (kills, deaths, assists, cs, gold, vision, control wards, damage) per participant
    if rough:
        stats = {
            1: (5, 4, 4, 180, 11000, 15, 1, 18000), 2: (3, 5, 9, 150, 10000, 30, 3, 12000),
            3: (4, 4, 5, 200, 10500, 18, 0, 24000), 4: (9, 5, 6, 230, 13000, 14, 1, 21000),
            5: (4, 6, 12, 30, 7500, 60, 6, 2000),
            6: (6, 5, 6, 190, 12000, 16, 1, 20000), 7: (7, 4, 12, 160, 11500, 35, 4, 14000),
            8: (9, 3, 7, 240, 13500, 20, 2, 27000), 9: (6, 5, 10, 250, 13500, 15, 1, 25000),
            10: (2, 7, 16, 35, 8500, 70, 8, 5000),
        }  # fmt: skip
    else:
        stats = {
            1: (4, 3, 8, 170, 10500, 15, 1, 15000), 2: (6, 3, 14, 160, 11000, 32, 4, 14000),
            3: (9, 1, 12, 245, 14000, 34, 4, 33000), 4: (8, 2, 10, 240, 13500, 16, 2, 30000),
            5: (1, 3, 20, 25, 8000, 75, 9, 6000),
            6: (3, 6, 2, 160, 9500, 12, 1, 16000), 7: (2, 6, 5, 140, 8800, 25, 2, 9000),
            8: (3, 7, 3, 190, 10000, 14, 1, 17000), 9: (3, 5, 4, 210, 10500, 12, 1, 18000),
            10: (1, 4, 6, 25, 6500, 50, 5, 3000),
        }  # fmt: skip

    participants = []
    for pid in range(1, 11):
        team = 100 if pid <= 5 else 200
        role = ROLES[(pid - 1) % 5]
        champ = (BLUE if team == 100 else RED)[(pid - 1) % 5]
        k, d, a, cs, gold, vision, cw, dmg = stats[pid]
        participants.append(
            {
                "participantId": pid,
                "puuid": sample_puuid(pid),
                "teamId": team,
                "teamPosition": role,
                "individualPosition": role,
                "championName": champ,
                "kills": k,
                "deaths": d,
                "assists": a,
                "totalMinionsKilled": cs - 10 if role != "JUNGLE" else 20,
                "neutralMinionsKilled": 10 if role != "JUNGLE" else cs - 20,
                "goldEarned": gold,
                "visionScore": vision,
                "wardsPlaced": vision // 2,
                "visionWardsBoughtInGame": cw,
                "totalDamageDealtToChampions": dmg,
                "win": (team == 100) != rough,
                "gameEndedInEarlySurrender": False,
            }
        )
    match = {
        "metadata": {
            "dataVersion": "2",
            "matchId": match_id,
            "participants": [sample_puuid(p) for p in range(1, 11)],
        },
        "info": {
            "gameCreation": start_ms - 30_000,
            "gameStartTimestamp": start_ms,
            "gameEndTimestamp": start_ms + duration * 1000,
            "gameDuration": duration,
            "gameMode": "CLASSIC",
            "gameVersion": "16.24.712.3456",
            "mapId": 11,
            "queueId": 420,
            "participants": participants,
            "teams": [
                {"teamId": 100, "win": not rough},
                {"teamId": 200, "win": rough},
            ],
        },
    }

    # Per-minute growth rates: (cs, gold, xp). The reviewed player's lane depends on `rough`.
    rates = {pid: (7.0, 400, 450) for pid in range(1, 11)}
    for pid in (5, 10):
        rates[pid] = (1.0, 300, 330)
    if rough:
        rates[ME], rates[OPP] = (6.2, 360, 430), (7.5, 440, 500)
    else:
        rates[ME], rates[OPP] = (8.4, 470, 520), (6.8, 390, 450)

    def pos(pid: int) -> dict[str, int]:
        x, y = HOME[ROLES[(pid - 1) % 5]]
        return {"x": x, "y": y} if pid <= 5 else {"x": 14820 - x, "y": 14820 - y}

    frames: list[dict[str, Any]] = []
    for m in range(minutes + 2):
        t = min(m * 60_000, duration * 1000)
        pframes = {}
        for pid in range(1, 11):
            cs_rate, gold_rate, xp_rate = rates[pid]
            jungle = ROLES[(pid - 1) % 5] == "JUNGLE"
            cs = int(cs_rate * max(m - 1.5, 0))
            pframes[str(pid)] = {
                "participantId": pid,
                "position": pos(pid),
                "totalGold": 500 + gold_rate * m,
                "xp": xp_rate * m,
                "level": min(18, 1 + m // 2),
                "minionsKilled": 0 if jungle else cs,
                "jungleMinionsKilled": cs if jungle else 0,
            }
        frames.append({"timestamp": t, "participantFrames": pframes, "events": []})

    def add(event: dict[str, Any]) -> None:
        index = min(int(event["timestamp"] // 60_000) + 1, len(frames) - 1)
        frames[index]["events"].append(event)

    def kill(ts: float, killer: int, victim: int, assists: list[int], x: int, y: int) -> None:
        add({"type": "CHAMPION_KILL", "timestamp": int(ts * 1000), "killerId": killer,
             "victimId": victim, "assistingParticipantIds": assists,
             "position": {"x": x, "y": y}})  # fmt: skip

    if rough:
        kill(370, OPP, ME, [ENEMY_JG], 6900, 7300)  # 6:10, ganked mid
        kill(700, OPP, ME, [], 7200, 7100)  # 11:40, solo killed
        kill(1350, 6, ME, [], 5000, 12100)  # 22:30, alone in the enemy top jungle
        kill(1565, 9, ME, [10], 9800, 4400)  # 26:05, then the enemy takes Dragon
        add({"type": "ELITE_MONSTER_KILL", "timestamp": 1_610_000, "killerId": 7,
             "killerTeamId": 200, "monsterType": "DRAGON", "monsterSubType": "FIRE_DRAGON",
             "position": {"x": 9866, "y": 4414}})  # fmt: skip
        kill(900, ME, OPP, [2], 7400, 7400)
    else:
        kill(1620, 9, ME, [10], 6000, 6500)  # 27:00, the only death
        kill(480, ME, OPP, [2], 7600, 7600)
        add({"type": "ELITE_MONSTER_KILL", "timestamp": 1_200_000, "killerId": 2,
             "killerTeamId": 100, "monsterType": "BARON_NASHOR",
             "position": {"x": 5007, "y": 10471}})  # fmt: skip

    timeline = {
        "metadata": {"dataVersion": "2", "matchId": match_id,
                     "participants": [sample_puuid(p) for p in range(1, 11)]},
        "info": {
            "frameInterval": 60_000,
            "frames": frames,
            "participants": [{"participantId": p, "puuid": sample_puuid(p)} for p in range(1, 11)],
        },
    }  # fmt: skip
    return match, timeline, sample_puuid(ME)
