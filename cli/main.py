"""Offline CLI demo — runs 3 representative test queries directly against
data/graph_builder.build(), no DB/Docker needed. Mirrors the original PoC
spec's main.py (prompt §7 "Display Format for Results").

The 3 OD pairs replace the prompt's fictional stop names (Alid/Duyung/...,
not present in the real dataset — see docs/rule.md §1) with real Palembang
stops chosen to match the same 3 patterns, verified against the live graph:
  1. Long distance, multiple transfers
  2. Mixed modes, requires a transfer
  3. Short distance, direct route
"""

from core.integration import Recommendation, TransportIntegrationSystem
from data.graph_builder import build

TEST_QUERIES = [
    ("Feeder_Koridor_3_1", "Teman_Bus_Koridor_2_30", "Long distance, multiple transfers"),
    ("Feeder_Koridor_1_1", "LRT_Sumsel_9", "Mixed modes, requires a transfer"),
    ("Feeder_Koridor_1_1", "Feeder_Koridor_1_2", "Short distance, direct route"),
]


def _bar(probability: float, width: int = 20) -> str:
    filled = round(probability * width)
    return "█" * filled + "░" * (width - filled)


def print_recommendation(rec: Recommendation) -> None:
    print(f"Rekomendasi #{rec.ranking}:")
    print(f"  Waktu Tempuh:         {rec.total_time:.1f} menit")
    print(f"  Biaya:                Rp {rec.total_cost:,.0f}")
    print(f"  Perpindahan Moda:     {rec.transfers} kali")
    print(f"  Moda Rekomendasi:     {rec.recommended_mode}")
    print(f"  Kepercayaan:          {rec.confidence:.1%}")
    print(f"  Skor Keseluruhan:     {rec.score:.3f}")
    print("  Probabilitas Moda:")
    for mode, prob in rec.mode_probabilities.items():
        print(f"    {mode:<18}{prob:6.1%} {_bar(prob)}")
    print()


def main() -> None:
    stops, edges = build()
    stop_by_id = {stop.stop_id: stop for stop in stops}
    system = TransportIntegrationSystem(edges, stop_ids=stop_by_id.keys())

    for origin, destination, label in TEST_QUERIES:
        origin_name = stop_by_id[origin].name
        destination_name = stop_by_id[destination].name

        print("=" * 70)
        print(f"Query ({label}): {origin_name} -> {destination_name}")
        print("=" * 70)

        recommendations = system.get_recommendations(origin, destination, k=3)

        if not recommendations:
            print("Status: ERROR")
            print("No routes available between origin and destination.\n")
            continue

        print("Status: SUCCESS\n")
        for rec in recommendations:
            print_recommendation(rec)


if __name__ == "__main__":
    main()
