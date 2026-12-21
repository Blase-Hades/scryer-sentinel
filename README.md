# Scryer Sentinel

`scryer-sentinel` is a lightweight Dockerized poller for an Unraid `media` network. It watches Scryer (`http://scryer:8080`) and qBittorrent (`http://qbittorrent:8080`) and cleans two failure modes:

1. Torrents stuck in `metaDL`/`forcedMetaDL` or `stalledDL`/`forcedDL` (when making no progress) past a timeout.
2. Scryer `import_blocked` items whose reason is `destination exists with identical contents` after a hardlink lands on Unraid `/mnt/user`.

The service defaults to `DRY_RUN=true`. In that mode it logs every planned action and never mutates qBittorrent or Scryer.

This is a backend CLI/service. It has no web UI.

## What it does

### Stalled and dead-metadata torrents

- Logs into the qBittorrent Web API and keeps torrents in `SCRYER_CATEGORIES` (default `movie,series,anime`).
- Records the first time a torrent looks stuck in `/config/state.json`, so timeouts survive container restarts.
- `metaDL` and `forcedMetaDL` use `META_DL_TIMEOUT_MINUTES` (default 30). Force-started metadata fetches stay in `forcedMetaDL` in qBittorrent and never flip to `metaDL`.
- `stalledDL`, a `forcedDL` torrent with `dlspeed == 0` (including partial progress), or a `downloading`/`forcedDL` torrent with 0 progress or speed below `MIN_SPEED_BYTES_PER_SEC`, uses `STALLED_DL_TIMEOUT_MINUTES` (default 60). Force-started downloads stay in `forcedDL` even when stalled, so zero speed is treated as stuck without waiting for a `stalledDL` transition.
- An actively downloading `forcedDL` torrent (`dlspeed > 0`) is not treated as stalled.
- The stuck timer resets whenever torrent progress advances, or when a previously stalled `forcedDL` resumes downloading.
- After the timeout:
  - If Scryer tracks the hash, the cleaner calls Scryer GraphQL to mark the download failed (blocklist) and remove it, then triggers a fresh search when `BLOCKLIST_AND_RESEARCH=true`.
  - Otherwise it deletes the incomplete torrent from qBittorrent with `deleteFiles=true`.

### Import Blocked identical-content leftovers

On Unraid, Scryer can hardlink a movie into the library and then trip its own post-placement check with `destination exists with identical contents`. The media is already in the library; the torrent entry is leftover.

The cleaner:

1. Queries Scryer for blocked imports whose reason matches that phrase.
2. Requires the matching qBittorrent torrent to be completed and, when `REQUIRE_SEED_GOAL_MET=true`, to have met its seed goal or be in `pausedUP`/`stoppedUP`.
3. If `MEDIA_ROOT` is mounted, checks that a library file exists with the byte size reported in the block reason.
4. In live mode, removes the qBittorrent torrent with `deleteFiles=false` by default so library hardlinks stay intact.
5. If the qBittorrent torrent is already gone, the item is left alone unless `CLEAN_ORPHANED_IMPORT_BLOCKED=true`. Orphan cleanup then calls Scryer `ignoreTrackedDownload` only when `MEDIA_ROOT` is mounted and a non-empty destination file is verified on disk. If `MEDIA_ROOT` is missing or the file cannot be verified, the item is skipped and the reason is logged.

## Requirements

- Docker on Unraid
- Existing Scryer and qBittorrent containers on a user-defined Docker network named `media`
- A Scryer API key (Profile → API keys)
- qBittorrent Web UI credentials

## Quick start

```bash
cp .env.example .env
# edit credentials, leave DRY_RUN=true
docker compose -f docker-compose.example.yml build
docker compose -f docker-compose.example.yml run --rm scryer-sentinel scryer-sentinel --inspect
docker compose -f docker-compose.example.yml run --rm scryer-sentinel scryer-sentinel --once
```

`--inspect` prints a GraphQL compatibility report for Scryer v0.23.3. `--once` runs one poll cycle and exits.

When the dry-run logs look right, set `DRY_RUN=false` and start the long-running container:

```bash
docker compose -f docker-compose.example.yml up -d
```

## Unraid deployment

1. Copy this project onto the server, for example `/mnt/user/appdata/scryer-sentinel`.
2. Build the image:

   ```bash
   cd /mnt/user/appdata/scryer-sentinel
   docker build -t scryer-sentinel:local .
   ```

3. In the Unraid Docker UI choose **Add Container**:
   - Name: `scryer-sentinel`
   - Repository: `scryer-sentinel:local`
   - Network Type: `Custom : media` (the same network Scryer and qBittorrent already use)
   - Console shell: leave default
4. Add paths:
   - Config: container `/config` → host `/mnt/user/appdata/scryer-sentinel/config`
   - Library check and orphaned import-block cleanup: container `/data` → host `/mnt/user/media`, mode **Read Only** (`/data:ro`). Set `MEDIA_ROOT=/data`.
