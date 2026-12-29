# Changelog

## 1.7.74

- Coordinate storage for all products. Every update left a full copy of the previous version that was never removed; Core now keeps the three newest backups per product, and removes the rest, leftovers of interrupted installs, and oversized logs at startup, daily, and after every update.
- Show per product how much it stores under Settings, and let the user erase what a removed product left behind.
- Give modules `JOULINA_DATA_DIR` for data that must survive removal of the product.
- Add the `joulina_app_store/call_module` WebSocket command, so panels reach their own module without every payload being stored in the recorder database.

## 1.7.73

- Give the shared product shell a menu on phones and tablets. Below 520 px the navigation was hidden, so only the first page of the Store and every product could be opened.
- Open the menu from the top bar as a side panel; close it with a page choice, the close button, the backdrop, or Escape. It stays open while a product refreshes its page.
- Add access to the Home Assistant sidebar from that menu.
- Keep page content within the screen width in product panels on narrow screens.

## 1.7.72

- Replace a running on-demand module as soon as its files change. Modules kept alive by regular requests, such as a browser heartbeat, previously kept running their old code after an update.
- Wait for the request in progress before replacing a module, and never return a late reply to the next caller.
- Swap app files in one step and confirm a removal before deleting module state, so an update cannot erase browser pairings.
- Route capability calls from installed manifests, so installed products keep working together without a GitHub connection.
- Restore the most recent backup on rollback; versions such as `0.3.99` were previously chosen over `0.3.112`.
- Offer installed adapters an in-process runtime gateway, so secrets no longer pass through recorded service calls.
- Read launch paths, module descriptions, and dependency reasons from product manifests and remove all product-specific code from Core.
- Remove the unused embedded browser launcher and the old Tracking update entity that required a restart.

## 1.7.71

- Keep capability dispatch opaque and remove the per-call consumer version reconciliation introduced in `1.7.70`.
- Live-reload every updated legacy Home Assistant app once in the install lifecycle, so stale backend code cannot reach capability consumers later.

## 1.7.70

- Superseded by `1.7.71`; its per-call stale-consumer workaround is not required installation.

## Unreleased

- Nothing yet.

## 1.7.69

- Add a strict paired `plugin_sync` operation to the existing generic Core runtime endpoint.
- Let Core-runtime add-ons own future update metadata and diagnostic synchronization without registering legacy Home Assistant views.

## 1.7.68

- Refresh a legacy product's registered frontend after a successful live code reload.
- Call a product-owned `reload_frontend` service when available so updated panels no longer keep stale module URLs in memory.

## 1.7.67

- Generalize Core Logs so every new app/module can publish records without a Core code change.
- Discover app logs recursively under `.joulina_core/app-diagnostics` and accept `status.logs` with legacy `status.diagnostics` compatibility.
- Document the stable diagnostics contract for independent product releases.

## 1.7.66

- Aggregate product-owned diagnostic JSON files into Core Logs.
- Show Tracking Bridge readiness, plugin, heartbeat, and browser-session state alongside Core and Bridge runtime logs.

## 1.7.65

- Fix the desktop sidebar stopping one Home Assistant header-height above the bottom by using the full dynamic panel viewport.
- Keep the mobile sidebar in normal document flow with no forced viewport height.

## 1.7.64

- Keep the shared Joulina sidebar stretched to the bottom of the available Home Assistant panel viewport.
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

## 1.7.60

- Fix the Logs service `name 'time' is not defined` error so Core, supervisor, and module diagnostics load and export again.

## 1.7.59

- Add one-click export of all Joulina diagnostics into a single JSON bundle independent of active log filters.
- Recursively redact access tokens, pairing IDs, cookies, authorization, passwords, and secrets before the bundle reaches the UI.

## 1.7.58

- Add a dedicated Logs Store section above Settings for Core supervisor, installed runtime modules, and app-owned diagnostics.
- Support source/level filters, search, live refresh, and copying without exposing secret pairing material.

## 1.7.57

- Forward pairing correlation IDs to the Bridge runtime so plugin and add-on diagnostics can identify the same request safely.

## 1.7.56

- Start missing runtime modules on the first gateway call so live add-on updates cannot leave pairing unavailable.
- Distinguish invalid pairing codes from unavailable Bridge runtime and return persistent pairing IDs for verified live status.

## 1.7.55

- Show persistent install/update errors in the Store and display refresh progress without hiding local apps.
- Confirm updates with installed and target versions, report the completed version, and bound catalog network waits to 10 seconds.

