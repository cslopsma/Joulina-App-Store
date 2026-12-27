# Joulina App Store

Public HACS App Store for installing Joulina products from private repositories.

This repository contains no tracker logic, Google authentication code, account keys, release assets, or private repository token. It only exposes a Home Assistant store entry that downloads and verifies the selected private app release.

## Install

1. In HACS, add `https://github.com/cslopsma/Joulina-App-Store` as a custom integration repository.
2. Download **Joulina App Store** and restart Home Assistant.
3. Add the integration and enter the private repository `cslopsma/Joulina-Tracking`.
4. Enter a GitHub fine-grained personal access token limited to that repository with read-only **Contents** access.
5. Open the Joulina-Tracking store entity and install the latest private release.
6. Restart Home Assistant.

## Security

- The GitHub token is stored in the Home Assistant config entry.
- The token is never exposed in entity attributes, logs, release files, or this public repository.
- App downloads require both a valid ZIP and matching `SHA256SUMS` asset.
- Asset URLs must belong to the configured `owner/repository` on `api.github.com`.
- ZIP paths are checked before extraction and the installed component is backed up before replacement.
- The downloaded manifest must identify `joulina_tracking` and match the release tag.

## Separate responsibilities

HACS maintains this public App Store. The App Store reads private Joulina repositories independently, so an import or dependency failure in `joulina_tracking` cannot disable recovery or installation. It supports clean first installs after the target component was removed and removes stale failed-install work directories automatically.
