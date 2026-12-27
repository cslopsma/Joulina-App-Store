# Changelog

## 1.2.0

- Separate official Joulina apps from custom private repositories in the catalog.
- Add a global GitHub access key with optional per-repository key overrides.
- Discover the installed app domain and launch path from its validated manifest.
- Add multiple custom repository management actions without duplicate App Store entries.
- Bundle the J logo as the official HACS brand icon.

## 1.1.0

- Replace the update entity and separate settings flow with one Joulina Apps panel backed by the App Store service layer.
- Add a responsive Apps view with install, update, release, status, and restart actions.
- Add an Access view for private repository and masked GitHub token management.
- Keep private credentials out of frontend responses, entity attributes, logs, and public files.
- Use Home Assistant's own font and responsive layout across desktop and mobile.

## 1.0.1

- Support clean installation when the private component directory is absent.
- Move installed-version file reads outside the Home Assistant event loop.
- Remove stale failed-install work directories automatically.
