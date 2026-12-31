# Joulina app contracts

Joulina Apps Core is the fixed foundation. Products above it are peers with independent repositories and release channels. Supported app kinds are Home Assistant apps, Home Assistant add-ons, and browser extensions.

The active product model is:

- `Joulina Apps Core`: catalog, dependency resolution, access grants, module supervision, and health.
- `Joulina Tracking`: Tracking app and owner of the Google Find My account flow.
- `Joulina Chromium Helper`: browser-extension app that performs user-approved browser callbacks and receives browser-managed updates.

Apps communicate through versioned Home Assistant services, events, entities, or an explicitly declared capability bridge. They do not import code from or assume the internal implementation of another app. A Tracking service may call a service exposed by another app or add-on, provided the provider is resolved by capability and the required consumer-provider permission is granted.

## Manifest contract

New ecosystem products should declare `runtime: "joulina_core"`. These products are installed below `/config/.joulina_core/apps/<domain>`, may omit `__init__.py`, and are governed entirely by the already-loaded generic Core adapter. Their first install and all module/dependency/UI updates do not restart Home Assistant.

An app may declare a `joulina` object in its `manifest.json`:

```json
{
  "domain": "joulina_example",
  "name": "Joulina Example",
  "version": "1.0.0",
  "joulina": {
    "runtime": "joulina_core",
    "provides": [
      {
        "capability": "presence",
        "version": "1.0.0",
        "permissions": ["presence.read", "area.read"],
        "services": ["joulina_example.get_presence"],
        "events": ["joulina_example_presence_changed"]
      }
    ],
    "requires": [
      {
        "capability": "presence",
        "version": "^1.0.0",
        "optional": false,
        "permissions": ["presence.read", "area.read"]
      }
    ]
  }
}
```

Apps without a `joulina` contract remain valid standalone legacy apps but cannot participate in dependency resolution or capability discovery.

For `runtime: "joulina_core"` and `runtime: "joulina_addon"`, Core owns lifecycle and Home Assistant presentation. The package owns business logic, module requirements, UI assets, operations, capabilities, configuration schema, and entity/device snapshots. It must not require HA Python adapter files, HA platform files, or integration-specific service registration.

A Core-owned add-on may declare `joulina.panel` (`path`, `component`, `asset`, optional title/icon) and `joulina.assets`. Core registers/removes the panel live, serves the asset through its authenticated UI route, and exposes only explicitly declared downloads. Install, update, rollback, and uninstall do not restart Home Assistant or the Core add-on; the supervisor stops removed module processes during its normal reconciliation poll.

The panel script must define its element during normal evaluation: import other files statically and never use `await` at the top level. Home Assistant creates the element as soon as the script reports `load`, which does not wait for a top-level `await`; the data it sets then never reaches the element and the page stays empty.

### Self-description

Core never names a product. Everything the Store shows about one comes from its own manifest, and the catalog repeats these fields for products that are not installed yet:

- `joulina.launch_path`: route opened from the Store when the product registers its own panel instead of declaring `joulina.panel`.
- `joulina.requires[].reason`: why a capability is useful, shown when an optional provider is offered.
- `joulina.modules[].description`: purpose of a runtime module, shown in Settings.

`reason` and `description` are presentation only and never affect contract compatibility.

## Resolution rules

- A provider is selected by capability and version, not by a fixed app domain.
- Supported version expressions are exact versions, `*`, wildcards such as `1.x`, compound ranges such as `>=1.2.0 <2.0.0`, caret ranges such as `^1.0.0`, and tilde ranges such as `~1.2.0`.
- Multiple compatible providers are a blocking conflict.
- Missing hard requirements block installation.
- Missing optional requirements allow installation and are shown as unavailable optional features.
- Providers are installed before consumers.
- Circular dependencies are rejected before files change.

## Core runtime modules

A Joulina app can bundle a Python process that runs inside the single Joulina Apps Core container:

```json
{
  "joulina": {
    "modules": [
      {
        "id": "position_engine",
        "version": "1.0.0",
        "entrypoint": "joulina_modules/position_engine/main.py",
        "requirements": "joulina_modules/position_engine/requirements.txt"
      }
    ]
  }
}
```

The app release ZIP must contain the declared entrypoint and optional requirements file. Core creates an isolated virtual environment, validates requirements, supervises the process, restarts it after crashes, replaces it between two requests when its files change (including on-demand modules that are in use), removes it when the owning app is removed, and publishes status through `get_store`.

Requirements are intentionally limited to normal package specifiers with version operators. URLs, editable installs, command flags, shell commands, and paths outside the signed release archive are rejected.

