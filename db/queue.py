"""Local operator queue. Only synthetic local tickets can be updated."""
import argparse
from db.migrate import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["list", "start", "resolve"])
    parser.add_argument("reference", nargs="?")
    args = parser.parse_args()
    if (args.action == "list") != (args.reference is None):
        parser.error("Use list alone, or start/resolve with the local reference.")
    with connect("migrator", "MIGRATION_PASSWORD") as db:
        if args.action == "list":
            for row in db.execute("""SELECT reference, actor, topic, progress, coalesce(updated,changed)
                    FROM mock_ticket JOIN ticket_intent USING(operation)
                    WHERE progress <> 'resolved' ORDER BY changed"""):
                print(*row)
            return
        before, after = ("open", "working") if args.action == "start" else ("working", "resolved")
        if not db.execute("""UPDATE mock_ticket SET progress=%s,updated=clock_timestamp()
                WHERE reference=%s AND progress=%s""", (after, args.reference, before)).rowcount:
            parser.error(f"Expected a local ticket in state {before}. Check the queue.")
        print(args.reference, after)


if __name__ == "__main__":
    main()
