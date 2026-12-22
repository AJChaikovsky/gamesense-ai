"""League of Legends: post-game match reviews and pre-game matchup prep.

Riot's developer policy rules out live advice for League (apps that dictate player
decisions or reveal session information the player didn't have), so League gets no
live tips. Instead GameSense reviews finished matches from the player's own history
(Match-V5) and prepares static matchup notes before a game. Findings are phrased as
options to consider, never as orders. See docs/league.md.
"""

from .review import Finding, MatchReview, review_match
from .riot import RiotClient, RiotError

__all__ = ["Finding", "MatchReview", "RiotClient", "RiotError", "review_match"]
