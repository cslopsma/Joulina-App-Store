# Joulina Apps

Public HACS interface for installing Joulina products from private repositories. The internal service layer and repository remain named Joulina App Store.

This repository contains no tracker logic, Google authentication code, account keys, release assets, or private repository token. It provides one Home Assistant admin panel for catalog, private access, verification, installation, updates, and restart status.

## Interface

- **Apps** shows installed and available versions in one list with a single install or update action.
- **Toegang** manages the private repository and masked GitHub token in one place.
- The Store only returns safe metadata to the browser. Token contents and private app keys stay in Home Assistant.
- The old separate Joulina update entity is replaced by the App Store panel.

## Install

1. In HACS, add `https://github.com/cslopsma/Joulina-App-Store` as a custom integration repository.
2. Download **Joulina Apps** and restart Home Assistant.
3. Add the integration and enter the private repository `cslopsma/Joulina-Tracking`.
4. Enter a GitHub fine-grained personal access token limited to that repository with read-only **Contents** access.
5. Open **Joulina Apps** in the Home Assistant sidebar.
6. Install or update Joulina-Tracking from **Apps**.
7. Use the restart action shown after installation.

## Security

- The GitHub token is stored in the Home Assistant config entry.
- The token is never exposed in entity attributes, logs, release files, or this public repository.
- App downloads require both a valid ZIP and matching `SHA256SUMS` asset.
- Asset URLs must belong to the configured `owner/repository` on `api.github.com`.
- ZIP paths are checked before extraction and the installed component is backed up before replacement.
- The downloaded manifest must identify `joulina_tracking` and match the release tag.

## Separate responsibilities

HACS maintains this public App Store. The App Store reads private Joulina repositories independently, so an import or dependency failure in `joulina_tracking` cannot disable recovery or installation. It supports clean first installs after the target component was removed and removes stale failed-install work directories automatically. Python/dependency changes still require the Home Assistant restart offered by the panel.
