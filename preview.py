"""Loopback-only launchers for Telegram sign-in and the separate sandbox."""
import argparse
import os
import socket
import subprocess
import time
import webbrowser
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

from waitress import create_server

from app import create


def open_page(url):
    if os.name == "nt":
        for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            folder = os.environ.get(key)
            if not folder:
                continue
            chrome = Path(folder) / "Google/Chrome/Application/chrome.exe"
            if chrome.is_file():
                try:
                    subprocess.Popen([str(chrome), "--new-window", url])
                    return True
                except OSError:
                    continue
    return webbrowser.open(url, new=1)


def open_when_ready(url, telegram, open_browser):
    marker = b'data-demo="0"' if telegram else b'data-demo="1"'
    client = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 10
    while True:
        try:
            with client.open(url, timeout=2) as response:
                body = response.read(200000)
                if response.url != url or marker not in body or b'accountId' not in body:
                    raise RuntimeError("Another application is using the Nazrtak port.")
            break
        except HTTPError:
            raise
        except OSError as error:
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Nazrtak did not respond at {url}") from error
            time.sleep(0.2)
    print(f"Nazrtak is ready: {url}", flush=True)
    try:
        opened = open_browser(url)
    except (OSError, webbrowser.Error):
        opened = False
    if opened is False:
        raise RuntimeError(f"Open this address manually: {url}")


def launch(port=8084, open_browser=open_page, *, telegram=False):
    host = "127.0.0.1"
    url = f"http://{host}:{port}/"
    with socket.socket() as probe:
        probe.settimeout(1)
        running = probe.connect_ex((host, port)) == 0
    if running:
        open_when_ready(url, telegram, open_browser)
        return
    server = create_server(create(demo_port=port,local_bot=telegram), host=host, port=port,
                           max_request_body_size=9*1024*1024, threads=6)
    print(f"Nazrtak: {url}\nKeep this window open. Press Ctrl+C to stop.", flush=True)
    def notify_ready():
        try:
            open_when_ready(url, telegram, open_browser)
        except (OSError, RuntimeError) as error:
            print(error, flush=True)

    Thread(target=notify_ready, daemon=True).start()
    server.run()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--telegram", action="store_true")
    args = parser.parse_args()
    try:
        launch(8086 if args.telegram else 8084, telegram=args.telegram)
    except (OSError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
