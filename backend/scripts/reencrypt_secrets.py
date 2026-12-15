#!/usr/bin/env python3
"""Перешифровать секреты connections текущим ENCRYPTION_KEY.

После смены ENCRYPTION_KEY оставьте старый в ENCRYPTION_KEY_PREVIOUS, затем:
  cd backend && PYTHONPATH=. python scripts/reencrypt_secrets.py

Флаги:
  --dry-run  только показать счётчики
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def main(dry_run: bool) -> int:
    from sqlalchemy import select
    from app.database import async_session
    from app.models import Connection
    from app.security import SECRET_KEYS, decrypt_value, encrypt_value

    updated = 0
    scanned = 0
    async with async_session() as db:
        rows = (await db.execute(select(Connection))).scalars().all()
        for conn in rows:
            cfg = dict(conn.config or {})
            changed = False
            for k, v in list(cfg.items()):
                if k not in SECRET_KEYS or not isinstance(v, str) or not v:
                    continue
                scanned += 1
                plain = decrypt_value(v)
                if not plain:
                    continue
                new_v = encrypt_value(plain)
                if new_v != v:
                    cfg[k] = new_v
                    changed = True
            if changed:
                updated += 1
                if not dry_run:
                    conn.config = cfg
        if not dry_run and updated:
            await db.commit()
    print(f"connections updated={updated} secret_fields_scanned={scanned} dry_run={dry_run}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    raise SystemExit(asyncio.run(main(args.dry_run)))
