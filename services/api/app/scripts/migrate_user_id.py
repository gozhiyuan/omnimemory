"""Superseded by app.scripts.claim_legacy_data.

The previous version found or created the target account by email and used a
fixed table list. Email does not establish identity (see
docs/authentication-upgrade.md), and the list missed newer tables.
"""

from __future__ import annotations

import sys


def main() -> int:
    print(
        "migrate_user_id has been replaced. Bind the person's login with "
        "`python -m app.scripts.bind_oidc_identity`, then run "
        "`python -m app.scripts.claim_legacy_data --to <user-uuid>` (dry run) and add --apply.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
