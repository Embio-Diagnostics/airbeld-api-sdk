"""List physical devices and latest sensor readings using a caller-owned token."""

import asyncio
import os

from airbeld import AirbeldClient


async def main() -> None:
    async with AirbeldClient(
        os.environ["AIRBELD_API_TOKEN"],
        base_url=os.environ["AIRBELD_API_BASE"],
    ) as client:
        devices = await client.list_devices()
        for device in devices:
            print(device.uid, device.display_name, device.status)
        for entry in await client.latest_readings([device.uid for device in devices]):
            if entry.status != "ok":
                print(entry.uid, entry.status)
                continue
            for series in (entry.sensors or {}).values():
                latest = max(series.values, key=lambda value: value.timestamp, default=None)
                if latest is not None:
                    print(entry.uid, series.display_name, latest.value, series.unit)


if __name__ == "__main__":
    asyncio.run(main())
