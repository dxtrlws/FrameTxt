# What's new in FrameTxt

<!--
Shown in the app: the "What's new" window after an update, and Settings → About → What's new.
Add an entry for every release (docs/RELEASE.md). Keep it short and plain: what people will notice.
Format: "## <version> · <date>", then "### New" / "### Fixed" / "### Changed", then "- " lines.
**bold** and `code` work inside a line; a line that ends with nothing else carries on the line above.
-->

## 1.6.1 · Dec 1, 2026

### Fixed
- **Shows that call their episodes "Episode 1", "Episode 2"…** can be laid out. FrameTxt only waits on an "Episode 5" title when the rest of the show has real titles.
- **Lay out a waiting episode anyway.** Click an episode marked "waiting for the real title" on the show page to lay it out with the title it has now.

## 1.6.0 · Dec 1, 2026

### New
- **About shows how FrameTxt is set up.** Settings → About lists the version, every folder FrameTxt uses, the database, the log, what it runs on, and when each background task last ran and runs next. **Copy for a bug report** copies it all.
- **Checks for updates.** Once a day FrameTxt asks GitHub whether there's a newer version and says so in About. It never updates itself. Turn it off in About, or with `FRAMETXT_UPDATE_CHECK=0`.
- **What's new.** The first time you open FrameTxt after an update, this window lists what changed.

## 1.5.0 · Dec 1, 2026

### New
- **A new look.** A dark grey theme with white main buttons, rounded pill buttons, and panels without borders.
- **Library as a poster wall.** A bar on each poster shows how many episodes have cards, and posters with cards waiting say how many are **to review**. Click the counts next to the title to filter.
- **Grouped sidebar.** **Library** has All shows, Not laid out and Laid out. **Review** has Queue, History and Logs, and shows how many cards are waiting.
- **Show pages take the poster's colour.** The poster's main colour glows from the top-left corner and is used for the main button and links.

## 1.4.0 · Nov 27, 2026

### New
- **Logs page.** See what FrameTxt is doing step by step: syncs, layouts, sending to Plex. Filter, search, keep it updating, or download it. Also kept in `/config/logs/frametxt.log`.
- **Cards another app keeps replacing no longer loop.** FrameTxt says what replaced a card. Replaced again after you send it again, it's marked **Replaced by another app** and stays out of Review.

### Fixed
- A card on Plex could go back to Review when FrameTxt couldn't read its own copy of the picture.

## 1.3.0 · Nov 27, 2026

### New
- **Review, show by show.** Review opens with the shows that have cards waiting. Pick one to go through only its cards.

## 1.2.0 · Nov 27, 2026

### New
- **Database backups** in `/config/backups`: before every update that changes the database, and once a day. **Back up now** is in Settings → Storage and stats.
- **Run as your own user** with `PUID` and `PGID`.
- **Every setting in the compose file and the Unraid template.**

### Fixed
- Entering the Plex address by hand waits as long as `FRAMETXT_PLEX_TIMEOUT` says.
- Changing `FRAMETXT_PORT` no longer marks the container unhealthy.

## 1.1.1 · Nov 26, 2026

### Fixed
- Updating from an older version no longer deletes cards (the problem in 1.1.0).

## 1.1.0 · Nov 26, 2026

### New
- The first published release: sign-in, cards for Jellyfin, Emby and Kodi, video frames first, AI placement, Default title style, laying out new episodes by themselves, and more.
