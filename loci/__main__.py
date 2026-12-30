"""Run Loci from its explicit JSON configuration."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
import signal
import sys
import threading

from . import desktop, features, measure, setup
from .accounts import Accounts
from .app import Application
from .config import load_config
from .reading import Reading
from .store import OWNER, Store
from .system import LINUX
from .web import create_server
from . import traceless


def invite(arguments: list[str]) -> None:
    """The way in for the owner: the first time, and whenever the password is lost. Works while Loci runs."""
    parser = argparse.ArgumentParser(prog="python -m loci invite", description="Make a link with which the owner chooses a name and a password.")
    parser.add_argument("--config", type=Path, help="Path to the JSON configuration; otherwise LOCI_CONFIG")
    config = load_config(parser.parse_args(arguments).config)
    if not config.own_login:
        parser.error('this installation leaves the login to a proxy; set "access": "own" first')
    store = Store(config.data_dir)
    try:
        code = Accounts(config, store, Reading(config, store)).invite(OWNER)
    finally:
        store.close()
    print("Open one of these within a week. It works once.")
    for host in sorted(config.allowed_hosts):
        here = host == "127.0.0.1" and config.port
        print(f"  {f'http://{host}:{config.port}' if here else f'https://{host}'}/#welcome={code}")


def main() -> None:
    if sys.argv[1:2] == ["features"]:
        print(features.document() if "--document" in sys.argv else features.report())
        return
    if sys.argv[1:2] == ["measure"]:
        measure.main(sys.argv[2:])
        return
    if sys.argv[1:2] == ["open"]:
        setup.main(sys.argv[2:])
        return
    if sys.argv[1:2] == ["stop"] and not LINUX:
        desktop.stop()
        return
    if sys.argv[1:2] == ["invite"]:
        invite(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description="Loci file manager. `python -m loci features` lists what can be added.")
    parser.add_argument("--config", type=Path, help="Path to the JSON configuration; otherwise LOCI_CONFIG")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    config = load_config(arguments.config)
    traceless.listen(config.roots.values())  # at once: without it SIGUSR1 would stop Loci
    traceless.watch(config.roots.values())
    application = Application(config)
    try:
        server = create_server(config, application.dispatch)
    except BaseException:
        application.close()
        raise

    def stop(*_args) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        if config.socket:
            logging.info("Loci is ready on its configured Unix socket")
        else:
            _, port = server.server_address[:2]
            logging.info("Loci is ready on loopback port %s", port)
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        application.close()
        logging.info("Loci stopped cleanly")


if __name__ == "__main__":
    main()
