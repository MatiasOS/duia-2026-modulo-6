"""Prepared inputs in the terminal, without the API or the page.

    python -m src.demo                 # every scenario
    python -m src.demo success problem # some of them (ids in src/api/scenarios.py)
    python -m src.demo --chat          # type your own messages

It drives the same ``OutfitAssistant`` the API serves.
"""
from __future__ import annotations

import argparse
import sys

from src.agent import OutfitAssistant
from src.api.scenarios import SCENARIOS


def show(turn) -> None:
    print(f"\n  [{turn.decision}] ({turn.total_duration_ms:.0f} ms)")
    for line in turn.response.splitlines():
        print(f"  {line}")
    if turn.citations:
        print(f"  citations: {', '.join(turn.citations)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the prepared conversations in the terminal.")
    parser.add_argument("scenarios", nargs="*", help="scenario ids (default: all)")
    parser.add_argument("--chat", action="store_true", help="interactive conversation")
    parser.add_argument("--user", default="U-2041", help="user id for --chat (empty for a new user)")
    args = parser.parse_args(argv)

    assistant = OutfitAssistant()
    print(f"assistant: {assistant.describe()}")

    if args.chat:
        state = assistant.new_state(args.user or None)
        print("Escribí tu pedido (línea vacía para salir).")
        for message in iter(lambda: input("\nvos> ").strip(), ""):
            state, turn = assistant.run_turn(state, message)
            show(turn)
        return 0

    chosen = [s for s in SCENARIOS if not args.scenarios or s["id"] in args.scenarios]
    if not chosen:
        print(f"unknown scenario; ids: {[s['id'] for s in SCENARIOS]}", file=sys.stderr)
        return 1
    for scenario in chosen:
        print("\n" + "=" * 78 + f"\n{scenario['title']}  (user: {scenario['user_id'] or 'new'})\n" + "=" * 78)
        state = assistant.new_state(scenario["user_id"])
        for message in scenario["messages"]:
            print(f"\n> {message}")
            state, turn = assistant.run_turn(state, message)
            show(turn)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