5. Add variables from `.env.example`. Keep `DRY_RUN=true`. Set `QBIT_URL=http://qbittorrent:8080` and `SCRYER_URL=http://scryer:8080` if those are the container names on the `media` network.
6. Set `PUID`/`PGID` to the Unraid user that owns the config share (`99`/`100` is the usual `nobody`/`users` pair).
7. Apply, then open the container log. You should see poll cycles and `[DRY-RUN]` lines for any planned cleanup.
8. Optional one-shot checks from the Unraid terminal:

   ```bash
   docker exec scryer-sentinel scryer-sentinel --inspect
   docker exec scryer-sentinel scryer-sentinel --once
   ```

9. After you have reviewed the dry-run output, edit the container, set `DRY_RUN=false`, and apply.

If Scryer or qBittorrent use different container names, point `SCRYER_URL` and `QBIT_URL` at those names. Both containers must share the `media` network so Docker DNS can resolve them.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DRY_RUN` | `true` | Log planned actions without mutating either service |
| `POLL_INTERVAL_SECONDS` | `300` | Seconds between poll cycles |
| `QBIT_URL` | `http://qbittorrent:8080` | qBittorrent Web UI base URL |
| `QBIT_USERNAME` / `QBIT_PASSWORD` | empty | qBittorrent Web UI login |
| `SCRYER_URL` | `http://scryer:8080` | Scryer base URL |
| `SCRYER_API_KEY` | empty | Scryer API key |
| `SCRYER_API_KEY_HEADER` | `Authorization` | `Authorization` sends `Bearer <key>`. `X-Api-Key` sends the raw key. `both` sends both headers |
| `SCRYER_CATEGORIES` | `movie,series,anime` | qBittorrent categories to watch |
| `META_DL_TIMEOUT_MINUTES` | `30` | Timeout for `metaDL` and `forcedMetaDL` |
| `STALLED_DL_TIMEOUT_MINUTES` | `60` | Timeout for stalled downloads (`stalledDL`, stalled `forcedDL`, and 0-progress / below-floor downloads) |
| `MIN_SPEED_BYTES_PER_SEC` | `0` | Downloading torrents slower than this count as stalled. `0` treats `stalledDL`, stalled `forcedDL` (`dlspeed == 0`), or 0 progress as stuck |
| `BLOCKLIST_AND_RESEARCH` | `true` | After a tracked stall, ask Scryer to search again |
| `REQUIRE_SEED_GOAL_MET` | `true` | Identical-content cleanup waits for seed goal or paused/stopped seeding |
| `IMPORT_BLOCKED_DELETE_FILES` | `false` | Whether identical-content cleanup deletes torrent files |
| `CLEAN_ORPHANED_IMPORT_BLOCKED` | `false` | When `true`, clear identical-content import blocks whose qBittorrent torrent is already gone. Requires a mounted `MEDIA_ROOT` and a verified non-empty destination file |
| `MEDIA_ROOT` | empty | Read-only library path for size checks. Mount it as `/data:ro` and set `MEDIA_ROOT=/data`. Required for orphaned import-block cleanup |
| `STATE_PATH` | `/config/state.json` | Persistent stuck-timer state |
| `LOG_LEVEL` | `INFO` | Python log level |
| `PUID` / `PGID` | `1000` | Runtime user/group when the container starts as root |

Passwords, API keys, and session cookies are never written to the logs.

## CLI

```bash
scryer-sentinel            # poll forever
scryer-sentinel --once     # one cycle, honors DRY_RUN
scryer-sentinel --inspect  # GraphQL introspection report
```

## Scryer GraphQL

The client targets Scryer v0.23.3 at `/graphql`. It uses:

- Queries: `downloadQueuePage`, with fallback to `downloadQueue`; `downloadImport` with filter `BLOCKED`, with fallback to queue items in `IMPORT_BLOCKED`
- Mutations: `markTrackedDownloadFailed`, `deleteDownload`, `triggerAcquisitionSearch`, with fallback to `queueBestRelease`; `ignoreTrackedDownload` after identical-content cleanup

`--inspect` reads `__schema { queryType { name } mutationType { name } }` and then inspects those root types. Scryer 0.23.3 names them `QueryRoot` and `MutationRoot`. Auth is checked with the authenticated `scryerVersion` query. `{ __typename }` is not used for auth because Scryer 0.23.3 can return it without an API key.

If a field is missing or renamed, the poll logs the GraphQL error and `--inspect` reports the gap.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

## Safety notes

- Leave `DRY_RUN=true` until the logs match what you want removed.
- Identical-content cleanup defaults to `deleteFiles=false` so a library hardlink is not deleted with the torrent entry.
- Stalled untracked downloads are incomplete, so live cleanup deletes their files.
- Mount `MEDIA_ROOT` read-only (`/data:ro`). The cleaner only reads file sizes.
- Leave `CLEAN_ORPHANED_IMPORT_BLOCKED=false` until dry-run logs show the orphaned identical-content items and the on-disk file checks.

## License

MIT — see [LICENSE](LICENSE).
