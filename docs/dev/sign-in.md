# Sign-in and single sign-on

Words are in `GLOSSARY.md`, decisions in issue #99.

## Password sign-in

`auth.py` + `api_auth.py` + `cli.py`: one owner account, Argon2id, session cookie, home-network bypass (Skip sign-in at
home), `frametxt reset-password`. The guard (`auth.ENFORCE`) is off in most tests:
`conftest.signed_in_everywhere` says where it stays on.

Changes to the password, the provider or Skip sign-in at home (its networks, and turning it off, too) ask for the current
password with `api_auth.confirm_password`. So does what gets around it: going back to a backup, Start over, and the
settings file with keys (`api_data.py`). A new route that changes something has to be put in one of the two lists in
`tests/test_password_asked.py`: asks for the password, or doesn't.

Wrong tries count per address and per username. The username count is skipped at home, and in `confirm_password` also for
a browser that's signed in, so someone else's guesses never lock the owner out of turning Skip sign-in at home off.

## The provider's settings

`oidc.py` + `api_oidc.py`: Settings → Sign-in and security → Single sign-on, the one sign-in provider.

- Settings are under `oidc.`, never in the settings file (nor is anything under `auth.`: `data_io._left_out`).
- `check_issuer` allows `http://` only on private addresses.
- Provider errors are `ProviderError`: a plain message to the page, the reason to the log, and a short code when the
  browser comes back, turned into a sentence by `PROBLEMS` in `SettingsSingleSignOn.tsx` or `SignIn.tsx`.
- Single sign-on only works at the saved `oidc.address`. At another one the sign-in page goes to
  `<address>/?sign-in=start` (which starts right away) and setup saves, then goes on there. Never build an address from
  the request.

## The trip to the provider and back

`oidc_flow.py`: code flow with PKCE, for linking (`attempt.user_id` set) and signing in.

- Anyone can start a sign-in (`/api/auth/oidc/start` is open), so those are limited per address, at once, and in rows.
- An attempt (`sign_in_attempt`) is used up and committed before the provider is asked anything.
- Every check on the ID token is in `_signed_claims` / `_checked`.
- Linking also ends when the password changes meanwhile (`still_allowed`).
- `/api/auth/oidc/callback` is open, and only ever goes on to Settings or the sign-in page.
- Never log a code, a token or the provider's own words (except a refused account's label, which History names, and an
  issuer that doesn't match the saved one).

## Sessions and the link

- Both ways in start their session in `api_auth.let_in`; `auth_session.signed_in_with` says which it was. The session and
  its `signed_in` / `sign_in_refused` event keep the provider's name as it was then (`provider_name`, `provider`).
- Refusals have lines of their own in Recent sign-ins (`_recent`), so strangers can't push real sign-ins out.
- `linked_identity` is the owner's one identity: issuer and subject. The label is only shown.
- What ends the link: Disconnect (forgets the details too), another issuer or client ID, and `reset-password` (keeps the
  details). The first two sign out the browsers that came in with it, except the one in use.
- Whatever starts a session or a link after looking something up does it under `db.write_alone` (after a password check:
  `auth.still_holds`).

## Tests

`tests/fakeoidc.py` is the fake provider. The browser journeys in `frontend/journeys/` use it too, and Dex in
`testenv/README.md` is a real one to try by hand.
