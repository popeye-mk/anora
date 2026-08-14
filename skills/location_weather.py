"""Location and weather skills: location, whereami, weather."""

import json
import os
import subprocess
from typing import Any, Dict, Optional


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _windows_native_location(timeout_seconds: int = 6) -> Optional[Dict[str, Any]]:
    """Return Windows native GPS/location coordinates when available."""
    if os.name != "nt":
        return None

    ps_script = (
        "Add-Type -AssemblyName System.Device; "
        "$watcher = New-Object System.Device.Location.GeoCoordinateWatcher([System.Device.Location.GeoPositionAccuracy]::High); "
        f"$started = $watcher.TryStart($false, [TimeSpan]::FromSeconds({int(timeout_seconds)})); "
        "if (-not $started) {{ '{{\"ok\":false,\"error\":\"start_failed\"}}'; exit 0 }}; "
        "$coord = $watcher.Position.Location; "
        "if ($coord -and -not $coord.IsUnknown) {{ "
        "@{{ok=$true; latitude=$coord.Latitude; longitude=$coord.Longitude; accuracy_m=$coord.HorizontalAccuracy}} "
        "| ConvertTo-Json -Compress "
        "}} else {{ '{{\"ok\":false,\"error\":\"unknown\"}}' }}"
    )

    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=max(2, int(timeout_seconds) + 3),
        )
        output = (result.stdout or "").strip()
        if not output:
            return None

        last_line = output.splitlines()[-1].strip()
        payload = json.loads(last_line)
        if not isinstance(payload, dict) or not payload.get("ok"):
            return None

        lat = payload.get("latitude")
        lon = payload.get("longitude")
        if lat is None or lon is None:
            return None

        return {
            "latitude": lat,
            "longitude": lon,
            "accuracy_m": payload.get("accuracy_m"),
        }
    except Exception:
        return None


def _reverse_geocode_coordinates(latitude: Any, longitude: Any) -> Optional[Dict[str, str]]:
    """Resolve coordinates to a human-readable address using OpenStreetMap Nominatim."""
    try:
        lat = float(latitude)
        lon = float(longitude)
    except Exception:
        return None

    url = (
        "https://nominatim.openstreetmap.org/reverse"
        f"?format=jsonv2&lat={lat}&lon={lon}&zoom=19&addressdetails=1&extratags=1&namedetails=1"
    )
    try:
        rt = _rt()
        resp = rt.request_with_retry(
            url,
            max_retries=1,
            timeout=7,
            headers={"User-Agent": "Anora/1.0 (whereami reverse geocode)"},
        )
        if not resp:
            return None

        data = resp.json()
        display_name = str(data.get("display_name", "")).strip()
        address = data.get("address") if isinstance(data.get("address"), dict) else {}

        house_number = str(address.get("house_number") or "").strip()
        road = str(
            address.get("road")
            or address.get("pedestrian")
            or address.get("footway")
            or address.get("residential")
            or address.get("path")
            or ""
        ).strip()
        apartment = str(
            address.get("unit")
            or address.get("flat")
            or address.get("apartment")
            or address.get("house")
            or ""
        ).strip()
        postcode = str(address.get("postcode") or "").strip()
        state = str(address.get("state") or address.get("region") or "").strip()

        city = str(
            address.get("city")
            or address.get("town")
            or address.get("village")
            or address.get("municipality")
            or ""
        ).strip()
        country = str(address.get("country") or "").strip()

        if not display_name and not city and not country:
            return None

        street_bits = [part for part in [house_number, road] if part]
        precise_line = " ".join(street_bits).strip()
        if apartment:
            precise_line = f"{precise_line}, unit {apartment}" if precise_line else f"unit {apartment}"

        area_bits = [part for part in [city, state, postcode, country] if part]
        fallback_line = ", ".join(area_bits)
        full_line = precise_line if precise_line else fallback_line
        if full_line and fallback_line and full_line != fallback_line:
            full_line = f"{full_line}, {fallback_line}"

        result: Dict[str, str] = {}
        if display_name:
            result["display_name"] = display_name
        if precise_line:
            result["precise_line"] = precise_line
        if full_line:
            result["full_line"] = full_line
        if city:
            result["city"] = city
        if country:
            result["country"] = country
        if house_number:
            result["house_number"] = house_number
        if road:
            result["road"] = road
        if apartment:
            result["apartment"] = apartment
        return result
    except Exception:
        return None


