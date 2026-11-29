"""Kalshi NHL ticker codes → city / nicknames for card matching."""

# Codes as they appear on KXNHLGAME-… tickers (and common PL / ESPN forms).
TEAMS = {
    "ANA": {"name": "Anaheim", "abbr": "ANA", "nick": "Ducks"},
    "BOS": {"name": "Boston", "abbr": "BOS", "nick": "Bruins"},
    "BUF": {"name": "Buffalo", "abbr": "BUF", "nick": "Sabres"},
    "CAR": {"name": "Carolina", "abbr": "CAR", "nick": "Hurricanes"},
    "CBJ": {"name": "Columbus", "abbr": "CBJ", "nick": "Jackets"},
    "CGY": {"name": "Calgary", "abbr": "CGY", "nick": "Flames"},
    "CHI": {"name": "Chicago", "abbr": "CHI", "nick": "Blackhawks"},
    "COL": {"name": "Colorado", "abbr": "COL", "nick": "Avalanche"},
    "DAL": {"name": "Dallas", "abbr": "DAL", "nick": "Stars"},
    "DET": {"name": "Detroit", "abbr": "DET", "nick": "Red Wings"},
    "EDM": {"name": "Edmonton", "abbr": "EDM", "nick": "Oilers"},
    "FLA": {"name": "Florida", "abbr": "FLA", "nick": "Panthers"},
    "LA": {"name": "Los Angeles", "abbr": "LA", "nick": "Kings"},
    "LAK": {"name": "Los Angeles", "abbr": "LAK", "nick": "Kings"},
    "MIN": {"name": "Minnesota", "abbr": "MIN", "nick": "Wild"},
    "MTL": {"name": "Montreal", "abbr": "MTL", "nick": "Canadiens"},
    "NJ": {"name": "New Jersey", "abbr": "NJ", "nick": "Devils"},
    "NJD": {"name": "New Jersey", "abbr": "NJD", "nick": "Devils"},
    "NSH": {"name": "Nashville", "abbr": "NSH", "nick": "Predators"},
    "NYI": {"name": "New York I", "abbr": "NYI", "nick": "Islanders"},
    "NYR": {"name": "New York R", "abbr": "NYR", "nick": "Rangers"},
    "OTT": {"name": "Ottawa", "abbr": "OTT", "nick": "Senators"},
    "PHI": {"name": "Philadelphia", "abbr": "PHI", "nick": "Flyers"},
    "PIT": {"name": "Pittsburgh", "abbr": "PIT", "nick": "Penguins"},
    "SEA": {"name": "Seattle", "abbr": "SEA", "nick": "Kraken"},
    "SJ": {"name": "San Jose", "abbr": "SJ", "nick": "Sharks"},
    "SJS": {"name": "San Jose", "abbr": "SJS", "nick": "Sharks"},
    "STL": {"name": "St Louis", "abbr": "STL", "nick": "Blues"},
    "TB": {"name": "Tampa Bay", "abbr": "TB", "nick": "Lightning"},
    "TBL": {"name": "Tampa Bay", "abbr": "TBL", "nick": "Lightning"},
    "TOR": {"name": "Toronto", "abbr": "TOR", "nick": "Leafs"},
    "UT": {"name": "Utah", "abbr": "UT", "nick": "Mammoth"},
    "UTA": {"name": "Utah", "abbr": "UTA", "nick": "Mammoth"},
    "VAN": {"name": "Vancouver", "abbr": "VAN", "nick": "Canucks"},
    "VG": {"name": "Vegas", "abbr": "VG", "nick": "Knights"},
    "VGK": {"name": "Vegas", "abbr": "VGK", "nick": "Golden Knights"},
    "WPG": {"name": "Winnipeg", "abbr": "WPG", "nick": "Jets"},
    "WSH": {"name": "Washington", "abbr": "WSH", "nick": "Capitals"},
}

