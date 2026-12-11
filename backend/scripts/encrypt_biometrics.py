"""
scripts/encrypt_biometrics.py
Encrypt face/voice templates that were stored before encryption was enabled
(or re-encrypt everything with the newest key after a key rotation).

Dry run by default — it only counts what it would change:
    python -m scripts.encrypt_biometrics
Write the changes:
    python -m scripts.encrypt_biometrics --apply

Back up the database first. Uses BIOMETRIC_ENCRYPTION_KEYS from backend/.env;
keep that key safe — without it the encrypted templates cannot be read.
"""
import argparse
import asyncio

from sqlalchemy import select, text

from app.core import field_crypto

TABLES = {
    "users": ("id", ["face_embedding", "voice_embedding"]),
    "biometric_profiles": ("id", ["face_embedding", "voice_embedding"]),
    "biometric_probes": ("id", ["embedding"]),
}


async def run(apply: bool) -> None:
    from app.database import async_session_factory

    if "DISABLED" in field_crypto.status():
        raise SystemExit(f"Encryption is not available: {field_crypto.status()}")
    print(f"Encryption: {field_crypto.status()}")

    async with async_session_factory() as db:
        for table, (pk, cols) in TABLES.items():
            rows = (await db.execute(text(f"SELECT {pk}, {', '.join(cols)} FROM {table}"))).all()
            changed = 0
            for row in rows:
                updates = {}
                for i, col in enumerate(cols, start=1):
                    value = row[i]
                    if value is None:
                        continue
                    plain = field_crypto.decrypt_value(value)
                    fresh = field_crypto.encrypt_value(plain)
                    updates[col] = fresh
                if updates:
                    changed += 1
                    if apply:
                        sets = ", ".join(f"{c} = CAST(:{c} AS JSON)" for c in updates)
                        import json
                        await db.execute(text(f"UPDATE {table} SET {sets} WHERE {pk} = :pk"),
                                         {"pk": row[0], **{c: json.dumps(v) for c, v in updates.items()}})
            print(f"{table}: {changed} row(s) {'encrypted' if apply else 'would be (re-)encrypted'}")
        if apply:
            await db.commit()
        else:
            print("Dry run: nothing written. Re-run with --apply to encrypt.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write the encrypted values (default: dry run)")
    asyncio.run(run(ap.parse_args(argv).apply))


if __name__ == "__main__":
    main()
