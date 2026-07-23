"""Mode-level constants. Single source of truth — see docs/rule.md §3, §5."""

# cost_rp / comfort_level / accessibility_level per mode (prompt §3, Kategori 3)
MODE_ATTRIBUTES = {
    "LRT": {"cost_rp": 3000, "comfort_level": 4.5, "accessibility_level": 4.5},
    "Angkot": {"cost_rp": 5000, "comfort_level": 2.5, "accessibility_level": 2.8},
    "BRT": {"cost_rp": 4000, "comfort_level": 4.0, "accessibility_level": 4.0},
    "Walking": {"cost_rp": 0, "comfort_level": 3.0, "accessibility_level": 3.0},
}

# route-name prefix -> mode (docs/rule.md §2)
ROUTE_PREFIX_TO_MODE = {
    "Feeder Koridor": "Angkot",
    "Teman Bus Koridor": "BRT",
    "LRT Sumsel": "LRT",
}

# transfer-edge generation (docs/rule.md §4)
TRANSFER_RADIUS_METERS = 400
WALKING_SPEED_KMH = 5.0

# Kendaraan Pribadi (private car) MNL alternative — not in the transit
# network at all. Speed is a PoC assumption (user-approved: 25 km/h).
# Cost is deliberately omitted (0) rather than guessed — see docs/rule.md §5.
KENDARAAN_PRIBADI_SPEED_KMH = 25
KENDARAAN_PRIBADI_COMFORT = 4.5
KENDARAAN_PRIBADI_ACCESSIBILITY = 5.0
