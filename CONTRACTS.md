# Joulina app contracts

Joulina apps communicate through Home Assistant services, events, and entities. They do not import code from or assume the internal implementation of another app.

## Manifest contract

An app may declare a `joulina` object in its `manifest.json`:

```json
{
  "domain": "joulina_example",
  "name": "Joulina Example",
  "version": "1.0.0",
  "joulina": {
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

Apps without a `joulina` contract remain valid standalone apps but cannot participate in dependency resolution or capability discovery.

## Resolution rules

- A provider is selected by capability and version, not by a fixed app domain.
- Supported version expressions are exact versions, `*`, wildcards such as `1.x`, compound ranges such as `>=1.2.0 <2.0.0`, caret ranges such as `^1.0.0`, and tilde ranges such as `~1.2.0`.
- Multiple compatible providers are a blocking conflict.
- Missing hard requirements block installation.
- Missing optional requirements allow installation and are shown as unavailable optional features.
- Providers are installed before consumers.
- Circular dependencies are rejected before files change.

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

Release contracts are validated before extraction. Updates retain the previous component under `/config/backups/<domain>/`. The Store can restore the newest verified backup and requests one Home Assistant restart afterward.
