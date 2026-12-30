# FrameTxt: notes for Claude Code

Self-hosted Docker app that adds designed episode-title text to Plex per-episode thumbnails.
Owner: Dexter. Read `docs/STATUS.md` (where things stand) and `docs/FrameTxt-Plan.md`
(architecture and the locked decisions table) before changing behaviour. `docs/local/` has the longer notes `STATUS.md` links
to (history, what's still to test, designs, drafts that can't be public yet). Git ignores all of these: `.worktreeinclude`
copies them into a new worktree, and the real ones are in the main checkout, so changes to them go there.

## Finding your way

`backend/app/` is FastAPI, SQLAlchemy 2 and Alembic on SQLite; `frontend/src/` is React 19, Vite, TypeScript and Tailwind v4.
API routes are in `api.py` and one `api_<area>.py` per area. A backend module's docstring says what it does and why: read it before
changing the module, and keep it true. These have a page to read first:

- **How a card looks** (`pipeline.py`, `placement.py`, `stills.py`, `style*.py`, `theme.py`, `imaging/`, `frontend/src/card/`):
  `docs/dev/cards.md`.
- **Media servers** (`servers/`, `plex/client.py`, `plex_apply.py`, `kometa.py`, `local_thumbs.py`): `docs/dev/media-servers.md`,
  which has the check on real servers to run afterwards.
- **Artists' cards** (`aura.py`), **anything done in bulk** (lay out, approve, send) and **card statuses**: `docs/dev/aura.md`.
  Those must leave artists' cards alone.
- **Sign-in** (`auth.py`, `oidc*.py`, `cli.py`) and anything that changes how people sign in: `docs/dev/sign-in.md`.

Not obvious from the code:

- Sending without review (`worker._auto_apply`) is only for layouts a sync queued for new episodes, and sent cards
  laid out again for a new default title style (`follow_style.py`), never ones started by hand.
- History (`events.log`) is the short record for the user; the app log says *why* something happened.
- The phone and tablet layouts (`Sidebar.tsx`) are designed in Paper, page "09 Mobile and tablet".

## Commands

- First time in a clone or worktree: `scripts/setup.sh` (what the checks need, and the push hook). It needs to run outside a
  sandbox.
- Every check GitHub runs: `scripts/check.sh`, or some of them: `scripts/check.sh lint backend`. One line each, output only on
  failure. Run them all before saying something works. `pixels` and `browser` start Chromium, outside a sandbox too.
- One browser journey: `npm run test:browser -- saved-keys` in `frontend/`. A failed one leaves a screenshot in
  `frontend/journey-failures/`.
- Backend tests in Docker: `docker build -t frametxt:test . && docker run --rm -e PUID= frametxt:test sh -c "pip install -q pytest httpx pytest-xdist && pytest -q -n auto"`
  (`-e PUID=` keeps it root so pip can install. Not `docker compose run`: that container is read-only.)
- Real servers and a real sign-in provider (`testenv/servers.sh`, shared by every worktree), an update from a published version (`testenv/upgrade.sh`), and a copy to try by
  hand that keeps its data (`testenv/copy.sh`): `testenv/README.md`.
- Release: `docs/RELEASE.md`; pushing a `v*.*.*` tag publishes the image (ask Dexter first).
- Dev: `uvicorn app.main:app --reload --port 8789` in `backend/`; `npm run dev` in `frontend/`.

## Conventions

- Keep write transactions short: commit before any network call (TMDB, Plex, AI), or SQLite locks.
- Routes are plain `def`; one that takes a file gets it from `body.whole_body`. A new one is signed-in only: add it to
  `main.OPEN` only if it must work signed out. The tests make you list it: `test_password_asked.py` (does it ask for the
  password again?) or, for a GET, `test_routes.py` (does it only read?).
- Changes need the `X-FrameTxt: 1` header (the frontend's `api.ts` sends it; raw `fetch` calls must add `FRAMETXT_HEADER`).
- A saved key only goes to the address it was saved for: anything that tests, saves or imports another address asks for
  the key again (`tests/test_saved_keys.py`; a notification field that says where to send is `address=True`). After
  asking another server something, read what was saved again before writing (`db.write_alone_afresh`).
- A saved address can have a login in it (`http://me:password@nas`): pages, messages and logs get `addresses.shown`, and a
  form's address goes through `addresses.kept` before it's used.
- Any button that sends AI requests says how many first (e.g. Lay out all again with AI placement on).
- Tests use `tests/fakeplex.py` and `tests/fakehttp.py`; never call real services in tests.
- Migrations run with foreign keys off (`migrations/env.py`): a batch table rebuild with them on deletes every row
  pointing at that table. A new migration needs `test_upgrading_keeps_cards` to cover its revision.
- Pages use the shared parts in `frontend/src/ui.tsx`; shadcn/ui's, on Base UI, are underneath in `components/ui/`. Ask "are you sure?" with
  `confirm()` (`confirm.tsx`), never the browser's window.
- UI copy: short, plain English, no jargon.
- Violet (`artist` in the theme) always means "made by an artist"; green is FrameTxt's, amber is missing.
- Before every `git commit` and `git push`, run the `pii-secret-audit` skill. This repo is public. On BLOCK, stop and show Dexter the findings; don't commit or push until they're fixed and the audit has been run again.
  The push hook and GitHub also run `scripts/scan_secrets.py`, which only knows clear-cut patterns: passing it isn't the audit.
- Git: work on a feature branch. When it's finished, run the `code-review` skill on it (its standards are in
  `CODING_STANDARDS.md`), fix what it finds and review the fixes too, until a round finds no bugs. Then Dexter tests (below),
  then it merges to `main`. End commit messages with a `Co-Authored-By:` line for the model you are.
- Hand a change to the app over running, on real servers: `scripts/check.sh` only knows fake ones. Run
  `testenv/servers.sh up` and `testenv/servers.sh check`, leave the servers up, and give Dexter the address `up` printed and
  what to try there. It's ready to test when `check` passes and that page opens. If another worktree has the port, `up`
  says which: ask him before stopping it.

## Agent skills

### Issue tracker

Issues and specs are GitHub issues on `dxtrlws/FrameTxt` (public), through the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The default names: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
