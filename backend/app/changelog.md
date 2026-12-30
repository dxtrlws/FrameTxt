# What's new in FrameTxt

<!--
Shown in the app: the "What's new" window after an update, and Settings → About → Releases. The bold start of
a line is its headline there, so start every line with one.
Add an entry for every release (docs/RELEASE.md). Keep it short and plain: what people will notice.
Format: "## <version> · <date>", then "### New" / "### Fixed" / "### Changed", then "- " lines.
**bold** and `code` work inside a line; a line that ends with nothing else carries on the line above.
-->

## 3.0.1 · Dec 29, 2026

### Fixed
- **Lay out again in the card editor always asks before it uses AI.** With AI placement on, it could still send a request
  without asking, for example in a show you skip. A show's page asks too when AI placement was turned on in another tab.
- **A show's page stays when it can't be refreshed.** One failed refresh used to replace the whole page with an error. Now it
  tries again by itself while cards are being made, and has a Try again button otherwise.
- **A show with some artist's cards opens again.** With AURA on, its page could stay blank when other episodes had no card yet.
- **Library says when Approve or Stop skipping didn't work.** The reason is in the bar at the bottom.
- **Back and Forward work again after a card couldn't be opened.** The error used to stay on the next card.
- **Resetting a title style doesn't hold up everything else** while your media server is slow to send the poster.
  If the server doesn't answer, the style stays as it is and you can try again.

## 3.0.0 · Dec 29, 2026

### New
- **A new look for every screen.** FrameTxt is redesigned from sign-in to Settings, on computers, tablets and phones. Your cards,
  settings and servers stay as they are: there's nothing to set up again, and old bookmarks still work.
- **Quick search.** Press ⌘K on a Mac or Ctrl+K to find a show, a page or a setting, or to start something like a sync.
- **A bigger card editor.** The card fills the window, with the season on its left and the settings on its right. The title
  redraws as you type. On a phone the settings are along the bottom, with Approve in reach.
- **A smaller sidebar.** It can shrink to icons. On a phone it's a row of tabs along the bottom.

### Changed
- **Series review is on the show's page.** Tick and approve cards there, switch between the new cards and the originals, change
  their size, or show only the cards to check.
- **Queue and History are one page, Activity.** What failed comes first, with the reason and what to do about it.
- **Settings has 12 pages instead of 18.** Pages that belong together are one now, and no setting is gone. Files next to the
  video is in Media servers, for example, and Backups is in Storage and backups.
- **Title style keeps its previews in view** while you change the settings beside them.
- **FrameTxt asks in its own window** before it sends, replaces or deletes something, and says there what will happen.

### Fixed
- **Two more buttons say first how many AI requests they send.** Lay out again in the editor, and Use for all episodes in Title style, could send some
  without saying how many. The button that reads a show's poster now says it takes one or two.
- **Reading the poster doesn't lose its answer.** Changing a setting just before could throw the AI model's answer away.
- **Setup saves what you typed.** Going on without pressing Save dropped a TMDB key, AI model or media folder.
- **Your own title stays on the card.** After you saved one, the next edit could put the episode's title back.
- **Clicks show their result straight away.** A page could still show how things were just before, or say something was saved
  when it wasn't.
- **Shift-click ticks every card or show in between,** not only the first and the last.
- **No more half-drawn pictures.** A card's picture asked for twice at the same moment could be cut off, and stay that way.

## 2.6.0 · Dec 27, 2026

### New
- **No more black bars on cards.** FrameTxt cuts them off video frames, TMDB stills and your media server's pictures, on all
  four sides, so the picture fills the card. Pick a frame shows the frame that way too. The picture is zoomed in around
  the middle: a 4:3 one loses about a quarter of its height. Stills you upload stay exactly as they are.
- **Stills you already have are trimmed too.** After the update, a trimmed copy takes the place of each still with black
  bars. Your cards don't change until you pick one or lay them out again.
- **Sharper frames from 4K videos** that are wider or narrower than the card.