## 1.7.54

- Rebuild the Store on the shared Joulina product shell with identical branding and smooth navigation.
- Discover and render installed products from local manifests without GitHub, a key, or internet; use catalog data only for enrichment and updates.
- Restore non-secret Store state immediately after restart and present catalog access as an optional connection rather than a blocking error.

## 1.7.53

- Add a shared Joulina product-shell template with consistent branding, navigation, responsive layout, and return-to-Core behavior.

## 1.7.52

- Support direct app, add-on, access, and settings views through product-owned navigation links.

## 1.7.51

- Select the stable repository ZIP when a GitHub release also contains a versioned duplicate.
- Distinguish real repository permission failures from temporary release metadata errors in app and add-on cards.

## 1.7.50

- Load the saved GitHub access key and local Store state immediately, then verify the private catalog asynchronously in the background.

## 1.7.49

- Show each runtime module's owning product and purpose in Settings, explicitly distinguishing Core hosting from product-owned business logic.

## 1.7.48

- Redesign Settings and Access labels around user meaning, with PID, autostart, and idle-stop moved into technical details.
- Clarify the separate roles of GitHub keys, expiry, runtime permissions, and custom repositories.

## 1.7.47

- Prevent completed install progress from remaining on screen by removing terminal records and showing a short-lived completion toast.
- Keep the last valid app/token state during background refresh failures and ignore stale out-of-order refresh responses.

## 1.7.46

- Use one live legacy lifecycle helper for first install, adapter updates, and rollback without re-running component-global panel/view registration.
- Base restart state on successful config-entry reactivation, clearing stale restart requests after live reload.

## 1.7.45

- Apply one persistent lifecycle invariant: restart is requested only after a real legacy unload/reload failure.
- Live reload adapter updates and rollbacks, remove legacy services/panels on uninstall, and clear stale restart state after every successful lifecycle action.

## 1.7.44

- Use Home Assistant's supported `ComponentSet.remove()` API after successful live uninstall cleanup.

## 1.7.43

- Live-unload legacy app config entries and clear Home Assistant loader caches before uninstalling files, avoiding a restart when unload succeeds.
- Request restart only when an actually loaded legacy adapter refuses to unload.

## 1.7.42

- Show action-specific restart messages after install, uninstall, or rollback instead of reusing an installation banner.
- Refresh runtime module status after lifecycle actions and label unreported supervisors as waiting for Core.

## 1.7.41

- Ask for optional add-ons inside the install confirmation, while required capability providers install automatically in dependency order.
- Keep product cards minimal and move technical capability/module/version diagnostics into Details.
- Do not report a catalog-versus-installed contract metadata difference as a runtime failure.

## 1.7.40

- Never include optional capability providers in automatic install order; show Install / Not now choices with the reason they are useful.
- Replace contract ambiguity with precise status and use in-tool confirmations instead of browser `confirm()` dialogs.

## 1.7.39

- Keep Joulina Apps as the only Home Assistant sidebar entry; app and add-on panels remain accessible only through Joulina navigation.

## 1.7.38

- Load newly installed legacy Home Assistant apps in the running process through Home Assistant's dependency-aware component setup, avoiding a first-install restart when live activation succeeds.
- Keep restart only as a fallback for integrations that cannot be loaded safely at runtime.

## 1.7.37

- Treat `joulina_addon` packages as fully Core-owned so install, update, rollback, and uninstall require no Home Assistant restart.
- Register and remove add-on panels live from package metadata, and expose generic runtime assets and pairing without product Python in HA.

## 1.7.36

- Add `joulina_core` packages that install outside Home Assistant `custom_components`, including first install, update, rollback, and uninstall without a HA restart.
- Discover Core-runtime modules and UI assets from `.joulina_core/apps` before legacy HA adapter packages.
- Add the Beheeracties toggle to the Add-ons view so installed Joulina add-ons expose rollback and uninstall controls.

## 1.7.35

- Classify app archives before installation so module, frontend, and release-version-only updates hot reload without a Home Assistant restart.
- Preserve restart requests for first installs and changes to loaded adapter Python, Home Assistant dependencies, or integration metadata.

## 1.7.34

- Enforce capability permissions when an optional provider is used, while keeping its absence from blocking app installation.

## 1.7.33

- Load derived Home Assistant entity platforms lazily only when a module publishes that category, avoiding invalid startup platform notifications.
- Clear stale restart state at startup and report unloaded app adapters separately from an actual restart request.

## 1.7.32

