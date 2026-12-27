"""Guided in-Home-Assistant Google Find My authentication bridge."""

from __future__ import annotations

import html
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

import aiohttp
import gpsoauth
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait

TOOLS = Path(__file__).parent / "google_tools"
sys.path.insert(0, str(TOOLS))

from Auth.fcm_receiver import FcmReceiver
from Auth.token_cache import get_cached_value, set_cached_value
from KeyBackup.cloud_key_decryptor import decrypt_owner_key
from KeyBackup.response_parser import get_fmdn_shared_key
from KeyBackup.shared_key_request import get_security_domain_request_url
from SpotApi.GetEidInfoForE2eeDevices.get_eid_info_request import get_eid_info

EMBEDDED_SETUP_URL = "https://accounts.google.com/EmbeddedSetup"
CACHE_PATH = Path("/data/auth-secrets.json")
PROFILE_PATH = Path("/data/chrome-profile")


def write_status(driver, title: str, message: str, *, error: bool = False) -> None:
    """Show a final status inside the visible Ingress browser."""
    color = "#b42318" if error else "#176b4d"
    page = (
        "<html><head><meta charset='utf-8'></head>"
        "<body style='font:18px sans-serif;background:#111315;color:#f3f4f6;padding:48px'>"
        f"<div style='max-width:720px;border-left:6px solid {color};padding:16px 24px'>"
        f"<h1 style='margin:0 0 12px'>{html.escape(title)}</h1>"
        f"<p style='line-height:1.6;color:#c4c8ce'>{html.escape(message)}</p>"
        "</div></body></html>"
    )
    driver.get("data:text/html;charset=utf-8," + quote(page))


def create_driver():
    """Create Chromium with bounded retries in the visible X11 session."""
    from selenium.common.exceptions import WebDriverException

    last_error: Exception | None = None
    for attempt in range(3):
        options = webdriver.ChromeOptions()
        options.binary_location = "/usr/bin/chromium-browser"
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        options.add_argument("--no-first-run")
        options.add_argument("--no-default-browser-check")
        options.add_argument("--disable-features=FedCm")
        options.add_argument("--start-maximized")
        options.add_argument(f"--user-data-dir={PROFILE_PATH}-{attempt}")
        service = Service(
            "/usr/bin/chromedriver",
            service_args=["--verbose", "--log-path=/tmp/joulina-chromedriver.log"],
        )
        try:
            return webdriver.Chrome(service=service, options=options)
        except (TimeoutError, WebDriverException) as err:
            last_error = err
            service.stop()
            time.sleep(attempt + 2)
    raise RuntimeError(f"Chromium kon niet starten: {last_error}")


def wait_for_oauth_cookie(driver) -> str:
    """Wait in the same browser context for Google's account cookie."""
    driver.get(EMBEDDED_SETUP_URL)
    wait = WebDriverWait(driver, 600)
    cookie = wait.until(lambda browser: browser.get_cookie("oauth_token"))
    value = cookie.get("value") if isinstance(cookie, dict) else None
    if not value:
        raise RuntimeError("Google did not return the oauth_token cookie")
    return str(value)


def retrieve_shared_key(driver) -> str:
    """Complete Google's local security-domain key recovery in the same browser."""
    driver.get(get_security_domain_request_url())
    driver.execute_script(
        """
        window.__joulinaVaultResult = null;
        window.__joulinaVaultClosed = false;
        window.mm = {
          setVaultSharedKeys: function(value, vaultKeys) {
            window.__joulinaVaultResult = vaultKeys;
          },
          closeView: function() {
            window.__joulinaVaultClosed = true;
          }
        };
        """
    )
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        value = driver.execute_script("return window.__joulinaVaultResult")
        closed = driver.execute_script("return window.__joulinaVaultClosed")
        if value:
            return get_fmdn_shared_key(value).hex()
        if closed:
            raise RuntimeError("Google cancelled the security-key recovery")
        time.sleep(0.5)
    raise TimeoutError("Timed out waiting for the Google shared key")


def build_auth_bundle(driver) -> dict:
    """Run the complete Google auth sequence without exposing values in the UI."""
    oauth_token = wait_for_oauth_cookie(driver)
    receiver = FcmReceiver()
    android_id = receiver.get_android_id()
    response = gpsoauth.exchange_token("", oauth_token, str(android_id))
    aas_token = response.get("Token") if isinstance(response, dict) else None
    username = response.get("Email") if isinstance(response, dict) else None
    if not aas_token or not username:
        raise RuntimeError("Google did not return a reusable account token")

    set_cached_value("username", str(username))
    set_cached_value("aas_token", str(aas_token))
    shared_key = bytes.fromhex(retrieve_shared_key(driver))
    eid_info = get_eid_info()
    encrypted_owner_key = bytes(
        eid_info.encryptedOwnerKeyAndMetadata.encryptedOwnerKey
    )
    owner_key = decrypt_owner_key(shared_key, encrypted_owner_key).hex()
    fcm_credentials = get_cached_value("fcm_credentials")
    if not fcm_credentials:
        raise RuntimeError("FCM device registration is incomplete")

    return {
        "username": str(username),
        "aas_token": str(aas_token),
        "owner_key": owner_key,
        "fcm_credentials": fcm_credentials,
    }


async def send_to_joulina(bundle: dict) -> None:
    """Store the validated bundle in Joulina through the Supervisor API."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise RuntimeError("Home Assistant Supervisor token is unavailable")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    url = "http://supervisor/core/api/services/joulina_tracking/connect_google_account"
    payload = {"auth_json": json.dumps(bundle)}
    async with (
        aiohttp.ClientSession() as session,
        session.post(url, headers=headers, json=payload) as response,
    ):
        if response.status >= 300:
            raise RuntimeError(f"Joulina rejected Google auth with HTTP {response.status}")


def main() -> None:
    """Run one guided login and deliver it to Home Assistant."""
    import asyncio

    driver = create_driver()
    try:
        bundle = build_auth_bundle(driver)
        asyncio.run(send_to_joulina(bundle))
        CACHE_PATH.unlink(missing_ok=True)
        write_status(
            driver,
            "Google Find My verbonden",
            "Joulina heeft de accountgegevens ontvangen. Sluit deze add-on en open Tag toevoegen → Google Find My.",
        )
        time.sleep(86400)
    except Exception as err:  # noqa: BLE001 - report one user-visible auth failure
        CACHE_PATH.unlink(missing_ok=True)
        write_status(
            driver,
            "Google-koppeling mislukt",
            f"De poging is gestopt: {err}. Controleer de add-onlogs en start de add-on opnieuw.",
            error=True,
        )
        time.sleep(86400)
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