### Changed
- **Fresh TMDB stills switches the cards.** On a show's page, a new still on TMDB now goes on the card, even if another one
  scores higher. With nothing new, a card on another picture gets the best TMDB still, and one already on a TMDB still stays as
  it is. Cards you changed by hand and artists' cards are always left alone. Changed cards wait in Review. FrameTxt says how
  many changed, and marks the ones where no TMDB still has room for the text with Pick a still.

### Fixed
- **Only the card you approved is sent.** After a Restore, a Retry on the Queue page or a restart, a newer version waiting in
  Review could count as approved and go out with the next send.
- **Retry keeps your edits.** A layout that failed isn't tried again over a card you've changed since.
- **An edit isn't lost when the card gets busy as you save it.** FrameTxt now says so, and your changes stay in the editor.
- **Text keeps clear of faces on wide and 4:3 stills.** FrameTxt looked for faces on the whole picture, not on the part the card
  shows.
- **Freeing space keeps the stills your cards use.** A still you deleted, freed and then uploaded again could lose its file.

## 2.5.1 · Dec 27, 2026

### Fixed
- **Pictures you keep stay kept after Make main.** Pressing Retry on the Queue page, or sending or approving a card just as
  another server became the main one, could replace a picture you had chosen to keep there. Those cards now wait in Review.
- **Failed sends don't follow you to another main server.** Make main takes them off the Queue page. Cards you approved are
  still in Ready to send.
- **Sending works when AURA can't be reached.** After Make main, sending a card for an episode with an artist's card could fail.
- **Finish switching waits for the right server.** A call from the old main server could tick off the webhook step.
- **Library lists don't get mixed up.** Looking for new libraries just as the main server changed could show the old one's.
- **Artists' cards count as laid out.** The Library listed shows with only artists' cards as not laid out. There's a
  new filter there, With artist's cards, when some of your shows have them.
- **No stray scroll bar beside the season tabs** on a show's page.

### Changed
- **Redo all is now Lay out all again.** It says first how many cards you changed by hand it will replace. So do Fresh TMDB
  stills, and Lay out again for several shows.

## 2.5.0 · Dec 26, 2026

### New
- **Change a server without setting it up again.** Press **Edit** next to a server in Settings → Media servers to change
  its name, address, sign-in and libraries. A new address or sign-in needs your FrameTxt password.
- **Choose where each library gets its cards from.** Each library on your other servers can get cards from one of your
  main server's libraries, also when their names differ. FrameTxt suggests which go together by the shows they share.
  A library can also get no cards.
- **Make another server the main one.** Open it and choose **Make main**. FrameTxt first says how many cards are kept,
  need sending or are deleted. Both servers stay connected and keep their cards and originals. Afterwards, check each
  other server's libraries and press **Looks right**: it gets no cards until you do.
- **Server logos and libraries.** Settings → Media servers shows each server's logo and its own libraries.
- **Cards can follow a new default title style.** When you save Settings → Default title style, FrameTxt says how many of
  your cards it can lay out again. The ones already sent go out again without review. Cards you changed by hand, and shows
  with their own title style, stay as they are.

### Changed
- **Change server is gone.** Add the new server next to the old one, then choose Make main.
- **Library names don't decide anything.** When a show is in two of your main server's libraries, another server keeps the
  card it has, or gets the one from the library that shares the most shows with its own. Before, it was the one without "4K"
  in its name. Choose it yourself with Edit.

## 2.4.2 · Dec 26, 2026

### Fixed
- **Skip sign-in at home asks for your password.** Turning it on or off, or changing which networks count as home, now
  needs your FrameTxt password. Before, anyone it let in could change it without.
- **Logins in addresses are hidden.** If the address of a server or service has a user name and password in it, they now
  show as •••, also in History, the logs and the diagnostics file. If you shared a diagnostics file, settings file or log
  from 2.4.1 or earlier, change that password.

### Changed
- **Webhook addresses are hidden.** After you save a Webhook notification, only the server's name shows, because anyone
  who has the whole address could post there. It keeps working.
- **A new address needs its login again.** When you change an address that shows •••, type its user name and password
  too. New settings files have these logins only when you export them with keys, and if FrameTxt's own address has one,
  type it after pasting the webhook address in your media server.
