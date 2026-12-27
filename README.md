# Joulina Apps

Public bootstrap Store for installing Joulina products from private repositories. This is the only public Joulina repository; Joulina-Tracking and helper repositories remain private.

This repository contains no tracker logic, Google authentication code, account keys, release assets, or private repository token. It provides one Home Assistant admin panel for catalog, private access, verification, installation, updates, and restart status.

## Interface

- **Apps** separates official Joulina apps from custom private repositories and provides one open/install/update action per app.
- **Toegang** stores one global masked GitHub access key, shows its expiry date and remaining days, and manages optional custom private repositories.
- The Store only returns safe metadata to the browser. Token contents and private app keys stay in Home Assistant.
- The old separate Joulina update entity is replaced by the App Store panel.

## Install

1. Download `joulina-apps.zip` from the latest Joulina App Store release.
2. Extract it into `/config/custom_components` so `joulina_app_store/manifest.json` exists.
3. Restart Home Assistant.
4. Open **Instellingen → Apps**, add **Joulina Apps**, and enter the GitHub read-only **Contents** access key.
5. **Joulina Apps** appears in the Home Assistant sidebar and becomes the only visible Joulina store.
6. Install or update official apps there. Required helpers are installed and started automatically.
7. Add optional private apps under **Toegang → Custom private repositories**.

## Access keys and sharing

- Select **Sleutel ophalen** for the required GitHub permissions and expiry-date instructions.
- The key expiry date is metadata entered from GitHub because GitHub does not expose a fine-grained token's expiry through the repository API.
- Expired keys are not used for release downloads.
- **Toegang aanvragen** opens a public request form. Requests are reviewed manually and never grant access or expose a key automatically.

## Security

- The GitHub token is stored in the Home Assistant config entry.
- The token is never exposed in entity attributes, logs, release files, or this public repository.
- App downloads require both a valid ZIP and matching `SHA256SUMS` asset.
- Asset URLs must belong to the configured `owner/repository` on `api.github.com`.
- ZIP paths are checked before extraction and the installed component is backed up before replacement.
- The downloaded manifest must identify a `joulina_` app domain and match the release tag.

## Separate responsibilities

The public App Store is maintained independently from private Joulina repositories. It reads official and custom private apps, supports clean first installs, and removes stale failed-install work directories automatically. Python/dependency changes still require the Home Assistant restart offered by the panel. The Store icon is bundled at `custom_components/joulina_app_store/brand/icon.png`.
