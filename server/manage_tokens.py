from __future__ import annotations

import argparse

from server.access_tokens import AccessTokenStore, TokenStoreError


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create and revoke BeautyLens server access tokens."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    add_command = commands.add_parser("add", help="create a token")
    add_command.add_argument("--label", required=True)
    revoke_command = commands.add_parser("revoke", help="revoke a token by label")
    revoke_command.add_argument("--label", required=True)
    commands.add_parser("list", help="list token labels only")
    args = parser.parse_args()

    store = AccessTokenStore()
    try:
        if args.command == "add":
            token = store.add(args.label)
            print(f"Access token for {args.label} (shown once):")
            print(token)
            print("Copy it into the app now; the server stores only its hash.")
        elif args.command == "revoke":
            if not store.revoke(args.label):
                print(f"No token labeled {args.label!r} exists.")
                return 1
            print(f"Revoked token {args.label!r}.")
        else:
            labels = store.labels()
            print("\n".join(labels) if labels else "No access tokens configured.")
    except (TokenStoreError, ValueError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
