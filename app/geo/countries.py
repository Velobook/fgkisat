"""Coarse geographic envelopes used to flag coordinates that need checking."""

COUNTRY_BOUNDS = {
    "FI": ((59.3, 70.2, 19.0, 31.7),),
    "EE": ((57.4, 59.8, 21.7, 28.3),),
    "LV": ((55.5, 58.2, 20.8, 28.3),),
    "LT": ((53.8, 56.6, 20.8, 27.0),),
    "FR": (
        (41.2, 51.2, -5.3, 9.7),  # metropolitan France and Corsica
        (15.8, 16.6, -61.9, -61.0),  # Guadeloupe
        (14.3, 14.9, -61.3, -60.7),  # Martinique
        (2.0, 5.9, -54.7, -51.5),  # French Guiana
        (-21.5, -20.8, 55.1, 55.9),  # Réunion
        (-13.1, -12.5, 44.9, 45.4),  # Mayotte
    ),
}


def in_country_bounds(country: str, lat: float, lng: float) -> bool:
    """Check a coarse envelope; a match does not prove a point is in the country."""
    return any(south <= lat <= north and west <= lng <= east
               for south, north, west, east in COUNTRY_BOUNDS[country])