- Derive all Core entity platforms from Home Assistant's current `Platform` enum, including categories added in future HA versions.
- Add a generic, module-scoped device/entity registry with live create, update, and remove snapshots without Home Assistant restarts.

## 1.7.31

- Treat activation of newly installed Home Assistant adapter code as pending until the required restart instead of reporting a failed installation.
- Finish and clear the install progress display after a successful download and installation.

## 1.7.30

- Do not block app installation or updates on ungranted permissions for optional capabilities such as the Chromium Bridge.

## 1.7.29

- Distinguish valid catalog access from missing repository permissions for individual apps.
- Show an added-key state as `Repo-rechten aanvullen` instead of implying that no key exists.

## 1.7.28

- Keep installed apps openable without repository access and apply access errors only to installation or update actions.

## 1.7.27

- Allow Home Assistant to import Joulina panel JavaScript without requiring an HTTP authentication header that module loading does not provide.

## 1.7.26

- Serve the Joulina Store panel assets directly from Home Assistant so the panel remains available when the Core add-on process is unavailable.
- Start the Joulina Apps Core add-on automatically after host or Home Assistant restarts.

## 1.7.14

- Never delete the remembered Chromium auth profile automatically after restarts, updates, failures, idle stops, or successful completion.

## 1.7.13

- Reload browser module processes automatically when installed app code changes, while preserving the Chromium profile after technical failures.

## 1.7.12

- Preserve the local browser profile after failed module completion and clear it after successful auth completion.

## 1.7.11

- Keep noVNC alive after app-module errors and retry internal websockify startup races.

## 1.7.10

- Show the secured noVNC browser immediately while app-owned modules prepare in the background.

## 1.7.9

- Add bounded authenticated browser process diagnostics to health responses.

## 1.7.8

- Connect noVNC to websockify's root WebSocket endpoint.
- Report exact runtime process failures through browser health.

## 1.7.7

- Allow repeated browser start requests while the same module is still launching.

## 1.7.6

- Prevent a double slash in the noVNC WebSocket URL under Home Assistant.

## 1.7.5

- Route noVNC WebSocket connections through the authenticated Joulina browser proxy path.

## 1.7.4

- Start browser runtime processes sequentially and report the exact failing process.
- Propagate browser startup success or failure to the app that opened the session.

## 1.7.3

- Preserve the explicit error state after failed or timed-out browser startup.
- Remove browser profiles, X11 runtime directories, and display sockets on stop.

## 1.7.2

- Enforce a 90-second deadline for app-owned browser module startup.
- Show an explicit startup error in the browser and clean temporary profiles/X11 state.

## 1.7.1

- Return the browser loading page immediately and poll health instead of blocking the click.
- Clean temporary browser profiles, X11 sockets, installer progress, and failed install buffers.
- Keep Core and Store responsive while app-owned browser modules prepare dependencies.
- Show live percentage, downloaded/total bytes, phase, and errors while installing or updating apps.
- Stream app downloads in chunks instead of buffering the whole payload before reporting progress.

## 1.7.0

- Generalize the browser runtime for app-owned on-demand modules.
- Remove Google-specific driver code and dependencies from Joulina Core.
- Replace Google-named sessions with generic owner/module browser sessions.

## 1.6.6

- Create short-lived HTTP-only admin sessions for the internal Google Auth browser.
- Fix 401 responses during normal document navigation to the noVNC Google flow.

## 1.6.5

- Route Google Auth through an authenticated Joulina Core view with no add-on Ingress panel.
- Remove the Supervisor “Open web interface” button while preserving the embedded browser flow.

## 1.6.4

- Start the Chromium/X11/VNC Google Auth stack only when the ingress browser is opened.
- Stop the Google Auth runtime after fifteen minutes without VNC activity.
- Keep Joulina Store and Core module supervision running independently.

## 1.6.3

- Keep Joulina Core running when the Google Auth browser fails to start.
- Retry Chromium/ChromeDriver startup with isolated profiles and diagnostics.
- Prevent browser timeout crashes from stopping the Store or supervised modules.

## 1.6.2

- Add a dedicated Instellingen view for Core modules, capability APIs, and data permissions.
- Keep Toegang focused on GitHub credentials and custom repositories.
- Improve three-view navigation on mobile.

## 1.6.1

- Normalize empty optional contract fields so installed apps correctly report their capabilities as available.

## 1.6.0

