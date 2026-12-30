"""One stopped EC2 Hive, through the backend's own store: what Settings lists while a Hive
exists. It is never started or asked: there is no AWS account in the sandbox."""
import asyncio

from routers.hive import _conn

AT = "2026-12-01T00:00:00"


async def main() -> None:
    async with _conn() as c:
        await c.execute("INSERT INTO hive_accounts (id, account_id, label, auth_method, auth_config, "
                        "default_region, created_at) VALUES ('walk', '123456789012', 'walk', 'profile', '{}', "
                        "'us-east-1', ?)", (AT,))
        await c.execute("INSERT INTO hive_instances (id, name, account_ref, status, carrier, created_at, updated_at) "
                        "VALUES ('walk-hive', 'walk-hive', 'walk', 'stopped', 'ec2', ?, ?)", (AT, AT))
        await c.commit()


asyncio.run(main())
