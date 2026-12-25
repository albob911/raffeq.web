import socket
import unittest
from threading import Event, Thread
from unittest.mock import patch
from urllib.request import ProxyHandler, build_opener

from waitress import create_server

import preview


@patch("app.settings", return_value=("test", {2}, 4))
class LauncherTest(unittest.TestCase):
    def test_start_reopen_and_wrong_port(self, settings):
        opened = []
        app = preview.create(local_bot=True, demo_port=8083)
        # Bind an ephemeral port and use the same host check as the real server.
        server = create_server(app, host="127.0.0.1", port=0)
        self.addCleanup(server.close)
        port = int(server.effective_port)
        url = f"http://127.0.0.1:{port}/"
        server.application = preview.create(local_bot=True, demo_port=port)
        thread = Thread(target=server.run, daemon=True)
        thread.start()

        def check_page(address):
            with build_opener(ProxyHandler({})).open(address, timeout=3) as response:
                self.assertIn(b'accountId', response.read())
            opened.append(address)

        preview.launch(port, check_page, telegram=True)
        self.assertEqual(opened, [url])
        with self.assertRaises(RuntimeError):
            preview.launch(port, check_page, telegram=False)
        with self.assertRaises(RuntimeError):
            preview.launch(port, lambda _: False, telegram=True)
        self.assertEqual(opened, [url])

    def test_cold_start(self, settings):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        ready = Event()
        opened = []

        def start(app, **options):
            server = create_server(app, **options)
            self.addCleanup(server.close)
            run = server.run

            def serve():
                Thread(target=run, daemon=True).start()
                self.assertTrue(ready.wait(5))

            server.run = serve
            return server

        def on_ready(url):
            opened.append(url)
            ready.set()

        with patch("preview.create_server", side_effect=start):
            preview.launch(port, on_ready, telegram=True)
        self.assertEqual(opened, [f"http://127.0.0.1:{port}/"])

    def test_retry_before_browser(self, settings):
        with patch("preview.build_opener") as build, patch("preview.time.sleep") as sleep:
            response = build.return_value.open.return_value
            response.__enter__.return_value.url = "http://127.0.0.1:8083/"
            response.__enter__.return_value.read.return_value = b'data-demo="0" accountId'
            build.return_value.open.side_effect = [ConnectionRefusedError(), response]
            opened = []
            preview.open_when_ready("http://127.0.0.1:8083/", True, opened.append)
            sleep.assert_called_once()
            self.assertEqual(opened, ["http://127.0.0.1:8083/"])
