# FrameTxt: Jellyfin, Emby and Tofa (draft plan)

Draft: Dec 2, 2026 · Owner: Dexter · Status: **for discussion, nothing built**

Today FrameTxt only works with Plex. Plex is where it gets the episode list, show posters and one of the still
sources, and it is the only place cards are sent. Jellyfin, Emby and Kodi get cards only when Settings → Other media
servers saves `<video>-thumb.jpg` next to each video. This plan adds **Jellyfin, Emby and Tofa as real
connections**: FrameTxt can read from them, send cards to them, lock the cards, restore the originals and notice
when something changes a card.

Read with `docs/FrameTxt-Plan.md` (the locked decisions) and the Paper file "FrameTxt" (screens referenced below).

---

## 1. The big decision: one server, or several at once?

Everything else depends on this, so it comes first.

| Option | What it means | Cost |
| --- | --- | --- |
| **A. One server, any kind** | Setup asks "Which media server?" (Plex / Jellyfin / Emby / Tofa). FrameTxt works with that one server, as it works with Plex today. | Smallest. Mostly swapping out "Plex" for "your server". |
| **B. One main server, others also get cards** (recommended) | One server is the **source**: its libraries make up the Library, and its posters and stills are used. Other servers are **destinations**. A card sent from FrameTxt goes to each of them, matched by TMDB/TVDB ID + season + episode (or by file path). | Medium. Card "sent" status becomes per server. Each server has its own backups and change checks. |
| **C. Fully equal servers** | Libraries from every server are merged into one Library. | Largest. Duplicate shows have to be merged, and you have to decide which server's title or poster wins. Hard to explain in the UI. |

**Decided (Dexter, Dec 2, 2026): A, one server of any kind.** It's built so B can be added later without
another rewrite: the `episode_link` table in §3 holds one row per episode per server, and with A there is exactly
one. Many people run Plex *and* Jellyfin on the same files, and B is what they'd want later. C adds a lot of
confusion for little gain and is off the table.

What A means in practice:
- Setup connects one server. "Change server" in Settings swaps it, as it does for Plex today. Swapping to a
  different server keeps the cards and their versions, but they need sending again. The old server's
  sent state and backups are dropped, after a warning that says how many cards that is.
  **Built Dec 3, 2026** (branch `media-servers-keep-on-switch`, `servers/switch.py`): connecting a different
  server reads it in full first. Shows with cards or a title style are found by TMDB, TVDB or IMDb id, then by
  title (+ year); an id or title two shows share isn't a match. Episodes with cards are found by season and
  number, then by video file name. Found shows move over as the same rows (cards, versions, title styles and hand
  edits kept), their libraries are turned on with the old spoiler-safe / auto-send switches, and sent cards go
  back to approved. Shows not found go with their cards. The 409 carries `replacing.keep` (kept / deleted counts,
  the missing shows) when FrameTxt could read the new server first; Quick Connect and a password not sent yet get
  the rule instead, and Setup's library step says what was kept afterwards. No migration. Plex → another Plex
  server still doesn't ask, but now keeps cards the same way.
- No "+ Add a server", no source/destination labels, no per-server switches in the editor. Every "Plex" in the
  UI becomes the connected server's kind.
- Step 4 (several servers) stays on the list as later work, not part of this round. (Brought forward Dec 3, 2026:
  Dexter chose full B after Tofa; see step 4 below.)

---

## 2. What each server can do (researched Dec 2, 2026)