- **Unreadable addresses are refused.** FrameTxt says so when an address you type doesn't look right, instead of failing.

## 2.4.1 · Dec 25, 2026

### Fixed
- **Backups, Start over and keys ask for your password.** Going back to a backup, starting over, and exporting your
  settings with keys and tokens now need your FrameTxt password. Before, anyone let in by Skip sign-in at home could do
  these without it. Forgot it? Run `frametxt reset-password`.
- **Saved keys stay at their own address.** Changing the address of an AI model, AURA or a notification service means
  typing its key again, also after importing a settings file. Before, FrameTxt would send the saved key to the new address.

## 2.4.0 · Dec 25, 2026

### New
- **Sign in with your own provider.** Connect Pocket ID, Authentik, Authelia, Keycloak or another OIDC provider in
  Settings → Sign-in and security. Only the one account you link can open FrameTxt, and your password keeps working.
- **See how each browser signed in.** Signed-in browsers and Recent sign-ins say whether it was with your provider or
  your password, and which accounts were refused.

### Changed
- **Settings files don't touch sign-in.** Skip sign-in at home is no longer saved in a settings file or changed by
  loading one, so a file can't let anyone in. Set it again yourself after moving to a new install.

## 2.3.1 · Dec 24, 2026

### Fixed
- **Cards Plex wouldn't take.** Sending a card no longer fails when Plex lists a picture for the episode but doesn't
  have it (a 404 error). If this happened to you, send the card again.
- **Restore when there was no picture before.** On Plex, Restore now takes FrameTxt's card off. Before, it stayed there
  although FrameTxt said it was restored. A picture you or another app chose since is left alone.
- **Your originals are safer.** FrameTxt never saves its own card as the original, for example when a card is sent
  again after a problem. It also keeps the older original until an artist's card is really saved.

## 2.3.0 · Dec 23, 2026

### New
- **Put the artist's cards back in one go.** After Ignore AURA for this show, Use AURA again offers to bring the
  artist's cards back on every server where FrameTxt's went over them.
- **Badges for artists' cards on every server.** Episodes with only an artist's card now show whether each server has
  it. The first check reads every picture, so it can take a while, and shows how far it is.

### Fixed
- **Restore on your other servers.** When FrameTxt's card went over an artist's card on Tofa, Jellyfin, Emby or a second
  Plex, Restore now brings the artist's card back there too. It also works when Tofa is your main server.
- **Restore can be tried again.** Restore stays available while any server still has FrameTxt's card, for example
  after a problem on one of them.
- **No more double titles.** FrameTxt no longer uses a picture that already has a title on it, such as an artist's
  card, another app's card or one saved next to the video, as the still for its own card. Lay out affected
  episodes again to fix them.
- **Artist card labels.** An episode no longer says "Artist card" right after you send FrameTxt's.

## 2.2.2 · Dec 23, 2026

### Fixed
- **Picking between an artist's card and FrameTxt's.** When AURA puts an artist's card back over one of yours, Review
  now shows both and asks which one to keep. Before, it only offered Approve, without saying which card that meant.
- **Artists' cards aren't replaced without asking.** Approving or sending in bulk, sending a show to another server and
  Retry failed skip episodes waiting for your pick. Editing FrameTxt's card doesn't count as picking it.
- **Restore to an artist's card.** When the original was the artist's card, the episode is an artist card right away
  instead of showing FrameTxt's as approved.
- **Counts and badges match your server.** An episode waiting for your pick shows the artist's card and counts as to
  review, not sent.

## 2.2.1 · Dec 22, 2026

### Fixed
- **Artists' cards on your other servers.** When AURA puts an artist's card on another server, such as Tofa, its badge
  now says "artist's card" instead of "changed there". Wrong badges fix themselves on the next sync.
- **Artists' cards stay put.** Sending cards in bulk, sending new ones by themselves and Restore no longer replace an
  artist's card on another server. To use FrameTxt's there, open the card and choose Use FrameTxt's card.

## 2.2.0 · Dec 22, 2026

