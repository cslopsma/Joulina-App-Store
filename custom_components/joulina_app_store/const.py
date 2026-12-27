"""Constants for the Joulina App Store."""

DOMAIN = "joulina_app_store"
VERSION = "1.2.0"
NAME = "Joulina Apps"
PLATFORMS = ()
DEFAULT_REPOSITORY = "cslopsma/Joulina-Tracking"
CONF_REPOSITORY = "repository"
CONF_REPOSITORIES = "repositories"
CONF_TOKEN = "token"
TARGET_DOMAIN = "joulina_tracking"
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
    },
)