# Extra tokens that should resolve to a code (beyond name/abbr/nick).
_EXTRA = {
    "ANA": {"DUCKS", "ANAHEIMDUCKS"},
    "BOS": {"BRUINS", "BOSTONBRUINS"},
    "BUF": {"SABRES", "BUFFALOSABRES"},
    "CAR": {"HURRICANES", "CANES", "CAROLINAHURRICANES"},
    "CBJ": {"BLUEJACKETS", "JACKETS", "COLUMBUS", "COLUMBUSBLUEJACKETS"},
    "CGY": {"FLAMES", "CALGARYFLAMES"},
    "CHI": {"BLACKHAWKS", "HAWKS", "CHICAGOBLACKHAWKS"},
    "COL": {"AVALANCHE", "AVS", "COLORADOAVALANCHE"},
    "DAL": {"STARS", "DALLASSTARS"},
    "DET": {"REDWINGS", "WINGS", "DETROITREDWINGS"},
    "EDM": {"OILERS", "EDMONTONOILERS"},
    "FLA": {"PANTHERS", "FLORIDAPANTHERS"},
    "LA": {"KINGS", "LAKINGS", "LOSANGELESKINGS", "LAK"},
    "LAK": {"KINGS", "LAKINGS", "LOSANGELESKINGS", "LA"},
    "MIN": {"WILD", "MINNESOTAWILD"},
    "MTL": {"CANADIENS", "HABS", "MONTREALCANADIENS", "MONTRÉAL"},
    "NJ": {"DEVILS", "NEWJERSEY", "NEWJERSEYDEVILS", "NJD"},
    "NJD": {"DEVILS", "NEWJERSEY", "NEWJERSEYDEVILS", "NJ"},
    "NSH": {"PREDATORS", "PREDS", "NASHVILLEPREDATORS"},
    "NYI": {"ISLANDERS", "NYISLANDERS", "NEWYORKISLANDERS"},
    "NYR": {"RANGERS", "NYRANGERS", "NEWYORKRANGERS"},
    "OTT": {"SENATORS", "SENS", "OTTAWASENATORS"},
    "PHI": {"FLYERS", "PHILADELPHIAFLYERS"},
    "PIT": {"PENGUINS", "PENS", "PITTSBURGHPENGUINS"},
    "SEA": {"KRAKEN", "SEATTLEKRAKEN"},
    "SJ": {"SHARKS", "SANJOSE", "SANJOSESHARKS", "SJS"},
    "SJS": {"SHARKS", "SANJOSE", "SANJOSESHARKS", "SJ"},
    "STL": {"BLUES", "STLOUIS", "STLOUISBLUES", "SAINTLOUIS"},
    "TB": {"LIGHTNING", "BOLTS", "TAMPABAY", "TAMPABAYLIGHTNING", "TBL"},
    "TBL": {"LIGHTNING", "BOLTS", "TAMPABAY", "TAMPABAYLIGHTNING", "TB"},
    "TOR": {"LEAFS", "MAPLELEAFS", "TORONTOMAPLELEAFS"},
    "UT": {"MAMMOTH", "UTAHMAMMOTH", "UTA"},
    "UTA": {"MAMMOTH", "UTAHMAMMOTH", "UT"},
    "VAN": {"CANUCKS", "VANCOUVERCANUCKS"},
    "VG": {"KNIGHTS", "GOLDENKNIGHTS", "VEGAS", "VEGASGOLDENKNIGHTS", "VGK"},
    "VGK": {"KNIGHTS", "GOLDENKNIGHTS", "VEGAS", "VEGASGOLDENKNIGHTS", "VG"},
    "WPG": {"JETS", "WINNIPEGJETS"},
    "WSH": {"CAPITALS", "CAPS", "WASHINGTONCAPITALS", "WAS"},
}


def label(code: str) -> str:
    row = TEAMS.get((code or "").upper())
    return row["name"] if row else code


def aliases(code: str) -> set[str]:
    code = (code or "").upper()
    row = TEAMS.get(code) or {}
    out = {
        code,
        (row.get("abbr") or "").upper(),
        (row.get("name") or "").upper().replace(" ", ""),
        (row.get("nick") or "").upper().replace(" ", ""),
    }
    out |= {x.upper() for x in _EXTRA.get(code, set())}
    # Strip non-alnum for matching helpers that normalize.
    cleaned = set()
    for x in out:
        if not x:
            continue
        cleaned.add("".join(ch for ch in x if ch.isalnum()))
    return {x for x in cleaned if x}
