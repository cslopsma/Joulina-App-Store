# Joulina Apps changelog

## 1.7.74

- Joulina now cleans up after itself: only the three newest backups per app are kept, and leftovers and oversized logs are removed every day.
- Settings shows how much storage each app uses, and lets you erase what a removed app left behind.

## 1.7.73

- The Store and all apps and add-ons now have a menu on phones and tablets, including a way back to the Home Assistant menu.

## 1.7.72

- Module updates now take effect immediately, also for modules that are in continuous use, without restarting Home Assistant.
- Updates no longer risk losing browser pairings, and rollback restores the most recent backup.
- Installed apps and add-ons keep working together without a GitHub connection.
- Core no longer contains product-specific code; products describe themselves in their own manifest.

## 1.7.71

- Reload legacy Home Assistant apps as part of installation or update, then keep capability dispatch independent of product versions.

## 1.7.70

- Superseded by `1.7.71`; skip this compensating release.

## 1.7.69

- Support secure, paired plugin update and diagnostic synchronization through the generic Core runtime endpoint.
- Avoid future Bridge plugin updates depending on add-on-specific Home Assistant routes.

## 1.7.68

- Refresh product panels automatically after live app updates.
- Avoid stale frontend code requiring an unnecessary Home Assistant cleanup or restart.

## 1.7.67

- Discover logs from every Joulina app and module through one generic contract.
- New products no longer require a Core update merely to appear in Core Logs.

## 1.7.66

- Show product-owned Tracking Bridge diagnostics in the Core Logs export.
- Keep Core, app, and module events together for one end-to-end troubleshooting timeline.

## 1.7.65

- Fix the desktop sidebar ending above the bottom by using the full dynamic Home Assistant panel viewport.
- Keep mobile navigation in normal document flow.

## 1.7.64

- Keep the Joulina sidebar stretched to the bottom of the available Home Assistant panel viewport.
- Preserve document scrolling on mobile and one internal content scroll on desktop.

## 1.7.63

- Fix Chromium Bridge pairing responses that were accepted by the runtime but lost in Home Assistant.
- Let Home Assistant own CORS response headers for the unauthenticated pairing endpoint.
- Replay pairing with the same correlation ID after a transient module-gateway disconnect.

## 1.7.62

- Add a dedicated Datatoestemming page directly below Toegang.
- Stabilize the shared product shell with one desktop content scroll container and mobile document scrolling.
- Fix Tracking's Chromium Bridge pairing status, permission route, offline state, and popup sizing.
- Show GitHub release changelogs in Home Assistant and before Core-store installations.

## 1.7.61

- Forward safe pairing token hash prefixes to Bridge runtime diagnostics without exposing the one-time token.
