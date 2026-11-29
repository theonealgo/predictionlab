"""Kalshi NBA ticker codes → city / ESPN-ish abbrev."""

# Codes as they appear after the date in KXNBAGAME-26NOV28PHIHOU-{CODE}
TEAMS = {
    "ATL": {"name": "Atlanta", "abbr": "ATL"},
    "BOS": {"name": "Boston", "abbr": "BOS"},
    "BKN": {"name": "Brooklyn", "abbr": "BKN"},
    "CHA": {"name": "Charlotte", "abbr": "CHA"},
    "CHI": {"name": "Chicago", "abbr": "CHI"},
    "CLE": {"name": "Cleveland", "abbr": "CLE"},
    "DAL": {"name": "Dallas", "abbr": "DAL"},
    "DEN": {"name": "Denver", "abbr": "DEN"},
    "DET": {"name": "Detroit", "abbr": "DET"},
    "GSW": {"name": "Golden State", "abbr": "GS"},
    "HOU": {"name": "Houston", "abbr": "HOU"},
    "IND": {"name": "Indiana", "abbr": "IND"},
    "LAC": {"name": "Los Angeles C", "abbr": "LAC"},
    "LAL": {"name": "Los Angeles L", "abbr": "LAL"},
    "MEM": {"name": "Memphis", "abbr": "MEM"},
    "MIA": {"name": "Miami", "abbr": "MIA"},
    "MIL": {"name": "Milwaukee", "abbr": "MIL"},
    "MIN": {"name": "Minnesota", "abbr": "MIN"},
    "NOP": {"name": "New Orleans", "abbr": "NO"},
    "NYK": {"name": "New York", "abbr": "NY"},
    "OKC": {"name": "Oklahoma City", "abbr": "OKC"},
    "ORL": {"name": "Orlando", "abbr": "ORL"},
    "PHI": {"name": "Philadelphia", "abbr": "PHI"},
    "PHX": {"name": "Phoenix", "abbr": "PHX"},
    "POR": {"name": "Portland", "abbr": "POR"},
    "SAC": {"name": "Sacramento", "abbr": "SAC"},
    "SAS": {"name": "San Antonio", "abbr": "SA"},
    "TOR": {"name": "Toronto", "abbr": "TOR"},
    "UTA": {"name": "Utah", "abbr": "UTAH"},
    "WAS": {"name": "Washington", "abbr": "WSH"},
}


def label(code: str) -> str:
    row = TEAMS.get(code.upper())
    return row["name"] if row else code
