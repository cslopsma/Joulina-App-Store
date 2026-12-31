# Joulina Apps Core

Joulina Apps is the fixed Core layer for the ecosystem, delivered as a Home Assistant Apps/Supervisor container add-on. Core provides the App Store, installs and updates Home Assistant apps, resolves app capabilities and permissions, supervises app-owned runtime modules, and reports health. Every product above Core has its own repository and release lifecycle. It is not a HACS app.

The active product layers are Joulina Apps Core, Joulina Tracking, Joulina Floorplan, Joulina RoomControl, and the Joulina Chromium Bridge. Products above Core are installed, updated, and removed without restarting Home Assistant; only an update of Core itself restarts it, once. Tracking owns Google Find My authentication and server-side account state. Floorplan owns the drawn floor plans. RoomControl owns what happens with light in every room. The Chromium Bridge is a companion add-on with a browser plugin and handles only the normal-browser callback. Core contains no Chromium, noVNC, tracker, or Google-authentication runtime.

This repository contains no tracker logic, Google account flow, account keys, release assets, or private repository token. It provides one Home Assistant admin panel for catalog, private access, verification, installation, updates, and restart status.

## Interface

- **Apps** separates official Joulina apps from custom private repositories and provides one open/install/update action per app.
- The official app catalog lives in the private `cslopsma/Joulina-Catalog` repository and is fetched only with the read-only GitHub key configured under **Toegang**. Catalog updates need no Core release or Home Assistant restart.
- Apps declare versioned `joulina` contracts with capabilities, services, events, hard/optional requirements, and privacy permissions.
- The Store resolves providers, detects conflicts and cycles, installs dependencies first, and supports rollback to a verified backup.
- **Toegang** stores one global masked GitHub access key, shows its expiry date and remaining days, unlocks the private catalog, manages custom repositories, and authorizes scoped app-to-app data access. The key must include read-only Contents access to `Joulina-Catalog` and every private app repository being installed.
- The Store only returns safe metadata to the browser. Token contents and private app keys stay in Home Assistant.
- The old separate Joulina update entity is replaced by the App Store panel.

## Install

1. Open **Instellingen → Apps → Repositories**.
2. Add `https://github.com/cslopsma/Joulina-App-Store`.
3. Install the **Joulina Apps** add-on from the Home Assistant Apps store and start it once.
4. The add-on places the Joulina Apps integration under `/config/custom_components` and restarts Home Assistant once.
5. Open **Joulina Apps** from the Home Assistant sidebar or Apps panel.
6. Enter the GitHub read-only **Contents** key once in **Toegang**.
7. Install official or custom Joulina apps there.

The container add-on is updated through Home Assistant **Apps** and Supervisor whenever the Joulina Store changes. Core is not a Marketplace/HACS product. Supervisor shows the same version for the add-on and embedded Store, using `joulina_apps/CHANGELOG.md` in the update dialog. Installed Joulina apps, such as Tracking, are installed and updated from inside the Joulina Store panel.

For systems without the Home Assistant Apps/Supervisor runtime, `joulina-apps.zip` remains a manual bootstrap fallback.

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

## Inter-app communication

See [CONTRACTS.md](CONTRACTS.md) for the full capability, dependency, privacy, health, and rollback protocol. Apps communicate only through versioned Home Assistant services/events and do not import another app's internal Python code.

## Core releases

Keep every Core update in the matching version sections of both `CHANGELOG.md` and `joulina_apps/CHANGELOG.md`. The add-on-local changelog is shown by Home Assistant Supervisor in the container update dialog; the root changelog is exported into the GitHub release body.

```powershell
python scripts/export_release_notes.py 1.7.64 --output .release-notes.md
gh release create v1.7.64 --notes-file .release-notes.md
```

## Separate responsibilities

The public App Store is maintained independently from private Joulina repositories. It reads official and custom private apps, supports clean first installs, and removes stale failed-install work directories automatically. Product updates are activated live; the panel offers a Home Assistant restart only when a legacy adapter fails to load live. The Store icon is bundled at `custom_components/joulina_app_store/brand/icon.png`.
