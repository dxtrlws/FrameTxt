# Releasing FrameTxt

Images are published by `.github/workflows/release.yml` when a version tag is pushed. It runs the
tests, then builds `ghcr.io/dxtrlws/frametxt` for amd64 and arm64 and tags it with the version,
the minor version and `latest`.

## Checklist

1. **On `main`, everything merged,** each feature branch reviewed (`code-review` skill) before it was. `git pull` and check
   `docs/STATUS.md` is current, with a line for the release in `docs/local/history.md`.
2. **Checks pass locally:** `scripts/check.sh`
3. **Version:** set `__version__` in `backend/app/__init__.py` and `version` in `frontend/package.json`
   (and the two `version` lines at the top of `frontend/package-lock.json`) to the new version (e.g. `1.0.0`).
   **Changelog:** `backend/app/changelog.md` needs an entry for it, `## 1.0.0 · <date>`, short and plain. It's
   what the "What's new" window shows after people update, and Settings → About → Releases
   (`test_shipped_changelog_has_this_version` fails without it). An entry for a version that isn't out yet stays
   hidden. Commit: `Release 1.0.0`.
4. **Try the image:** `docker compose up -d --build` on a test machine; sign in, lay out a show, send
   one card to Plex, restore it. `testenv/upgrade.sh` checks the update from the latest release.
5. **Tag and push:** `git tag v1.0.0 && git push origin main v1.0.0`. Watch the "Release image" run in
   GitHub Actions.
6. **First release only:** in GitHub → Packages → frametxt → Package settings, set the visibility to
   **Public** so Unraid and `docker compose pull` can fetch it without signing in.
7. **Release notes:** GitHub → Releases → Draft a new release from the tag; list what changed and any
   steps people need (new settings, migrations run automatically). Start from the changelog entry. Settings →
   About reads the latest release from GitHub to tell people a new version is out, and shows the bold start of
   each `- ` line under its `### New` / `### Fixed` / `### Changed` headings before they update (other headings,
   sub-points and paragraphs stay on GitHub), so keep those headings.
8. **Check the published image:** `docker pull ghcr.io/dxtrlws/frametxt:1.0.0`, start it with the
   compose file from `main`, and open the web UI. `testenv/upgrade.sh <version before> ghcr.io/dxtrlws/frametxt:1.0.0`
   checks the update to it.

## Version numbers

`MAJOR.MINOR.PATCH`. Bump PATCH for fixes, MINOR for new features, MAJOR if an update needs people to
change their setup (volumes, required settings). Database migrations alone don't need a MAJOR bump:
they run on start.