### New
- **Artists' title cards from AURA come first.** If you use AURA, connect it in Settings → AURA. FrameTxt leaves
  episodes with an artist's card alone and fills in the ones they haven't made.
- **Give the artist time.** New episodes of a show with an AURA set wait 7 days before FrameTxt lays them out. Pick
  another wait, or none, in Settings → AURA.
- **The artist catches up.** When their card arrives it takes over and FrameTxt's is kept, so you can go back to it. Or
  choose Ask me each time and pick in Review.
- **See what's missing.** Library shows whose cards each show has, with a "with missing cards" filter and a Most
  missing sort.
- **Match the artist's cards.** FrameTxt can find a title style close to theirs with one request to your AI model.

## 2.1.0 · Dec 19, 2026

### New
- **Act on several shows at once.** In Library, Pick shows, tick the ones you want (Shift-click ticks a run), then lay
  them out, approve, send to your server, lay out again, skip them, or put the server's pictures back, all in one go.
  Each step says how many cards first.

## 2.0.3 · Dec 18, 2026

### Fixed
- **New this week ran off the edge of the screen.** It now fits the page in two rows, with Show all to see the rest. On a phone you still swipe through it.

## 2.0.2 · Dec 18, 2026

### Changed
- **One place for new episodes.** Settings → New episodes now asks what happens when a new episode arrives: do nothing, lay it out and wait for review, or lay it out and send it straight to your server (pick which libraries). Auto-send has moved there from Settings → Media server, and your settings carry over.

### Fixed
- **"Lay out again" could send a card without review.** In a library with auto-send on, any layout went straight to your server, even one you started in the card editor. Now only new episodes skip review; anything you lay out yourself waits in Review.

## 2.0.1 · Dec 18, 2026

### New
- **New episodes in Review.** A bar at the top of Review lists episodes of your laid-out shows that don't have a card yet, with Lay out to do them all at once. New shows from the last week are listed there too.
- **See new episodes from anywhere.** Library has a count in the sidebar, posters say "2 new", and a "with new episodes" filter shows just those shows.

### Fixed
- **New this week was empty after updating.** It now goes by when your media server added each episode, so it fills up on your next sync.
- **Going back to Library lost your place.** Back and the "← Library" link now return to where you were scrolled, with your search kept.

## 2.0.0 · Dec 18, 2026

### New
- **Review a whole season at once.** Press G in Review (or use the switch) to see every card of the season as tiles. Tick the ones that look right and approve them together; Shift-click ticks a run.
- **Real size preview.** Press R in the card editor to see the card as small as a phone list, a web episode list or a TV row, with a note when the text gets too small to read.
- **Skip a show or a season.** Skipped shows and seasons get no new cards, not even from a sync, and drop out of "Lay out" counts. Layouts already waiting are cancelled. Un-skip any time.
- **Pick a frame from the video.** "Pick a frame…" in the editor's Stills row lets you scrub through the episode and keep the exact moment you want. Spoiler-safe shows dim everything after the first third.
- **New this week in Library.** Episodes that arrived in the last 7 days, newest first, with their cards and status. Hide it if you don't want it.
- **Sort your shows.** A to Z, most to review, newest episodes first, or least laid out first. Remembered on each browser.
- **Compare versions.** Press C in the editor to see two versions of a card side by side or as a swipe, with a list of what changed, and put an older one back.

## 1.13.0 · Dec 18, 2026

