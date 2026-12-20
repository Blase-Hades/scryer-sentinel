"""Poll cycle: stalled cleanup and identical-content import-block cleanup."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass

from scryer_sentinel.config import Config
from scryer_sentinel.media import reasons_include_identical_content, verify_library_file
from scryer_sentinel.qbittorrent import QBittorrentClient, Torrent, seed_goal_met
from scryer_sentinel.scryer import ScryerClient, ScryerError, ScryerQueueItem
from scryer_sentinel.stalled import classify_stuck, timeout_seconds
from scryer_sentinel.state import StateStore

logger = logging.getLogger("scryer_sentinel")


@dataclass
class PollResult:
    stalled_actions: int = 0
    import_blocked_actions: int = 0
    errors: int = 0


class QueueCleaner:
    def __init__(
        self,
        config: Config,
        qbit: QBittorrentClient,
        scryer: ScryerClient,
        state: StateStore,
        clock=time.time,
    ) -> None:
        self.config = config
        self.qbit = qbit
        self.scryer = scryer
        self.state = state
        self.clock = clock

    def run_once(self) -> PollResult:
        result = PollResult()
        prefix = "[DRY-RUN] " if self.config.dry_run else ""
        logger.info(
            "%sStarting poll cycle dry_run=%s categories=%s",
            prefix,
            self.config.dry_run,
            ",".join(self.config.scryer_categories),
        )
        self.state.load()
        # Match import-blocked items against every qBittorrent torrent, not only
        # watched categories, so a torrent that still exists is never treated as
        # an orphan.
        all_torrents = self.qbit.list_torrents()
        allowed = {category.lower() for category in self.config.scryer_categories}
        torrents = [torrent for torrent in all_torrents if torrent.category.lower() in allowed]
        queue_items = self.scryer.list_queue_items()
        torrent_by_hash = {torrent.hash: torrent for torrent in all_torrents}

        result.stalled_actions += self._clean_stalled(torrents, queue_items, result)
        result.import_blocked_actions += self._clean_import_blocked(
            torrent_by_hash, queue_items, result
        )
        self.state.prune_missing({torrent.hash for torrent in torrents})
        self.state.save()
        logger.info(
            "%sPoll cycle complete stalled_actions=%s import_blocked_actions=%s errors=%s",
            prefix,
            result.stalled_actions,
            result.import_blocked_actions,
            result.errors,
        )
        return result

    def _clean_stalled(
        self,
        torrents: list[Torrent],
        queue_items: list[ScryerQueueItem],
        result: PollResult,
    ) -> int:
        actions = 0
        now = float(self.clock())
        for torrent in torrents:
            kind = classify_stuck(torrent, self.config.min_speed_bytes_per_sec)
            if kind is None:
                self.state.clear(torrent.hash)
                continue
            record = self.state.observe_stuck(torrent.hash, kind, torrent.progress, now)
            stuck_for = max(0.0, now - record.first_seen_stuck)
            limit = timeout_seconds(
                kind,
                self.config.meta_dl_timeout_minutes,
                self.config.stalled_dl_timeout_minutes,
            )
            if stuck_for < limit:
                logger.info(
                    "Tracking stuck torrent name=%s hash=%s category=%s state=%s progress=%.3f stuck_seconds=%.0f timeout_seconds=%s",
                    torrent.name,
                    torrent.hash,
                    torrent.category,
                    torrent.state,
                    torrent.progress,
                    stuck_for,
                    limit,
                )
                continue
            try:
                self._handle_timed_out(torrent, queue_items, stuck_for)
                actions += 1
            except Exception as exc:
                result.errors += 1
                logger.error(
                    "Failed to clean stalled torrent name=%s hash=%s: %s",
                    torrent.name,
                    torrent.hash,
                    exc,
                )
        return actions

    def _handle_timed_out(
        self,
        torrent: Torrent,
        queue_items: list[ScryerQueueItem],
        stuck_for: float,
    ) -> None:
        tracked = self.scryer.find_tracked(torrent.hash, queue_items)
        summary = (
            f"name={torrent.name} hash={torrent.hash} category={torrent.category} "
            f"state={torrent.state} progress={torrent.progress:.3f} seeds={torrent.num_seeds} "
            f"stuck_seconds={stuck_for:.0f}"
        )
        if tracked:
            action = (
                "Scryer markTrackedDownloadFailed + deleteDownload"
                + (
                    " + triggerAcquisitionSearch"
                    if self.config.blocklist_and_research
                    else " (blocklist without fresh search)"
                )
            )
        else:
            action = "qBittorrent delete torrent with deleteFiles=true"
        if self.config.dry_run:
            logger.info("[DRY-RUN] stalled torrent exceeded timeout %s action=%s", summary, action)
            return

        logger.info("Cleaning stalled torrent %s action=%s", summary, action)
        if tracked:
            self._remove_via_scryer(tracked)
        else:
            self.qbit.delete_torrent(torrent.hash, delete_files=True)
        self.state.clear(torrent.hash)

    def _remove_via_scryer(self, item: ScryerQueueItem) -> None:
        skip_reacquire = not self.config.blocklist_and_research
        try:
            self.scryer.mark_failed(item, skip_reacquire=skip_reacquire)
        except ScryerError as exc:
            logger.error(
                "Scryer markTrackedDownloadFailed failed for %s: %s",
                item.download_client_item_id,
                exc,
            )
            raise
        try:
            self.scryer.delete_download(item)
        except ScryerError as exc:
            logger.error(
                "Scryer deleteDownload failed for %s: %s",
                item.download_client_item_id,
                exc,
            )
            raise
        if self.config.blocklist_and_research:
            try:
                self.scryer.trigger_search(item)
            except ScryerError as exc:
                logger.error(
                    "Scryer fresh search failed for %s: %s",
                    item.download_client_item_id,
                    exc,
                )
                raise

    def _clean_import_blocked(
        self,
        torrent_by_hash: dict[str, Torrent],
        queue_items: list[ScryerQueueItem],
        result: PollResult,
    ) -> int:
        actions = 0
        blocked_items = self.scryer.list_blocked_imports()
        if not blocked_items:
            # Some schema versions only expose blocked imports on the queue.
            blocked_items = [
                item
                for item in queue_items
                if item.display_state == "IMPORT_BLOCKED" or item.tracked_state == "IMPORT_BLOCKED"
            ]
        for item in blocked_items:
            match = reasons_include_identical_content(item.block_reasons())
            if not match.matched:
                continue
            torrent = torrent_by_hash.get(item.download_client_item_id)
            if torrent is None:
                if self._clean_orphaned_import_blocked(item, match, result):
                    actions += 1
                continue
            eligible, seed_detail = self._import_blocked_eligible(torrent, item)
            verification = verify_library_file(
                self.config.media_root,
                match.size_bytes if match.size_bytes is not None else item.size_bytes,
                torrent_name=torrent.name,
                title_name=item.title_name,
            )
            logger.info(
                "Import-blocked identical-content candidate title=%s hash=%s state=%s progress=%.3f seed=%s file_check=%s",
                item.title_name or torrent.name,
                torrent.hash,
                torrent.state,
                torrent.progress,
                seed_detail,
                verification.detail,
            )
            if not eligible:
                logger.info(
                    "Skipping import-blocked torrent hash=%s: seed goal not satisfied (%s)",
                    torrent.hash,
                    seed_detail,
                )
                continue
            if not verification.ok:
                logger.info(
                    "Skipping import-blocked torrent hash=%s: library file verification failed (%s)",
                    torrent.hash,
                    verification.detail,
                )
                continue
            action = (
                "qBittorrent delete torrent with "
                f"deleteFiles={'true' if self.config.import_blocked_delete_files else 'false'}"
                " and Scryer ignoreTrackedDownload"
            )
            if self.config.dry_run:
                logger.info(
                    "[DRY-RUN] import-blocked identical-content cleanup hash=%s action=%s",
                    torrent.hash,
                    action,
                )
                actions += 1
                continue
            try:
                self.qbit.delete_torrent(
                    torrent.hash, delete_files=self.config.import_blocked_delete_files
                )
                try:
                    self.scryer.ignore_tracked(item)
                except ScryerError as exc:
                    logger.warning(
                        "Removed torrent %s but Scryer ignoreTrackedDownload failed: %s",
                        torrent.hash,
                        exc,
                    )
                actions += 1
            except Exception as exc:
                result.errors += 1
                logger.error(
                    "Failed import-blocked cleanup for hash=%s: %s",
                    torrent.hash,
                    exc,
                )
        return actions

    def _clean_orphaned_import_blocked(
        self,
        item: ScryerQueueItem,
        match,
        result: PollResult,
    ) -> bool:
        logger.info(
            "Import-blocked identical-content item has no matching qBittorrent torrent hash=%s title=%s",
            item.download_client_item_id,
            item.title_name,
        )
        if not self.config.clean_orphaned_import_blocked:
            logger.info(
                "Skipping orphaned import-blocked item hash=%s: CLEAN_ORPHANED_IMPORT_BLOCKED is false",
                item.download_client_item_id,
            )
            return False
        if not self.config.media_root:
            logger.info(
                "Skipping orphaned import-blocked item hash=%s: MEDIA_ROOT is not configured or mounted",
                item.download_client_item_id,
            )
            return False
        if not os.path.isdir(self.config.media_root):
            logger.info(
                "Skipping orphaned import-blocked item hash=%s: MEDIA_ROOT %s is not a mounted directory",
                item.download_client_item_id,
                self.config.media_root,
            )
            return False

        verification = verify_library_file(
            self.config.media_root,
            match.size_bytes if match.size_bytes is not None else item.size_bytes,
            torrent_name="",
            title_name=item.title_name,
        )
        if not verification.verified_non_empty or not verification.ok:
            logger.info(
                "Skipping orphaned import-blocked item hash=%s: destination file was not verified on disk (%s)",
                item.download_client_item_id,
                verification.detail,
            )
            return False

        action = "Scryer ignoreTrackedDownload"
        if self.config.dry_run:
            logger.info(
                "[DRY-RUN] orphaned import-blocked identical-content cleanup hash=%s title=%s file=%s action=%s",
                item.download_client_item_id,
                item.title_name,
                verification.path,
                action,
            )
            return True
        try:
            self.scryer.ignore_tracked(item)
            logger.info(
                "Cleared orphaned import-blocked item hash=%s title=%s file=%s",
                item.download_client_item_id,
                item.title_name,
                verification.path,
            )
            return True
        except ScryerError as exc:
            result.errors += 1
            logger.error(
                "Failed orphaned import-blocked cleanup for hash=%s: %s",
                item.download_client_item_id,
                exc,
            )
            return False

    def _import_blocked_eligible(
        self, torrent: Torrent, item: ScryerQueueItem
    ) -> tuple[bool, str]:
        if not torrent.is_completed:
            return False, f"torrent is not completed (state={torrent.state} progress={torrent.progress:.3f})"
        if not self.config.require_seed_goal_met:
            return True, "REQUIRE_SEED_GOAL_MET=false; completed torrent accepted"
        if item.seeding_state == "GOAL_MET":
            return True, "Scryer seedingState=GOAL_MET"
        if seed_goal_met(torrent):
            return True, f"qBittorrent seed goal met or seeding stopped (state={torrent.state})"
        return False, (
            f"seed goal not met state={torrent.state} ratio={torrent.ratio} "
            f"seeding_time={torrent.seeding_time}"
        )