def skill_location(args, speaker):
    rt = _rt()
    command = (args or "").strip().lower()
    if not command or command in ("status", "state"):
        enabled = rt.is_location_access_enabled()
        return rt.CommandResult(
            True,
            "Location access is ON. Anora can use your saved city/location for personalized recommendations."
            if enabled
            else "Location access is OFF. Your location will not be used unless you enable it.",
        )

    if command in ("on", "enable", "allow", "approve", "yes"):
        rt.set_location_access_enabled(True)
        return rt.CommandResult(True, "Location access enabled. You can disable it any time with: location off")

    if command in ("off", "disable", "deny", "revoke", "no"):
        rt.set_location_access_enabled(False)
        return rt.CommandResult(True, "Location access disabled. I will no longer use your saved location.")

    return rt.CommandResult(False, "Use: location on | location off | location status")


def skill_whereami(args, speaker):
    del args
    rt = _rt()

    def _whereami_locale() -> str:
        try:
            lang = rt.resolve_language_name(str(rt.CFG.get("speech_language", "english"))) or "english"
            return lang
        except Exception:
            return "english"

    def _is_remote_request() -> bool:
        """Return True when the request originates from a remote device (not localhost)."""
        try:
            ip = str(rt._active_ctx().client_data.get("ip", "")).strip()
            if not ip:
                return False
            return ip not in ("127.0.0.1", "::1", "localhost")
        except Exception:
            return False

    def _whereami_text(key: str, **kwargs) -> str:
        templates = {
            "phone_with_address_accuracy": {
                "english": "Your device location is: {address}. Coordinates: {latitude}, {longitude} (accuracy about {accuracy_m}m).",
                "dutch": "Je apparaatlocatie is: {address}. Coordinaten: {latitude}, {longitude} (nauwkeurigheid ongeveer {accuracy_m}m).",
                "french": "La position de votre appareil est: {address}. Coordonnees: {latitude}, {longitude} (precision d'environ {accuracy_m}m).",
            },
            "phone_with_address": {
                "english": "Your device location is: {address}. Coordinates: {latitude}, {longitude}",
                "dutch": "Je apparaatlocatie is: {address}. Coordinaten: {latitude}, {longitude}",
                "french": "La position de votre appareil est: {address}. Coordonnees: {latitude}, {longitude}",
            },
            "phone_coords_accuracy": {
                "english": "Your device location is: {latitude}, {longitude} (accuracy about {accuracy_m}m).",
                "dutch": "Je apparaatlocatie is: {latitude}, {longitude} (nauwkeurigheid ongeveer {accuracy_m}m).",
                "french": "La position de votre appareil est: {latitude}, {longitude} (precision d'environ {accuracy_m}m).",
            },
            "phone_coords": {
                "english": "Your device location is: {latitude}, {longitude}",
                "dutch": "Je apparaatlocatie is: {latitude}, {longitude}",
                "french": "La position de votre appareil est: {latitude}, {longitude}",
            },
        }
        locale = _whereami_locale()
        selected = templates.get(key, {}).get(locale) or templates.get(key, {}).get("english") or ""
        return selected.format(**kwargs)

    def _get_request_client_location():
        try:
            context = rt._active_ctx().client_data
            location = context.get("client_location")
            if not isinstance(location, dict):
                return None
            latitude = float(location.get("latitude"))
            longitude = float(location.get("longitude"))
            if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
                return None
            result = {"latitude": latitude, "longitude": longitude}
            accuracy_m = location.get("accuracy_m")
            if accuracy_m is not None:
                try:
                    result["accuracy_m"] = max(0, int(float(accuracy_m)))
                except Exception:
                    pass
            return result
        except Exception:
            return None

    if not rt.is_location_access_enabled():
        return rt.CommandResult(False, "Location access is off. Enable it first with: location on")

    # --- Try client-provided location (phone GPS) ---
    client_location = _get_request_client_location()
    if client_location:
        latitude = client_location.get("latitude")
        longitude = client_location.get("longitude")
        accuracy_m = client_location.get("accuracy_m")

        if latitude is not None and longitude is not None:
            geo = _reverse_geocode_coordinates(latitude, longitude)
            if geo:
                city = str(geo.get("city", "")).strip()
                country = str(geo.get("country", "")).strip()
                if city:
                    rt.memory_set("city", city, triggered_by="whereami")
                if country:
                    rt.memory_set("country", country, triggered_by="whereami")

                precise_line = str(geo.get("precise_line", "")).strip()
                full_line = str(geo.get("full_line", "")).strip()
                display_name = str(geo.get("display_name", "")).strip()
                address_line = precise_line or full_line or display_name
                if address_line:
                    if accuracy_m is not None:
                        return rt.CommandResult(
                            True,
                            _whereami_text(
                                "phone_with_address_accuracy",
                                address=address_line,
                                latitude=latitude,
                                longitude=longitude,
                                accuracy_m=accuracy_m,
                            ),
                        )
                    return rt.CommandResult(
                        True,
                        _whereami_text(
                            "phone_with_address",
                            address=address_line,
                            latitude=latitude,
                            longitude=longitude,
                        ),
                    )

            if accuracy_m is not None:
                return rt.CommandResult(
                    True,
                    _whereami_text(
                        "phone_coords_accuracy",
                        latitude=latitude,
                        longitude=longitude,
                        accuracy_m=accuracy_m,
                    ),
                )
            return rt.CommandResult(
                True,
                _whereami_text("phone_coords", latitude=latitude, longitude=longitude),
            )

    # --- Guard: remote clients must NOT receive the server's location ---
    if _is_remote_request():
        return rt.CommandResult(
            False,
            "I could not determine your location. Your browser did not send GPS coordinates. "
            "Please allow location access in your browser and try again.",
        )

    # --- Try Windows native location (local requests only) ---
    native_location = _windows_native_location(timeout_seconds=6)
    if native_location:
        latitude = native_location.get("latitude")
        longitude = native_location.get("longitude")
        accuracy_m = native_location.get("accuracy_m")

        if latitude is not None and longitude is not None:
            geo = _reverse_geocode_coordinates(latitude, longitude)
            if geo:
                city = str(geo.get("city", "")).strip()
                country = str(geo.get("country", "")).strip()
                if city:
                    rt.memory_set("city", city, triggered_by="whereami")
                if country:
                    rt.memory_set("country", country, triggered_by="whereami")

                precise_line = str(geo.get("precise_line", "")).strip()
                full_line = str(geo.get("full_line", "")).strip()
                display_name = str(geo.get("display_name", "")).strip()
                address_line = precise_line or full_line or display_name
                if address_line:
                    if accuracy_m is not None:
                        try:
                            acc = int(float(accuracy_m))
                            return rt.CommandResult(
                                True,
                                f"Your Windows location is: {address_line}. Coordinates: {latitude}, {longitude} (accuracy about {acc}m).",
                            )
                        except Exception:
                            pass
                    return rt.CommandResult(
                        True,
                        f"Your Windows location is: {address_line}. Coordinates: {latitude}, {longitude}",
                    )

            if accuracy_m is not None:
                try:
                    acc = int(float(accuracy_m))
                    return rt.CommandResult(
                        True,
                        f"Your Windows location is: {latitude}, {longitude} (accuracy about {acc}m).",
                    )
                except Exception:
                    pass

            return rt.CommandResult(True, f"Your Windows location is: {latitude}, {longitude}")

    # --- IP-based fallback ---
    try:
        resp = rt.request_with_retry(
            "https://ipapi.co/json/",
            max_retries=1,
            timeout=5,
            headers={"User-Agent": "Anora/1.0"},
        )
        if resp:
            data = resp.json()
            city = str(data.get("city", "")).strip()
            region = str(data.get("region", "")).strip()
            postal = str(data.get("postal", "")).strip()
            country = str(data.get("country_name", "")).strip()
            latitude = data.get("latitude")
            longitude = data.get("longitude")

            parts = [part for part in [city, region, postal, country] if part]
            if parts:
                address_line = ", ".join(parts)
                if city:
                    rt.memory_set("city", city, triggered_by="whereami")
                if country:
                    rt.memory_set("country", country, triggered_by="whereami")

                if latitude is not None and longitude is not None:
                    return rt.CommandResult(
                        True,
                        f"Your approximate location is: {address_line}. Coordinates: {latitude}, {longitude}",
                    )

                return rt.CommandResult(True, f"Your approximate location is: {address_line}")
    except Exception:
        pass

    saved_city = (rt.memory_get("city") or "").strip()
    saved_country = (rt.memory_get("country") or "").strip()
    fallback_parts = [part for part in [saved_city, saved_country] if part]
    if fallback_parts:
        return rt.CommandResult(True, "I could not get live location. Last known location: " + ", ".join(fallback_parts))

    return rt.CommandResult(False, "I could not determine your location right now. Try again in a moment.")


