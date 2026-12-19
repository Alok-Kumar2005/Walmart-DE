"""Terminal chatbot:  python search/cli.py   (or: python -m search.cli)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from search.nl_to_sql import NLSearch


def main() -> None:
    print("Loading schema...")
    engine = NLSearch()
    print("Ask questions about your Walmart data in plain English. Type 'exit' to quit.\n")

    while True:
        q = input("You> ").strip()
        if q.lower() in {"exit", "quit", "q"}:
            break
        if not q:
            continue

        res = engine.ask(q)
        if res.error:
            print(f"\n[error] {res.error}\n")
            continue
        print(f"\nSQL:\n{res.sql}\n")
        print(res.data.head(20).to_string(index=False))
        print(f"\nAnswer: {res.answer}\n")


if __name__ == "__main__":
    main()