- Add verified `joulina.modules` runtime contracts for apps.
- Run app-owned Python modules inside isolated virtual environments in the single Joulina Core container.
- Supervise module health, crash restarts, updates, teardown, and Store status.
- Reject missing entrypoints, unsafe paths, direct-URL requirements, and malformed module contracts before installation.

## 1.5.9

- Bundle the Google Find My authentication browser inside the Joulina Apps add-on.
- Route Tracking to the bundled add-on Ingress without cloning a private helper repository.
- Keep Joulina Apps as the only visible Home Assistant Apps entry.

## 1.5.8

- Delay the one-time Home Assistant restart so Supervisor can finish the add-on update successfully first.
- Avoid transient update-failed messages when the update itself completed correctly.

## 1.5.7

- Restore the normal Home Assistant Apps update flow for Joulina Apps Store.
- Use one version for the add-on and embedded Store.
- Keep individual Joulina app installs and updates inside the Store panel.

## 1.5.6

- Show the self-updating Store component version in the Joulina panel.
- Keep the stable add-on/bootstrap version separate from the Store version.

## 1.5.5

- Add a top-level Beheeracties switch for advanced app controls.
- Hide rollback and uninstall by default to keep normal app management simple.

## 1.0.8 bootstrap / 1.5.4 Store

- Resolve the current Joulina Apps commit through GitHub and download immutable Store artifacts.
- Avoid stale `raw.githubusercontent.com/main` CDN responses during self-updates.

## 1.5.4

- Add safe app uninstall from the Joulina Apps web interface.
- Remove app config entries and component files after creating a recoverable backup.
- Block uninstall while another installed app hard-requires one of its capabilities.

## 1.5.3

- Activate safe `auto_config` apps immediately after installing or updating them from Joulina Apps.
- Report incomplete automatic activation instead of sending users to the Integrations screen.

## 1.5.2

- Automatically activate installed Joulina apps that explicitly declare a zero-input configuration flow.
- Prevent endless restart status for apps installed on disk without a Home Assistant config entry.

## 1.5.1 / 1.0.7 bootstrap

- Show “Herstart vereist” for installed apps that are not loaded into Home Assistant yet.
- Remove the invalid add-on ingress button; Joulina Apps is opened only from the Home Assistant sidebar.

## 1.5.0

- Add versioned capability contracts for app-to-app services and events.
- Resolve hard and optional providers with semver ranges, cycle checks, and conflict detection.
- Install required capability providers before consumers.
- Add scoped inter-app data permissions and a capability health registry.
- Validate contracts in release archives and retain install metadata.
- Add Store-driven rollback to verified previous versions.
- Publish Tracking's `presence@1.0.0` service and change event as the first provider.

## 1.0.6 bootstrap / 1.4.6 Store

- Keep the native add-on as a stable bootstrap instead of rebuilding it for catalog updates.
- Download and SHA-256 verify Store updates from the public repository at startup and every six hours.
- Restart Home Assistant only when a verified Store archive changed, and retain the installed copy during network failures.
- Install Tracker directly without requiring the optional private Google Auth add-on repository.

## 1.4.3

- Publish the public repository as a native Home Assistant Apps repository.
- Add one Joulina Apps add-on that bootstraps the Store component, panel, and sidebar.
- Keep the private Tracking and helper repositories hidden behind the Store.

## 1.4.2

- Replace external distribution metadata with the direct Home Assistant Apps bootstrap.
- Add a direct `joulina-apps.zip` bootstrap release for Home Assistant Apps.
- Keep Joulina App Store as the only public repository; app and helper repositories remain private.

## 1.4.1

- Hide helper add-ons from the catalog and manage them as dependencies of their Joulina app.
- Install, start, and update required add-ons automatically before opening or updating an app.
- Keep Joulina Apps as the one visible sidebar and Home Assistant Apps entry.

## 1.4.0

- Add a separate Joulina add-ons catalog backed by Home Assistant Supervisor.
- List and manage the Joulina Google Find My Auth add-on required for Google tags.
- Support add-on repository installation, install/start/open/update actions, and status.

## 1.3.0

- Show the saved global GitHub access-key expiry date and remaining validity.
- Add guided key creation with the minimum required repository permissions.
- Add a public manual access-request form for users who need a private app.
- Prevent expired global keys from being used for release downloads.

## 1.2.0

- Separate official Joulina apps from custom private repositories in the catalog.
- Add a global GitHub access key with optional per-repository key overrides.
- Discover the installed app domain and launch path from its validated manifest.
- Add multiple custom repository management actions without duplicate App Store entries.
- Bundle the J logo as the official Joulina Apps brand icon.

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
