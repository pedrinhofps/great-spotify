"""Medição de ponta a ponta com servidor Connect de teste em 127.0.0.1."""
import asyncio
import json
import time

from test_windows_connect import Connect, R


async def run():
    test = Connect()
    await test.asyncSetUp()
    try:
        server = test.server
        server.device["volume_percent"] = 0
        await test.start()
        records = []
        for n in (1, 3, 10, 50, 100):
            for _ in range(10):
                for kind, expected in (("volumeup", n), ("volumedown", 0)):
                    server.requests.clear()
                    server.writes.clear()
                    initial = test.volume.percent
                    start = time.perf_counter()
                    results = await asyncio.gather(*(test.press(kind) for _ in range(n)))
                    end = time.perf_counter()
                    test.assertEqual(results, [R.CONFIRMED]*n)
                    test.assertEqual(test.volume.percent, expected)
                    test.assertEqual(len(server.writes), 1)
                    records.append([n, len(results), len(server.writes), len(server.requests),
                                    initial, expected, test.volume.percent,
                                    round(1000*(server.writes[0][0]-start), 3), round(1000*(end-start), 3)])
        print(json.dumps({"batches": records}))
    finally:
        await test.asyncTearDown()
        test.doCleanups()


if __name__ == "__main__":
    asyncio.run(run())
