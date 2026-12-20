"""Command-line entry point."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import time

from scryer_sentinel.cleaner import QueueCleaner
from scryer_sentinel.config import Config
from scryer_sentinel.inspect_schema import inspect_schema
from scryer_sentinel.logging_setup import setup_logging
from scryer_sentinel.qbittorrent import QBittorrentClient
from scryer_sentinel.scryer import ScryerClient, ScryerError
from scryer_sentinel.state import StateStore

logger = logging.getLogger("scryer_sentinel")
_STOP = False


def _handle_stop(signum: int, _frame: object) -> None:
    global _STOP
    _STOP = True
    logger.info("Received signal %s; stopping after the current cycle", signum)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scryer-sentinel",
        description="Scryer Sentinel: clean stalled Scryer torrents and identical-content import blocks.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single poll cycle and exit.",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Introspect the Scryer GraphQL schema and print a compatibility report.",
    )
    return parser


def _clients(config: Config) -> tuple[QBittorrentClient, ScryerClient, StateStore]:
    qbit = QBittorrentClient(
        config.qbit_url,
        config.qbit_username,
        config.qbit_password,
        timeout=config.request_timeout_seconds,
    )
    scryer = ScryerClient(
        config.scryer_url,
        config.scryer_api_key,
        api_key_header=config.scryer_api_key_header,
        timeout=config.request_timeout_seconds,
    )
    state = StateStore(config.state_path)
    return qbit, scryer, state


def run_inspect(config: Config) -> int:
    _qbit, scryer, _state = _clients(config)
    try:
        report = inspect_schema(scryer)
    except ScryerError as exc:
        logger.error("Inspect failed: %s", exc)
        return 2
    print(report.render())
    return 0 if report.compatible else 1


def run_loop(config: Config, once: bool) -> int:
    qbit, scryer, state = _clients(config)
    cleaner = QueueCleaner(config, qbit, scryer, state)
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)
    while not _STOP:
        try:
            cleaner.run_once()
        except Exception as exc:
            logger.error("Poll cycle failed: %s", exc)
            if once:
                return 1
        if once:
            return 0
        slept = 0
        while slept < config.poll_interval_seconds and not _STOP:
            time.sleep(1)
            slept += 1
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = Config.from_env()
    setup_logging(config.log_level, config.secrets)
    if config.dry_run:
        logger.info("DRY_RUN is enabled; planned actions will be logged and not executed")
    else:
        logger.warning("DRY_RUN is disabled; live mutations are enabled")
    if args.inspect:
        return run_inspect(config)
    return run_loop(config, once=args.once)


if __name__ == "__main__":
    sys.exit(main())