| | Plex (today) | Jellyfin | Emby | Tofa (beta, API v0.14) |
| --- | --- | --- | --- | --- |
| **Sign-in** | plex.tv PIN, or address + token | Address, then Quick Connect (code), username + password (FrameTxt keeps only the token it gets back), or an API key from Dashboard → API Keys | Address + username/password → token, or an API key | Device code: the user approves a code at app.tofa.tv/link (OAuth device flow, 30-day token + refresh). Or an admin API key (direct connection only, not through tofa's relay) |
| **Find servers** | From the plex.tv account | Address typed in (local network discovery possible later) | Address typed in | `GET :33333/api/v1/auth/status` gives the server id |
| **TV libraries** | `/library/sections` | `/Library/VirtualFolders` (type `tvshows`) | Same as Jellyfin, under `/emby` | `GET /api/v1/libraries` |
| **Shows / episodes, with TMDB/TVDB IDs** | Yes | `/Items?IncludeItemTypes=Episode&Recursive=true&Fields=Path,ProviderIds` (paged) | Same | `/api/v1/media/files?library_id=…` (0.13+), `provider_ids` per item |
| **File path** (for frame grabs) | Yes | Yes (`Path`) | Yes | **Unconfirmed** |
| **Read the current episode picture** (backup) | Yes | `GET /Items/{id}/Images/Primary` | Same | `GET /api/v1/media/{id}/artwork`, **episodes unconfirmed** |
| **Upload a card** | Yes | `POST /Items/{id}/Images/Primary` (base64 body) | Same | `POST /api/v1/media/{id}/artwork/upload`, **episode stills unconfirmed** |
| **Lock it** | Locks just the thumbnail field | Only the **whole item** (`LockData`), so **FrameTxt doesn't lock** (decided) | Same as Jellyfin: not locked | `POST /api/v1/media/{id}/lock` ("metadata fields"; whether it covers artwork is unconfirmed) |
| **Notice a change** | Compare pictures (`check_applied`) | Cheap: the `ImageTags.Primary` tag changes whenever the picture does | Same | Unknown; compare pictures |
| **Other picture choices** (Plex stills today) | `/posters` | `/Items/{id}/RemoteImages?type=Primary` (TMDB/TVDB images the server knows of) | Same | `GET /api/v1/media/{id}/artwork` |
| **New-episode webhook** | Plex Pass, `library.new` | Needs the Webhook plugin ("Item Added") | Built in (Settings → Webhooks, `library.new`); may need Emby Premiere | Webhooks exist (`/api/v1/notifications/webhooks`). Event list unverified. Also has a WebSocket feed |
| **Reads `-thumb.jpg` next to the video** | Only with local assets on | Yes (and can *write* one itself if "Save artwork into media folders" is on) | Yes | Yes: `Show S01E01-thumb.jpg`, picked up within a minute, but a choice made in the tofa app wins over the file |

Takeaways:

- **Jellyfin and Emby are one adapter.** Emby is Jellyfin's ancestor, so the API is nearly the same: the paths sit
  under `/emby` and auth uses the `X-Emby-Token` header. Build Jellyfin first, then make Emby a variant of it.
- **Jellyfin/Emby: cards aren't locked (decided Dexter, Dec 2, 2026).** These servers can only lock a whole
  episode, which would also freeze its title. Instead, FrameTxt sends the card and leaves the episode unlocked. It
  relies on the change check, which is cheap here because the picture's tag changes whenever the picture does.
  An ordinary metadata refresh only fills in missing pictures, so the card stays. A refresh with "Replace existing
  images" (or another app) replaces it. The next sync then notices, and the same rules as Plex apply: the card goes
  back to Review as stale, and if it's replaced again after being sent again it's `taken_over`. Restore puts the
  original back (or removes the picture if there was none) and has nothing to unlock. Settings → Media servers says
  in one line: "Jellyfin can't lock just the picture, so FrameTxt checks after each sync and tells you if a card
  was replaced."
- **Tofa is the unknown.** Its API is beta, and nothing confirms that episode stills can be uploaded or locked.
  It does read `-thumb.jpg` files. **Plan: start Tofa on files next to the video plus read-only API (the episode
  list), then add uploading once tested on a real Tofa server.** Feature-detect with `GET /api/v1/system/info`.
- **Jellyfin's "Save artwork into media folders"** makes Jellyfin write the card next to the video itself. If
  FrameTxt also saves `-thumb.jpg` there, the two writes collide. When a server is connected directly, FrameTxt
  shouldn't also write files for it.

---

## 3. Backend changes

### 3.1 One interface, four adapters

A new package, `backend/app/servers/`:

```
servers/
  base.py        MediaServer protocol + Capabilities + shared dataclasses (Library/Show/Episode info)
  plex.py        wraps today's plex/client.py + plex/account.py (moved, not rewritten)
  jellyfin.py    Jellyfin + Emby (flavour flag: path prefix, auth header, webhook payload)
  tofa.py        device-code sign-in, read API; upload behind a capability check
  registry.py    kind -> adapter; client_for(db, server) replaces plex_service.client_for
```

What every adapter provides:

| Method | Used by |
| --- | --- |
| `identity()` → id, name, version | setup, About, "Change server" |
| `tv_libraries()`, `shows(lib)`, `episodes(lib)` | `sync.py` |
| `show_poster(show)` | `style_auto.py`, `theme.py` (poster colour, reading the poster) |
| `episode_picture(ep)` → bytes, `picture_tag(ep)` | backup, `check_applied` |
| `picture_choices(ep)` | editor "Plex stills" → "Server stills" |
| `upload_picture(ep, jpeg)`, `set_lock(ep, bool)`, `clear_picture(ep)` | `plex_apply.py` → `send.py` |
| `what_replaced(ep)` | taken_over / stale wording |
| `parse_webhook(body)` | `api_webhook.py` |
| `capabilities` | UI: can_lock, lock_is_whole_item, has_choices, has_webhook, has_paths, can_upload |

Each adapter's capabilities drive the UI: a button the server can't support is hidden or says why. The UI never
checks `kind == "plex"` directly.

### 3.2 Database (one migration, foreign keys off, covered by `test_upgrading_keeps_cards`)

| Today | Becomes | Note |
| --- | --- | --- |
| `plex_server` | `media_server` + `kind` (`plex`/`jellyfin`/`emby`/`tofa`), `role` (`source`/`destination`, for option B), `auth` (encrypted JSON: token, refresh token, user id, expiry), `path_prefix` | Existing row becomes `kind=plex, role=source` |
| `library.plex_key` | `library.remote_key` | |
| `show.rating_key` (unique) | `show.remote_id`, unique per `(server, remote_id)` | |
| `episode.rating_key`, `plex_thumb_url`, `thumb_locked`, `original_thumb_asset_id` | Move to a new **`episode_link`** table: `episode_id, server_id, remote_id, picture_ref, picture_tag, locked, original_asset_id, sent_version_id, sent_at, state (sent/stale/taken_over/failed), error` | One row per episode per server. With option A there is exactly one; with B, one per destination |
| `card.applied_version_id / applied_at / applied_thumb_url` | Read from `episode_link` | `card.status` stays as an overall status (`applied` = sent to every connected server it should go to) |
| `episode.kometa_overlay` | Stays; only Plex fills it | |
| Settings `plex.*`, `media.plex_prefix`, `stills.use_plex`, `stills.prefer=plex`, `webhook.*` | `server.*` per server where it's per server (prefix, webhook code); `stills.use_server`, `stills.prefer=server` | Old keys read once and migrated |
| `still.source = "plex"` | `"server"` (+ `server_id`) | Old rows keep `plex`; the label comes from the server's kind |

`Job` types `apply`/`restore` take a `server_id` in `opts`. History events get `server` in `details`.

### 3.3 Module by module

- **`sync.py`**: loops over the source server's enabled libraries through the adapter. `queue_new_episodes` stays.
  With option B, after the source sync each destination is synced lightly to match episodes (IDs, then path).
  Unmatched episodes are listed, not guessed.
- **`plex_apply.py` → `send.py`**: same steps (back up the original → upload → lock → record), per `episode_link`.
  Restore: put the original back, or `clear_picture` if there was none (Jellyfin/Emby may have had no picture),
  then unlock. `check_applied` uses the picture tag when the server has one and compares pictures otherwise. The
  `taken_over` rules are unchanged, per server.
- **`stills.py` / `pipeline.py`**: "plex" as a source becomes "the source server". Order and fallbacks unchanged.
  `fetch_plex_choices` → `fetch_server_choices`. The flag text says the server's name ("Jellyfin's thumbnail was
  used").
- **`media.py`**: the path prefix is per server (Plex sees `/data/tv`, Jellyfin `/media/tv`). Auto-detect works the
  same way.
- **`local_thumbs.py`**: becomes "Files next to the video" (for Kodi, and for any server not connected directly). It
  skips servers that are connected directly, and warns when Jellyfin's "Save artwork into media folders" is on.
- **`api_webhook.py`**: `/api/servers/{id}/webhook?code=…`, with `/api/plex/webhook` kept working. Each adapter
  parses its own payload. The ~20 s wait and the "sync once more" behaviour are unchanged.
- **`api_plex.py`** → `api_servers.py`: list, connect (per-kind flows), test, change, remove, libraries, check now.
  `main.OPEN` gets only the new webhook route.
- **`about.py`**: one line per server (kind, version, address, last sync). "Copy for a bug report" includes them.
- **Retry failed**: the 401 skip becomes per server ("Jellyfin needs signing in again").

### 3.4 Tests

- `tests/fakejellyfin.py` (with an Emby flavour) and `tests/faketofa.py`, alongside `fakeplex.py`. The existing
  Plex tests run unchanged against the Plex adapter: that's the gate for step 0.
- One shared adapter test suite run against each fake: list, back up, upload, lock, restore, notice a change.
- Migration test: an old database with Plex cards upgrades with every card, version and sent state intact.

---

## 4. UI changes (screens in the Paper file)

General rule: **say the server's kind, not "Plex"**: "Send to Jellyfin", "Jellyfin now", "On Jellyfin". The
server's own name ("Basement NAS") goes only where it tells servers apart (Settings, About). With option B,
buttons that send say "Send" and a small line says where to ("to Plex and Jellyfin").

| Screen (Paper artboard) | Today | Change |
| --- | --- | --- |
| **Setup** step 2 "Connect Plex" | Plex sign-in or address + token | "Connect your media server": four tiles (Plex, Jellyfin, Emby, Tofa). Each opens its own flow: Plex as today; Jellyfin: address, then Quick Connect code (preferred) or username/password; Emby: address + username/password or API key; Tofa: address, then "Approve this code at app.tofa.tv/link". The password goes straight to the server and is never stored |
| Setup "Pick your server" | Plex only | Plex only (from the account). Skipped for the others |
| Setup "Your media folder" | One Plex path prefix | Same, per server. Auto-detected from the server's file paths. Tofa without paths: "Frame grabs need file paths; Tofa doesn't give them yet" |
| **Settings → Connections → Plex** | One Plex server + libraries table | **"Media servers"**: one card per server (kind icon, name, address, version, status dot, "Change", "Remove"), its TV libraries table (Included / Spoiler-safe / Auto-send) under it, "Check now". Option B adds "+ Add a server" and a Source / Also sends to label per server |
| **Settings → Other media servers** | Save `-thumb.jpg` toggle | Renamed **"Files next to the video"** ("for Kodi, or a server FrameTxt isn't connected to"). Notes which connected servers it skips |
| Settings → New episodes | Plex webhook address | One webhook block per server, with setup steps per kind (Jellyfin: install the Webhook plugin; Emby: Settings → Webhooks) |
| Settings → Stills | "Use Plex's current thumbnails" | "Use the server's current thumbnails" |
| Settings → About | Plex line | One line per server |
| **Library** | "Plex synced 28 min ago", "Sync with Plex" | "Jellyfin synced …", "Sync". Option B: library tabs are the source's only |
| **Show** | "IN PLEX · TV SHOWS", "2 sent to Plex" | "IN JELLYFIN · TV SHOWS", "2 sent". Hover shows per server |
| **Card editor / Review** | "Send to Plex", "Plex now" inset, "Hide Plex now" | Server name in each. Option B: the "now" inset has a small switch per server; Send sends to all |
| Ready to send, History, Logs, Queue | "Plex" in copy | Server name; History filter by server (B) |
| Storage and stats | Originals backed up | Per server count |

New states each screen needs: *server needs signing in again*, *server can't lock* (Jellyfin/Emby wording),
*server can't take uploads yet* (Tofa → "saved next to the video instead").

---

## 5. Order of work

Each step is its own branch. Dexter tests each one before it merges.

| Step | What | Gate |
| --- | --- | --- |
| **0. Plex behind the interface** (built Dec 2, 2026, branch `media-servers-step0`) | `servers/` package (`base.py` interface and records, `plex.py` adapter, `current_server` / `client_for` / `save_server` / `refresh_libraries`; `plex_service.py` removed). Migration 0008: `plex_server` → `media_server` + `kind`, `machine_id` → `server_uid`, `library.plex_key` → `remote_key`, `show`/`episode.rating_key` → `remote_id`, `episode.plex_thumb_url` → `server_thumb`. No visible change. **Left for step 1:** the `episode_link` table (not needed with one server; it comes with step 4), settings keys (`media.plex_prefix`, `stills.use_plex`), `still.source = "plex"`, event names, API routes under `/api/plex/…`, and all wording | Full test suite passes (232, Docker) ✓; a copy of Dexter's database upgraded 0007 → 0008 with every row kept (45 sent cards, 17,819 episodes) ✓; **still to check by Dexter:** run it against his Plex, send a card, Refresh All Metadata |
| **1. Jellyfin** (1a built Dec 2, 2026, branch `media-servers-step1-jellyfin`: `servers/jellyfin.py` (read libraries/shows/episodes, pictures by tag, upload, clear, no lock; sign-in by password or Quick Connect, admin only), `tests/fakejellyfin.py`, `tests/test_jellyfin.py`; send/restore follow `capabilities.can_lock` and clear the picture on Restore when there was none. Server stills (`has_choices`) off for Jellyfin for now. **1b built Dec 2, 2026** (branch `media-servers-step1b-connect`): `api_servers.py` with `POST /api/servers/jellyfin/check`, `/password`, `/api-key`, `/quick-connect`, `/quick-connect/finish`; `/api/status` gives the server's `kind` and `label`. Connecting a different server than the connected one is refused with 409 and what it would delete (`servers.replacing`) unless `replace: true`; Plex's routes do the same when Jellyfin is connected (another Plex server still replaces silently, as before). Internal names (settings keys, `still.source = "plex"`, event names, `/api/plex/…` routes) stay as they are: nobody sees them. **1c built Dec 2, 2026** (branch `media-servers-step1c-ui`, from the Paper round): Setup step 2 is "Connect your media server" (Plex / Jellyfin; Emby and Tofa shown as coming soon), `pages/SetupJellyfin.tsx` (address check, Quick Connect code / password / API key), `ReplaceServerDialog.tsx` (says what goes; a "yes" holds for that server while Setup is open; Quick Connect asks before making a code). Settings → Plex is now **Media server** (`/settings/server`, old link redirects) and words itself for the connected server; "Other media servers" is **Files next to the video**. `/api/status` adds `server.can_lock` (`servers.capabilities_of`); Plex's connect routes take `replace` too. Tried in a throwaway container against the tests' fake Jellyfin and fake Plex, not a real Jellyfin yet. **1d built Dec 2, 2026** (branch `media-servers-step1d-webhook`): `POST /api/servers/webhook?code=…` (open, no header, same code and on/off as Plex's) for Jellyfin's Webhook plugin (Generic destination, "Send All Properties"; `NotificationType: ItemAdded` and `ItemType` Episode/Season/Series start the usual delayed sync). Each adapter parses its own payload (`plex.parse_webhook`, `jellyfin.parse_webhook` → `WebhookEvent`); either address takes either kind, and a call from a kind of server that isn't connected is noted as `other_server` and ignored. Calls aren't matched by server id (a format mismatch would silently drop every call). Settings → New episodes shows the connected server's address and steps (labels checked against the plugin's settings page). Setting keys stay `webhook.*`. **Next:** try 1a–1d on a real Jellyfin (Docker), then keeping cards when switching servers. Keeping cards when switching servers (§1) is its own piece of work after 1c) | Adapter, setup flow (Quick Connect + password + API key), Settings → Media servers, send / lock / restore / change check, webhook plugin | Lay out and send a season on a real Jellyfin (Docker); cards survive an ordinary metadata refresh; after "Replace existing images" the next sync puts those cards back in Review as stale; Restore brings back the original |
| **2. Emby** (built Dec 3, 2026, branch `media-servers-step2-emby`: `servers/emby.py` is the Jellyfin client with Emby's name and picture tags (they carry an underscore); the Jellyfin functions take `product` so messages name the server. `/api/servers/{kind}/check`, `/password`, `/api-key` serve both; Quick Connect stays Jellyfin-only. Jellyfin and Emby are told apart by `ProductName` in /System/Info/Public (Emby has none), and each check says when the address is the other one. A 500 on a picture change says Emby can't replace the picture file next to the video (read-only media folder). Webhooks: Emby's Notifications → Webhooks, JSON or multipart (any JSON part). Setup offers Emby (password or API key); Settings → New episodes has Emby's steps. Tried on a real Emby 4.10 in Docker: connect with a password, sync 148 episodes, lay out and send two cards (not locked), a second sync keeps them, Restore; Emby's test notification reaches FrameTxt both ways. **Still to check by Dexter:** Emby's menu names in the steps (Notifications → Add Notification, Api Keys), a real "New Media Added" call, and whether Emby needs Premiere for it) | Flavour of the Jellyfin adapter, built-in webhooks | Same gate on a real Emby |
| **3. Tofa** (built Dec 3, 2026, branch `media-servers-step3-tofa`, against a real Tofa 0.14.0 in Docker claimed by Dexter. The API docs list routes without fields; the fields and the episode-picture calls were read off the server and Tofa's own web app. `servers/tofa.py`: API key only (`Authorization: Bearer`, needs "Metadata and artwork edits" access and a direct address; the device code is left for later). Episodes come inside the show (`GET /api/v1/media/{show}`); TVDB ids only from `/media/files`; episode ids are `{show}/{episode}` because the picture calls need both. Pictures are `images/stills/…` paths, downloaded from `/cache/{path}`. Sending uploads (`POST /media/{show}/artwork/upload?type=still&episode_id=…`), which Tofa selects at once; **Restore deletes the card's upload** (new `capabilities.removes_upload` / `remove_upload`) and Tofa falls back to the file next to the video or its own picture, so nothing is uploaded back; sending again after a change deletes the card's earlier upload. Not locked (Tofa's locks are for metadata fields). Server stills on (`has_choices`: Tofa's own, the local file, uploads). Webhooks: Settings → Notifications → Add destination → Any URL, "New episodes" (`episode.imported`, JSON with `event`, `data`, `server` and an `x-tofa-event` header; a real call arrived about 90 s after the import). Setup offers Tofa (API key); Settings → New episodes has Tofa's steps. `tests/faketofa.py`, `tests/test_tofa.py`) | Read API, upload, Restore by deleting the upload, webhook | Tofa shows the card; Restore puts the original back |
| **4. Several servers (option B)** (built Dec 3, 2026, branch `media-servers-step4-several`; Dexter chose "Full B": each server keeps its own sent state, backup and change check). One server is the **main** one (`media_server.role = "main"`): the only source of libraries, shows, posters and stills, and its sent state stays on `episode` / `card` as before. Others are `extra` (migration 0009: `role`, table `episode_link`): no libraries of their own. On each sync, after the main server, each other server is read in full and its episodes are matched to FrameTxt's (`switch.Matcher`, shared with switching servers: TMDB / TVDB / IMDb id, then title and year; episodes by season and number, then file name) into `episode_link` (`servers/links.py`). One Send goes to the main server, then every other server that has the episode, each with its own backup of the original (`link.original_asset_id`), lock where it can (Plex), and Tofa's earlier upload removed; the main upload is skipped when it already shows that version. A problem with another server stays on its link (`failed`, `error`) and never fails the job. Change check per server: replaced → link `stale` and the card back to Review; replaced again → that link `taken_over` (only sent there by hand), the card stays as it was. Restore puts the original back everywhere. API: the connect routes and `/api/plex/manual` take `extra: true`; `GET /api/servers`, `DELETE /api/servers/{id}` (cards stay there), `POST /api/servers/{id}/send` (cards already on the main server that this one hasn't got); `/api/status` lists `extras`; card detail has `servers`. UI: Settings → Media server → **Also send to** (+ Add a server: Jellyfin, Emby, Tofa, or Plex by address and token; Send N cards; Remove), and an "Also on" line in the card editor. Webhooks still only matter from the main server. `tests/test_several_servers.py` (Plex main + Tofa and Jellyfin) | Destinations, episode matching, per-server send state, "+ Add a server" | Plex + Jellyfin on the same files: one Send reaches both; one server replacing a card marks only that one stale |
| **6. What's missing on other servers** (planned Dec 4, 2026, after v1.7.0; **built Dec 4, 2026**, branch `media-servers-missing`: migration 0011 makes `episode_link` one row per item there (`server_id`, `remote_id` unique; an episode can have several); `links.update_links` finds every copy of a show there (`_Catalog.copies`: same TMDB / TVDB / IMDb id), ranks FrameTxt's copies per item (has a card, then not a 4K library (`LIB_4K`), then library name), moves an item's link to the winner (state kept as "sent" with no version, so it's sent again; the backup stays), and saves `servers.{id}.missing`; hand matches in `servers.{id}.matches`. At sync, items new since the last sync (not on a server's first sync) get cards already on the main server, up to `LATE_LIMIT` (50) a sync; more wait for Send. API: `GET /api/servers/{id}/missing`, `GET …/shows?q=`, `PUT …/match`. UI: "See what's missing" under the server in Settings → Media server, with Match (search that server's shows); the editor's "Also on" says how many copies, or which library's card goes there. `tests/test_servers_missing.py`; `FakeTofa(four_k=True)`. Read against Dexter's Tofa (read-only): 23 shows in "4K TV Shows", every one a copy of a show in "TV Shows" or "Anime TV Shows"; Cupertino's two copies have 9 episodes each). Seen on Dexter's Plex (main) + Tofa, which share the media folders: "466 of 491 shows found", 3,182 cards on Plex but 3,113 on Tofa, and no way to tell which shows are missing or why. Causes found in the code: **(a)** a series in two main libraries (Plex TV and TV 4K) is two FrameTxt shows, but `Matcher` gives each show on the other server to one of them only (`taken`), so the second copy is never linked; **(b)** `episode_link` is one row per episode per server, so if the other server lists HD and 4K as separate items only one gets the card. **Checked Dec 4, 2026 on Dexter's Tofa (read-only):** its "TV Shows" and "4K TV Shows" libraries hold the same series as two shows (same `tmdb_id`), each with its own episode ids and its own `still_path`; each episode lists both libraries' files, which is how Tofa shows HD / 4K "versions" on one page. FrameTxt's cards (`images/stills/manual-…`) are on the TV copy only (Cupertino E01–E08); the 4K copy has none (Tofa's own still on E01, nothing on the rest); **(c)** an episode that reaches the other server after its card was sent to the main server is linked at the next sync but not sent (only counted in "Send N cards"); **(d)** "N of M shows found" counts every show, names none, and gives no reason or fix. **Plan:** 1. **Show what's missing:** the server's row in Settings → Media server opens a list of shows with cards not found there, each with a reason (no matching TMDB/TVDB/IMDb id there; a title two shows share; show found but these episodes not, by season and number or file name) and what to do ("fix the match in Tofa, then Sync"); show pages get a "Not on Tofa" note. Count only shows with cards. 2. **Match a show by hand:** pick the show on the other server from a search; kept across syncs. 3. **A series in two main libraries:** both copies match the same show there. **Decided (Dexter, Dec 4, 2026): the TV library's card wins**, not the 4K library's: the other server gets the card from the copy in the library that isn't 4K (when FrameTxt can't tell from the library names, the first library in Settings); the other copy's episodes show "the TV library's card goes to Tofa". 4. **Several versions there:** if a server lists HD and 4K as separate items, each gets the card (links per item; migration, `test_upgrading_keeps_cards`). Needed: Tofa lists them as separate items. Both copies get the TV library's card. 5. **Late arrivals:** at sync, an episode newly found on another server gets its card when that card is already sent to the main server (logged, in History); no button. 6. Tests with fake servers for each case | Missing list with reasons, match by hand, TV-over-4K rule, late arrivals sent | On Dexter's Plex + Tofa: the missing list names the shows and why; the 4K copies' episodes are covered by the TV cards; a new episode imported into Tofa after its card was sent gets it at the next sync |
| **5. Paper + docs** | Paper rounds for Setup and Settings → Media servers before steps 1 and 4; update `FrameTxt-Plan.md` decisions table, README, changelog | |

Rough size: step 0 is the biggest and riskiest because of the migration. Steps 1–2 together are about the same size
as Phase 4. Step 3 depends on Tofa's API. Step 4 is medium.

---

## 6. Things to decide or check

1. ~~One server or several~~ **Decided Dec 2, 2026: one server of any kind (A)**; several servers is later work (§1).
   **Order confirmed Dec 3, 2026:** keeping cards on switch → Dexter's real-server checks → Emby → B (step 4). Sized
   Dec 3 as about steps 1a–1d together; the risky parts are the `episode_link` migration and partly-sent states. A
   cheaper first cut is "copies": other servers get each Send with their own backup, only the main server is
   checked after syncs, one status plus "also on Jellyfin".
2. ~~Locking on Jellyfin/Emby~~ **Decided Dec 2, 2026: don't lock**; the change check after each sync catches
   replaced cards (§2).
3. **Test servers**: which of Jellyfin / Emby / Tofa can Dexter run against his library? Docker containers pointed
   at the same `/media` are enough.
4. ~~Tofa sign-in~~ **Dec 3, 2026: an admin API key** (direct connection). The device code (works through Tofa's
   relay) can come later if someone's Tofa isn't reachable directly.
5. **Name and pitch**: "redesigns Plex per-episode thumbnails" → "…for Plex, Jellyfin, Emby and Tofa"? The README
   and the About page change too.
6. **Movies?** Out of scope (FrameTxt is episode thumbnails only); noted so it isn't assumed.
7. **Kometa warning** stays Plex-only.

## Sources

- Tofa API reference and sign-in: https://docs.tofa.tv/api.html, https://docs.tofa.tv/use-the-api.html
- Tofa local artwork: https://docs.tofa.tv/add-your-own-artwork.html
- Jellyfin / Emby endpoints: from their published OpenAPI specs; recheck the version-specific details (Emby lock
  and webhook licensing) on real servers in steps 1–2.
