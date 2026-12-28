"""Constants for the Joulina App Store."""

from homeassistant.const import Platform

DOMAIN = "joulina_app_store"
VERSION = "1.7.57"
NAME = "Joulina Apps"
SERVICE_ONLY_PLATFORMS = {
    Platform.AI_TASK,
    Platform.CONVERSATION,
    Platform.NOTIFY,
    Platform.STT,
    Platform.TTS,
    Platform.WAKE_WORD,
}
PLATFORMS = tuple(
    sorted(
        (platform for platform in Platform if platform not in SERVICE_ONLY_PLATFORMS),
        key=lambda platform: platform.value,
    )
)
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
OFFICIAL_ADDONS = ()
OFFICIAL_APPS = ()