### New
- **Notifications.** Settings → Notifications sends a message to Discord, Telegram, Pushover, ntfy, Gotify, email, Slack, Home Assistant, a webhook, or any service Apprise knows. Send a test before you save it.
- **Pick what sends a message.** New cards ready to review (one message per sync), something stopped working (and again when it's fixed), a new browser signing in from outside your home, a sent card replaced on your server, or a new version. Each message links back to the right page.

## 1.12.0 · Dec 16, 2026

### New
- **Settings → Schedules.** Pick when the sync runs (every 1, 3, 6 or 12 hours, once a day at a time you choose, or never) and when the daily backup is made. A backup missed while FrameTxt was off is made when it starts.
- **See who is signed in, and from where.** Settings → Sign-in and security shows each browser as a phone, tablet or computer, whether it's on your home network, and when it signs out by itself.
- **Recent sign-ins.** The last 30 days of sign-ins on the same page, wrong passwords included, so you can see if someone is guessing.
- **A heads-up when a new browser signs in from outside your home network.** A dot in Settings until you say it was you, or sign it out and change your password.
- **Accessibility.** Settings → Appearance: bigger text everywhere, less motion (it follows your device's setting to start with), and stronger contrast. Kept in each browser, like the theme.

### Fixed
- **History called your own sign-ins "Signed in with Plex".** It says Signed in now, and lists wrong passwords and new browsers too.

## 1.11.0 · Dec 16, 2026

### New
- **A light theme.** Settings → Appearance: Dark, Light or Match this device. It's kept in each browser, so your phone and laptop can differ. Cards look the same either way.
- **Pick how dates and times are shown.** Also in Appearance: the time zone (the server's to start with), Dec 15, 2026 / 15 Dec 2026 / 2026-12-15, and a 12- or 24-hour clock. History, Logs and About all follow it.
- **Settings → Health.** One row for each thing FrameTxt needs (media server, TMDB, AI model, media folder, database, disk space, background tasks), checked every half hour, with a way to fix each problem. A dot in Settings tells you when something needs a look.
- **Settings → Backups and data.** Go back to a database backup from the page (FrameTxt restarts by itself), save your settings and title styles to a file and load them on another install, put every original picture back on your server, or start over.
- **Help on Settings → About.** The keyboard shortcuts, what leaves your server and when, credits and the licence, and a diagnostics download to attach to a bug report, with keys and tokens taken out.

## 1.10.0 · Dec 15, 2026

### New
- **Releases on Settings → About.** The newest releases are listed under Version and updates: one that's out but not installed yet, the one you have, and the one before. Switch between Headlines and Everything, or open the full list.
- **See what's in an update before you install it.** When a new version is out, About shows the headlines of its release notes.

### Fixed
- **`code` inside a bold start showed backticks in What's new.** It shows as code now.

## 1.9.2 · Dec 15, 2026

### Fixed
- **On Docker Desktop (Mac, Windows), Skip sign-in at home let everyone in.** Docker Desktop makes every browser look like it's on your home network, so FrameTxt can't tell who is at home there. On Docker Desktop, everyone signs in now.
- **A flood of big or simultaneous sign-in requests could crash FrameTxt.** Requests have a size limit now, and sign-in checks run two at a time.

### Changed
- **A safer `docker-compose.yml`.** The container is read-only apart from its folders, keeps only the powers it needs to start, and is capped at 2 GB of memory and 2 CPU cores. Updating the image doesn't change your compose file: download the new one, or copy the new lines into yours. Lines for a reverse proxy are in it too, commented out.

## 1.9.1 · Dec 14, 2026

### Changed
- **Kometa and labels is now on the Media server page.** It's a section at the bottom of Settings → Media server, shown when you use Plex, instead of a page of its own. With it off you see just the switch.

### Fixed
- **Long episode titles in Series review ran into the next card in some browsers.** They now end in "…".

## 1.9.0 · Dec 8, 2026

### New
- **Kometa and labels.** If you use Kometa overlays with Plex, turn this on under Settings → Media server → Kometa and labels. Sending a card takes the `Overlay` label off and adds `FrameTxt`, so Kometa draws its badges on top of your card, or skips it if you prefer. Restore puts the labels back. "How it works" on that page explains it.
- **Kometa's badges don't send a card back to Review.** When Kometa redraws its badges on a card you sent, the card still counts as sent.

## 1.8.3 · Dec 7, 2026

### Fixed
- **Skip sign-in at home could still let in traffic from the internet over IPv6.** On a Docker network with IPv6, outside requests could arrive from the container's IPv6 gateway, and that counted as home. It doesn't now, and Docker's IPv6 range fc00::/7 is no longer a default home network.
- **Wrong passwords from home are slowed down again when Skip sign-in at home is off.** Since 1.8.2, a device at home could keep guessing by changing its address. The limit on your username is now lifted at home only when the skip is on.

## 1.8.2 · Dec 7, 2026

### Fixed
- **Skip sign-in at home let in traffic from the internet.** Behind Docker's port mapping, outside requests look as if they come from the container's own gateway, and that counted as home. It doesn't now, and Docker's usual 172.16.0.0/12 range is no longer a default home network. With Docker's bridge networking, sign in from home rather than relying on the skip.
- **Someone guessing your username from outside can't block sign-in at home.** The wrong tries from elsewhere no longer hold back sign-in from home.
- **A webhook code with non-ASCII characters got a server error.** It is now refused like any other wrong code.

## 1.8.1 · Dec 5, 2026

### Fixed
- **Webhook codes stayed out of Docker's log.** The address that new-episode webhooks use carries a secret code, and the container's request log printed it. Request lines are now off.
- **Cards saved next to a video.** A path from Plex with `..` in it could point outside the media folder. Those paths are now ignored.

## 1.8.0 · Dec 5, 2026

### New
- **FrameTxt on your phone and tablet.** Phones get tabs along the bottom (Library, Review, History, Settings), tablets a narrow bar of icons down the side. Every page fits a smaller screen.
- **Approve with your thumb.** On a phone, "Approve and next" sits just above the tabs, with buttons for the previous and next episode.

### Changed
- **Logs moved into Settings.** Find them under Settings → Logs; old links still work.

### Fixed
- **Approving the last card did nothing.** It now goes to the next card still waiting in the season, or to Review when the season is done, ready to send.

## 1.7.4 · Dec 5, 2026

### Changed
- **Cleaner sidebar.** The page you're on is marked with a short bar instead of a grey pill.
- **Simpler show page.** A show's actions are plain buttons with icons, and the season tabs are plain text with the open one underlined.

## 1.7.3 · Dec 4, 2026

### Changed
- **Cleaner episode pictures on a show's page.** The season and episode chip is gone from the picture (it's under the title), and with more than one server the "On Plex" chip is too: the server pills already say it.

## 1.7.2 · Dec 4, 2026

### New
- **See where each card is.** With more than one server, every episode on a show's page has a pill per server: sent, not sent, changed there, couldn't send, or not on that server. Click a problem pill to fix it there: send it, try again, sync, or match the show by hand.
- **One box per server with problems.** The top of a show's page says when a server is behind or a send didn't work, with one button to catch it up.
- **Keep theirs.** When something replaces a card on another server, you can keep that server's picture. FrameTxt stops checking and sending that episode there until you send ours again.

## 1.7.1 · Dec 4, 2026

### Fixed
- **4K copies on Tofa get cards too.** Tofa keeps a show's TV and 4K libraries as two shows, each with its own episode pictures. Every copy now gets the card, and Restore puts each one back.
- **The same show in a TV and a 4K library.** When FrameTxt has a series twice, the other server gets the TV library's card. The 4K episode says so instead of looking missing.
- **Episodes that arrive later.** An episode that reaches another server after its card was sent gets the card at the next sync.

### New
- **See what's missing.** Settings → Media server lists the shows with cards that weren't found on another server and why, with **Match** to pick the right show there by hand.

## 1.7.0 · Dec 4, 2026

### New
- **Jellyfin, Emby and Tofa.** Connect any of them instead of Plex: sign in with the server's address, then a password, an API key, or Jellyfin's Quick Connect code.
- **Send to several servers.** Run Plex and Jellyfin (or any mix) on the same files? Add the others in Settings → Media server → **Also send to**. Every card you send goes to all of them, and each keeps its own backup, so Restore puts every server's own picture back.
- **Changed on one server.** If something replaces a card on one server, only that server's copy goes back to review. Cards already there aren't sent again.
- **Switch servers and keep your work.** Connecting a different server finds your shows there and keeps their cards, versions and title styles. They just need sending again.

### Fixed
- **A card showing another show's picture.** After a library's cards were deleted, new cards could show an old card's picture from the browser's cache.
- **Why a card wasn't sent.** When a server refuses a card, the card and Settings say why (for example, Emby can't replace a picture file next to the video).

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
