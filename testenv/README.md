# Test servers

Real Plex, Jellyfin, Emby and Tofa servers in Docker, with sample shows, to check that FrameTxt works with each. A real
[AURA](https://github.com/mediux-team/aura), to check what it does with artists' cards. And Dex, a small real sign-in
provider, to check single sign-on.
The normal tests (`backend/tests`) use fake servers. This is for what fakes can't show: a new server version, a
changed API, how a server really handles a picture.

The servers here are separate from your own, unless you ask for yours (below). Only Docker is needed.

## Start

From FrameTxt's top folder:

```bash
testenv/servers.sh up        # start the servers and AURA, make the sample videos and libraries, and start FrameTxt
testenv/servers.sh check     # send a card to each server and put it back, with artists' cards and without
testenv/servers.sh down      # stop the servers and this checkout's FrameTxt, keep the data
```

`up` and `check` build FrameTxt from this checkout each time. Add names for just some: `up jellyfin`, `check plex tofa`, `check aura`.
`testenv/servers.sh help` lists every command.

## What's shared

Every checkout and worktree on this computer uses the same servers, so there's one of each to set up, and one Tofa to claim.
They take turns: a second `check` waits and says what it's waiting for. Each worktree has its own FrameTxt and database.

What they share is in `~/.config/frametxt-testenv/`, outside the repo (`TESTENV_SHARED` picks another folder):

| | |
|---|---|
| `.env` | Settings, keys, and your own servers' addresses. `.env.example` says what can be in it |
| `data/` | The test Tofa's API key, AURA's settings, and an original picture while a check on your own servers runs |
| `media/` | The sample videos (about 125 MB) |

The first run makes it, and takes over the `.env`, Tofa key and videos from the main checkout's `testenv/` if they're there.

## The libraries

Every server has the same three. The first two are to try mapping libraries between servers with:

| Library | Folder | Shows |
|---|---|---|
| TV | `/media/TV` | Harbor Lights (3 episodes), Copper Canyon (2) |
| TV 4K | `/media/TV 4K` | Copper Canyon (2), as separate items. Only 4K by name: the videos are as small as the others |
| TV AURA | `/media/TV AURA` | Matlock (5), for the checks with AURA. Its videos are made up too, but AURA only knows real shows |

`up` adds the ones a server hasn't got, also to servers set up before there was one. `swap` uses TV and TV 4K, the checks with AURA only TV AURA, and the others only TV.

`up` says OK only when the server lists every episode above, in each library it has. While one is missing it tells the server to
scan (the test Tofa has to notice by itself), and after two minutes it fails and names what's missing. Other shows in these folders don't count.

## What a check does

For each server it connects, syncs, lays out a card, approves and sends it, and compares the picture the server
shows with the card. Then it syncs again (the card must still count as sent), replaces the picture as another app would
(the card must go back to Review), and restores (the first picture must be back). Last, `together` connects one main
server with the rest as other servers, sends one card to all of them and restores it. And `swap` maps TV and TV 4K on every
server, sends a different card to each, makes every server with a TV 4K the main one in turn (no picture may change by that),
and restores them all.

It uses its own empty FrameTxt, so the one in your browser stays as it is. If a check fails, FrameTxt's log is in
`testenv/data/logs/`. A server that isn't running or ready says `SKIPPED`, which is not a pass. One you ask for by name has to
be running.

## Artists' cards

`check` ends with two checks on a real AURA, or run only those with `check aura`. They use one real set of title cards from
MediUX, which has them for some of Matlock's episodes and not for others. It needs internet, but no MediUX account.

| Check | AURA's and FrameTxt's main server | What it looks at |
|---|---|---|
| `aura on plex` | Plex, with every other server that's up as another one | All of the list below |
| `aura on jellyfin` | Jellyfin alone, which can't say where a picture is from | The first three |

1. A set that's only saved in AURA covers nothing.
2. An artist's card that's showing covers its episode, and laying out, approving and sending the whole show leaves it and FrameTxt's card for it alone.
3. An episode without one gets FrameTxt's card.
4. The artist's card replaces a sent one: FrameTxt's steps aside, or asks in "Ask me each time".
5. Picking FrameTxt's card sends it, and Restore brings the artist's back, on every server.
6. With AURA down, what was known stays, also when the whole show is sent. With AURA off, artists' cards don't count, and FrameTxt's go over them.

FrameTxt only ever reads from AURA, and the check fails if it asks for anything else. Each check has an AURA of its own, empty
every time and removed afterwards, and puts every picture back. They use the newest AURA; `AURA_TAG` in the shared `.env` picks another.

If MediUX can't be reached they say `SKIPPED`, or fail if you asked for `aura` by name. If the set is gone or has changed
they always fail: choose another one in `artists.py`.

## Your own servers

`check` never touches these. `check home` does, on one episode. Put their addresses and keys in the shared `.env`, and the episode:

```bash
HOME_EPISODE="Harbor Lights S01E02"
HOME_PLEX_URL=http://192.168.1.10:32400
HOME_PLEX_TOKEN=...
```

`.env.example` has the names for Jellyfin, Emby and Tofa. Then:

```bash
testenv/servers.sh check home         # every server that's filled in
testenv/servers.sh check home plex    # just one
```

It sends a card to that episode, looks at it, and restores the original. FrameTxt reads only the library the episode is in.
Pick an episode without a card: on Plex, one with a locked picture is refused, because Restore would unlock it. Jellyfin, Emby
and Tofa don't say.

The original is saved in the shared folder first, and stays there until the server shows it again. If a check was cut off:

```bash
testenv/servers.sh put-back
```

On Plex the original comes back as an upload, and the card may stay among the episode's other pictures under Edit.

## Check an update

```bash
testenv/upgrade.sh          # the latest release to this checkout
testenv/upgrade.sh 2.3.1    # from that release
```

It makes an account on the published version, starts this checkout on the same data, and checks that the browser is still
signed in, the password works, the database is updated, and a sample card and an artist's card are still in it, with what was known about the artist's.
It doesn't try pictures or media servers.

## Keep a copy to try

`testenv/copy.sh` runs this checkout at <http://localhost:8790>, with your own servers if you connect them. Run it again
after changing code: it replaces the copy and keeps its database and pictures. The options are at the top of the script.
It uses the same port as the FrameTxt below, so stop one first or set `COPY_PORT`. Every test copy signs in to Plex as the same
device, so your account lists one "FrameTxt" for all of them.

## Try it by hand

After `up`, FrameTxt is at <http://localhost:8790>. One worktree's at a time: `up` says so if another has the port. Make an account, then connect servers with the address in the last column.

| Server | In your browser | Sign in | Address to give FrameTxt |
|---|---|---|---|
| Jellyfin | <http://localhost:18096> | `frametxt` / `frametxt-test` | `http://jellyfin:8096` |
| Emby | <http://localhost:18097> | `frametxt` / `frametxt-test` | `http://emby:8096` |
| Plex | <http://localhost:18400/web> | none | `http://172.31.79.10:32400`, any token (by hand) |
| Tofa | <http://localhost:13333> | your tofa.tv account | `http://tofa:33333` and the API key |

## Try artists' cards by hand

`up` also starts an AURA for you, set up with the test servers, at <http://localhost:13000> (password `frametxt-test`).
The checks don't touch what's saved in it. In FrameTxt, under **Settings → AURA**:

| Field | Value |
|---|---|
| Address | `http://aura:3000` |
| API key | `aura_frametxt-test` |

In AURA, open Matlock in TV AURA, choose a set and download its title cards. Then choose Check AURA now in FrameTxt. Not while a
check runs: it uses the same episodes, and puts back the pictures from before it started.

`up` gives AURA its settings again when they'd be different (other servers are running, or a key changed), in place of what you changed there. What's saved stays until `reset`.

## Single sign-on

[Dex](https://dexidp.io) runs at `http://localhost:5556/dex`, the same address for your browser and for FrameTxt.
FrameTxt's settings open once it has a media server, so this needs one too. Jellyfin is enough:

```bash
testenv/servers.sh up jellyfin    # FrameTxt starts with Dex
```

Open <http://localhost:8790> on this computer (Dex doesn't know any other address), make an account, and connect
Jellyfin as in the table above. Then go to **Settings → Sign-in and security → Single sign-on → Set up**:

| Field | Value |
|---|---|
| FrameTxt's address | `http://localhost:8790` (filled in already) |
| Name on the button | `Dex` |
| Issuer address | `http://localhost:5556/dex` |
| Client ID | `frametxt` |
| Client secret | `frametxt-test-secret` |

Both accounts at Dex have the password `frametxt-test`: `owner@example.com` and `guest@example.com`.

1. **Connect:** type your FrameTxt password, choose Save and connect, and sign in at Dex as `owner@example.com`.
   Settings says "Dex · connected".
2. **Sign in:** sign out, then Sign in with Dex as `owner@example.com`.
3. **Refuse:** sign out, then Sign in with Dex as `guest@example.com`. The sign-in page says that account can't open
   FrameTxt. After signing in with your password, Recent sign-ins has a "Refused guest@example.com" line.
4. **Disconnect:** the Dex button is gone from the sign-in page, and your password still works.

To see what happens when the provider is down, stop its container: `docker ps` has its name, which ends in `-dex-1`. The
accounts are in `dex.yaml`; after changing it, or a port in `.env`, run `down` and `up` again.

## Tofa

Tofa has to be claimed with a tofa.tv account, once for all worktrees:

```bash
testenv/servers.sh claim-tofa    # prints a link: open it, sign in and approve
```

It then adds all three libraries and makes an API key ("Metadata and artwork edits" access), saved in the shared folder as
`data/tofa.key`. That's also the key to give FrameTxt when you connect Tofa by hand. To use a key you made yourself (Tofa:
Settings → API → API keys), put it in the shared `.env` as `TOFA_API_KEY`.

That key can't add libraries or start a scan. Tofa notices new files by itself; when it doesn't, `up` says where to press Scan
now. If your Tofa was claimed before there was a TV 4K or a TV AURA, `up` says what to add by hand in Tofa.
Until then everything else works: `swap` uses Tofa only as another server, and the checks with AURA leave it out and say so.

Each claim adds a server to your Tofa account, so nothing else claims it or deletes the claim: `reset` keeps it. To claim it
again, run `testenv/servers.sh forget-tofa` and remove the old server from your account.

## Good to know

- **Plex** isn't signed in to an account. It then only answers private addresses, and only by IP address
  (`http://plex:32400` gets a 401). Signing in with Plex, and webhooks (Plex Pass), need your own server.
- **Plex pictures:** Plex downloads a video decoder from plex.tv before it can make its own. If that fails, `setup`
  gives the episodes a sample picture instead and says so.
- **Tofa's Restore** only takes away FrameTxt's own card. A picture another app uploaded since stays, so the check
  removes the one it uploaded itself.
- **Not checked by `check`:** single sign-on (by hand, above), webhooks,
  waiting for an artist, Kometa, TMDB stills, AI placement, and files next to the video.
- Passwords here are public. Keep the ports on your own machine (`TESTENV_BIND`).

## Start over

```bash
testenv/servers.sh reset
```

It deletes the data of the test Plex, Jellyfin, Emby and AURA and of this worktree's FrameTxt, and what worktrees that are gone left in
Docker. Tofa and the shared folder stay.
