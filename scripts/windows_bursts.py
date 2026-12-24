"""Medição de ponta a ponta com servidor Connect de teste em 127.0.0.1."""
import asyncio
import json

from great_spotify.windows_identity import LocalIdentity
from great_spotify.windows_http import SpotifyHttp
from test_windows_identity import Fixture
import time

from test_windows_connect import Connect, R


async def run():
    test = Connect()
    await test.asyncSetUp()
    http = SpotifyHttp()
    try:
        server = test.server
        fixture = Fixture(test.root)
        test.media.state = fixture.media.state
        test.api.session.config = fixture.session.config
        test.api.session.file = fixture.session.file
        identity = LocalIdentity(test.api, test.media, fixture.library, hostname="PC")
        server.player.update(item=fixture.item, currently_playing_type="track")
        http._open = lambda host: asyncio.open_connection("127.0.0.1", server.port)
        test.api.http = http
        identity.sync(True)
        async with asyncio.timeout(3):
            while not identity.offer:
                await asyncio.sleep(.01)
        assert identity.confirm(identity.ticket, 1)
        from great_spotify.windows_connect import ConnectVolume
        def factory():
            test.volume = ConnectVolume(test.api, test.media, identity, test.root)
            return test.volume
        test.methods.factories["internal"] = factory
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
        server.requests.clear()
        server.writes.clear()
        server.errors = [429]
        limited = await test.press()
        test.assertEqual(limited, R.BUSY)
        test.assertEqual(await test.press(), R.UNAVAILABLE)
        test.assertFalse(server.writes)
        print(json.dumps({"batches": records, "limited_requests": len(server.requests)}))
    finally:
        identity.close()
        await http.aclose()
        await test.asyncTearDown()
        test.doCleanups()


if __name__ == "__main__":
    asyncio.run(run())
