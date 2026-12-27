# Joulina Apps

Public HACS interface for installing Joulina products from private repositories. The internal service layer and repository remain named Joulina App Store.

This repository contains no tracker logic, Google authentication code, account keys, release assets, or private repository token. It provides one Home Assistant admin panel for catalog, private access, verification, installation, updates, and restart status.

## Interface

- **Apps** separates official Joulina apps from custom private repositories and provides one open/install/update action per app.
- **Toegang** stores one global masked GitHub access key, shows its expiry date and remaining days, and manages optional custom private repositories.
- The Store only returns safe metadata to the browser. Token contents and private app keys stay in Home Assistant.
- The old separate Joulina update entity is replaced by the App Store panel.

## Install

1. In HACS, add `https://github.com/cslopsma/Joulina-App-Store` as a custom integration repository.
2. Download **Joulina Apps** and restart Home Assistant.
3. Add the integration and enter a GitHub fine-grained access key with read-only **Contents** access to the private Joulina apps.
4. Open **Joulina Apps** in the Home Assistant sidebar.
5. Install or update an official app from **Apps**.
6. Add optional private apps under **Toegang → Custom private repositories**. A custom repository can reuse the global key or provide its own key.
7. Use the restart action shown after installation.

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

HACS maintains this public App Store. The Store reads official and custom private Joulina repositories independently, so an import or dependency failure in one app cannot disable recovery or installation. It supports clean first installs after the target component was removed and removes stale failed-install work directories automatically. Python/dependency changes still require the Home Assistant restart offered by the panel. The HACS icon is bundled at `custom_components/joulina_app_store/brand/icon.png`.
