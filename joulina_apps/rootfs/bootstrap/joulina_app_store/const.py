"""Constants for the Joulina App Store."""

DOMAIN = "joulina_app_store"
VERSION = "1.6.2"
NAME = "Joulina Apps"
PLATFORMS = ()
DEFAULT_REPOSITORY = "cslopsma/Joulina-Tracking"
CONF_REPOSITORY = "repository"
CONF_REPOSITORIES = "repositories"
CONF_TOKEN = "token"
CONF_TOKEN_EXPIRES_AT = "token_expires_at"
CONF_CAPABILITY_GRANTS = "capability_grants"
TOKEN_CREATE_URL = "https://github.com/settings/personal-access-tokens/new"
ACCESS_REQUEST_URL = (
    "https://github.com/cslopsma/Joulina-App-Store/issues/new?"
    "template=access-request.yml"
)
TARGET_DOMAIN = "joulina_tracking"
OFFICIAL_ADDONS = (
    {
        "id": "joulina_google_auth",
        "name": "Joulina Google Auth",
        "description": "Ingebouwde beveiligde browser in Joulina Apps voor Google Find My.",
        "required_for": "Google Find My-tags",
        "slug_suffix": "joulina_apps",
        "ingress": True,
        "bundled": True,
    },
)
OFFICIAL_APPS = (
    {
        "id": "joulina_tracking",
        "name": "Joulina-Tracking",
        "description": (
            "Live indoor tracking, Bluetooth-proxy management, Google Find My "
            "and floorplan calibration."
        ),
        "repository": DEFAULT_REPOSITORY,
        "domain": TARGET_DOMAIN,
        "launch_path": "/joulina",
        "dependencies": (),
        "joulina": {
            "auto_config": True,
            "provides": (
                {
                    "capability": "presence",
                    "version": "1.0.0",
                    "permissions": ("presence.read", "area.read"),
                    "services": ("joulina_tracking.get_presence",),
                    "events": ("joulina_presence_changed",),
                },
            )
        },
    },
)
