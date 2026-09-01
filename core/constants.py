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

# access/egress edge generation (docs/rule.md §4) — larger than
# TRANSFER_RADIUS_METERS because a trip's real start/end point tolerates more
# walking than a random mid-trip transfer.
# ponytail: flat radius, calibrate per-area if 800m proves unrealistic somewhere
ACCESS_EGRESS_RADIUS_METERS = 800

# Kendaraan Pribadi (private car) MNL alternative — not in the transit
# network at all. Speed is a PoC assumption (user-approved: 25 km/h).
# Cost estimated via GoRide (ride-hailing) Zona I tariff — lower bound of
# the published range, not a fabricated number — see docs/rule.md §5.
KENDARAAN_PRIBADI_SPEED_KMH = 25
KENDARAAN_PRIBADI_COMFORT = 4.5
KENDARAAN_PRIBADI_ACCESSIBILITY = 5.0
KENDARAAN_PRIBADI_BASE_FARE_RP = 8000
KENDARAAN_PRIBADI_BASE_DISTANCE_KM = 4
KENDARAAN_PRIBADI_PER_KM_RP = 2000