def _city_from_client_location(rt):
    """Try to resolve the city name from browser-sent GPS coordinates."""
    try:
        ctx = rt._active_ctx().client_data
        loc = ctx.get("client_location")
        if not isinstance(loc, dict):
            return ""
        lat = float(loc.get("latitude"))
        lon = float(loc.get("longitude"))
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            return ""
        geo = _reverse_geocode_coordinates(lat, lon)
        if geo:
            city = str(geo.get("city", "")).strip()
            country = str(geo.get("country", "")).strip()
            if city:
                rt.memory_set("city", city, triggered_by="weather_auto")
            if country:
                rt.memory_set("country", country, triggered_by="weather_auto")
            return city
    except Exception:
        pass
    return ""


def skill_weather(args, speaker):
    rt = _rt()
    city = (args or "").strip()
    if not city:
        if not rt.is_location_access_enabled():
            return rt.CommandResult(False, rt.localized_text("weather_location_off"))
        city = rt.memory_get("city") or rt.memory_get("location") or ""
    if not city:
        city = _city_from_client_location(rt)
    if not city:
        return rt.CommandResult(False, rt.localized_text("weather_usage"))
    if not rt.require_approval("weather", city, speaker):
        return rt.CommandResult(False, rt.localized_text("cancelled"))
    try:
        import requests as _requests
        url = f"https://wttr.in/{_requests.utils.quote(city)}?format=3"
        resp = rt.request_with_retry(url, max_retries=2, timeout=6, headers={"User-Agent": "curl/7.0"})
        if resp:
            return rt.CommandResult(True, resp.text.strip())
        return rt.CommandResult(False, rt.localized_text("weather_unavailable", city=city))
    except Exception as exc:
        return rt.CommandResult(False, rt.localized_text("weather_failed", error=str(exc)[:50]))