Modules receive `JOULINA_MODULE_ID`, `JOULINA_OWNER`, `JOULINA_MODULE_VERSION`, `JOULINA_CONFIG_DIR`, `JOULINA_RUNTIME_DIR`, and `JOULINA_DATA_DIR`. They should communicate with Home Assistant-facing Joulina apps through declared services/events rather than importing another app's Python code.

A legacy Home Assistant adapter reaches its own module through the in-process gateway:

```python
gateway = hass.data["joulina_app_store_runtime_gateway"]
result = await gateway(owner, module_id, operation, payload)
```

It raises `HomeAssistantError` on failure. Use it instead of the `call_runtime_module` service whenever a payload holds a secret: Home Assistant publishes every service call on its event bus and stores it in the recorder database.

## Storage

Core coordinates what products leave on disk and in the database. A product declares nothing for this; it only uses the fixed locations.

| Location | Contents | Cleaned up by |
| --- | --- | --- |
| `JOULINA_RUNTIME_DIR` | Working state of one module; erased with the product | Core |
| `JOULINA_DATA_DIR` (`/config/.joulina_core/app-data/<owner>`) | What the user made and wants to keep, such as drawings; survives removal | The user, in Settings |
| `/config/backups/<domain>` | The three newest versions of the product | Core |
| `/config/.joulina_core/app-diagnostics` | Bounded logs | Core, above 512 kB |

`get_storage` reports these per product. `delete_app_data` erases what a removed product left and refuses an installed one.

Rules for products:

- Remove a file as soon as nothing refers to it any more, and scale images down before storing them.
- Keep live values out of the recorder: list fast-changing or large attributes in `_unrecorded_attributes`, and do not write a new state when only noise changed.
- A panel calls its own module through the WebSocket command `joulina_app_store/call_module` (`owner`, `module`, `operation`, `payload`; administrators only). Home Assistant stores every service call with its payload in the database, so `call_runtime_module` is not meant for saving or polling.

## Module and app diagnostics

Core discovers diagnostics generically; a new product never requires a Core release just to appear in Logs. Runtime modules may return a bounded `logs` array from their existing `status` operation (`diagnostics` remains supported for compatibility). Each record may contain `timestamp`, `source`, `owner`, `level`, `event`, and safe text/detail fields.

Home Assistant adapters or other product-owned code may additionally append bounded JSON arrays at either:

```text
/config/.joulina_core/app-diagnostics/<owner>.json
/config/.joulina_core/app-diagnostics/<owner>/<module>.json
```

Core scans this directory recursively on every `get_logs` call. Products own writing, rotation, and event schema; Core owns discovery, timestamp sorting, redaction, presentation, filtering, and export. Tokens, cookies, passwords, authorization data, pairing IDs, and secret-bearing payloads are prohibited. Core never executes product code solely to discover logs beyond the normal generic `status` operation.

## Runtime entities and devices

A loaded Core app can publish a complete entity snapshot through `joulina_app_store.sync_runtime_entities`. The snapshot is scoped to the owning app and module, so entities from different products never share device identifiers accidentally.

```json
{
  "owner": "joulina_example",
  "module": "position_engine",
  "entities": [
    {
      "platform": "sensor",
      "unique_id": "tracker_123_area",
      "name": "Area",
      "state": "Kitchen",
      "entity_category": "diagnostic",
      "device_class": "presence",
      "unit_of_measurement": null,
      "attributes": {},
      "device": {
        "id": "tracker-123",
        "name": "Tracker 123",
        "manufacturer": "Joulina",
        "model": "Presence tracker",
        "version": "1.0.0",
        "area": "Kitchen"
      }
    }
  ]
}
```

Entities are grouped by Home Assistant platform, device, and optional `entity_category`. Sending an empty snapshot removes that module's runtime entities. The service is idempotent and supports create, update, and remove without restarting Home Assistant.

Core derives its supported entity platforms from `homeassistant.const.Platform` on startup. Platforms added by a Home Assistant update become available automatically after that Home Assistant update/restart; they do not require a Joulina Core code release. Service-only platforms remain outside the entity registry.

## Privacy consent

Every required permission is scoped as:

```text
consumer:provider:capability:permission
```

The Store records these approvals and blocks installation until the user grants them from **Joulina Apps → Toegang**. This is an installation and disclosure policy; Home Assistant services themselves remain internal platform APIs and are not a replacement for OS-level security boundaries.

## Health and compatibility

The Store reports for every capability:

- Compatible providers.
- Installed and unavailable providers.
- Conflicting providers.
- Service and event endpoints.
- Required and optional consumers.
- Granted permissions.
- Dependency install order.

## Updates and rollback

Release contracts are validated before extraction. Updates retain the previous component under `/config/backups/<domain>/`; Core keeps the three newest. The Store restores the newest backup by creation time and activates it live. A Home Assistant restart is requested only when a legacy adapter fails to load live.