SKILLS = [
    {
        "name": "location",
        "fn": skill_location,
        "aliases": [
            "location access", "location on", "location off", "enable location", "disable location",
            "allow location", "revoke location", "location status", "location privacy",
            "locatie aan", "locatie uit", "locatie toegang",
            "localisation on", "localisation off", "acces localisation",
        ],
    },
    {
        "name": "whereami",
        "fn": skill_whereami,
        "aliases": [
            "where am i", "where am i now", "where i am", "where iam",
            "my location", "current location", "find my location",
            "find my address", "what is my address", "my address",
            "locate me", "locate me please",
            "final spot", "exact address", "house address", "apartment address",
            "access my location", "access my location and type my address",
        ],
    },
    {
        "name": "weather",
        "fn": skill_weather,
        "aliases": [
            "what's the weather", "how's the weather", "forecast",
            "is it going to rain", "weather today",
            "tell me the weather", "tell me the forecast",
            "weather forecast", "today's weather", "today's forecast",
            "what is the weather", "how is the weather",
            "give me the forecast", "give me the weather",
            "check the weather", "check the forecast",
            "what is the forecast", "weather report",
            "temperature", "what's the temperature",
            "whats the temperature",
            # Dutch
            "weer", "weerbericht", "weersvoorspelling", "wat is het weer",
            "hoe is het weer", "voorspelling", "temperatuur",
            # French
            "meteo", "météo", "quel temps fait il", "prévisions",
            "quel temps", "bulletin meteo",
        ],
    },
]
