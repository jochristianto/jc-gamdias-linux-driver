"""Outdoor temperature from Open-Meteo (https://open-meteo.com), which needs no key.

Nothing is sent unless the user has set a location. Coordinates are rounded to
two decimals, about a kilometre.
"""

import http.client
import json
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

SEARCH_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
RETRY_SECONDS = 60
STALE_SECONDS = 2 * 60 * 60


class WeatherError(Exception):
    pass


@dataclass(frozen=True)
class Place:
    name: str
    latitude: float
    longitude: float


def _get(url: str, **params) -> dict:
    request = urllib.request.Request(
        f"{url}?{urllib.parse.urlencode(params)}",
        headers={"User-Agent": "gamdias-display"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise WeatherError(f"Weather service unreachable ({error})")


def parse_coordinates(text: str) -> tuple[float, float] | None:
    """Read "latitude, longitude", or None if the text is something else."""
    parts = text.split(",")
    if len(parts) != 2:
        return None
    try:
        latitude, longitude = float(parts[0]), float(parts[1])
    except ValueError:
        return None
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return round(latitude, 2), round(longitude, 2)


def search(query: str) -> list[Place]:
    """Places matching a city name, optionally "City, Country"."""
    coordinates = parse_coordinates(query)
    if coordinates:
        return [Place(f"{coordinates[0]}, {coordinates[1]}", *coordinates)]
    city, _, rest = query.partition(",")
    if not city.strip():
        return []
    data = _get(SEARCH_URL, name=city.strip(), count=10, language="en", format="json")
    places = []
    try:
        for result in data.get("results", []):
            parts = [result.get(key) for key in ("name", "admin1", "country")]
            name = ", ".join(dict.fromkeys(part for part in parts if part))
            if all(word in name.lower() for word in rest.lower().split()):
                places.append(Place(name, round(result["latitude"], 2),
                                    round(result["longitude"], 2)))
    except (AttributeError, KeyError, TypeError):
        raise WeatherError("Unexpected reply from the weather service")
    return places[:5]


def temperature(latitude: float, longitude: float) -> float:
    """Current outdoor temperature in Celsius."""
    data = _get(FORECAST_URL, latitude=latitude, longitude=longitude,
                current="temperature_2m")
    try:
        return float(data["current"]["temperature_2m"])
    except (KeyError, TypeError, ValueError):
        raise WeatherError("Unexpected reply from the weather service")


def _start_thread(function: Callable[[], None]) -> None:
    threading.Thread(target=function, daemon=True).start()


class Weather:
    """Keeps a recent temperature without ever blocking the display loop."""

    def __init__(self, fetch=temperature, start=_start_thread, clock=time.time) -> None:
        self._fetch, self._start, self._clock = fetch, start, clock
        self._location = None
        self._value: float | None = None
        self._fetched = 0.0
        self._attempted = 0.0
        self._busy = False
        self.error: str | None = None

    def celsius(self, latitude: float, longitude: float, minutes: int) -> float | None:
        now = self._clock()
        if (latitude, longitude) != self._location:
            self._location = (latitude, longitude)
            self._value, self.error, self._attempted = None, None, 0.0
        wait = RETRY_SECONDS if self.error else minutes * 60
        if not self._busy and now - self._attempted >= wait:
            self._busy, self._attempted = True, now
            location = self._location
            self._start(lambda: self._update(location))
        if now - self._fetched > max(STALE_SECONDS, minutes * 180):
            return None
        return self._value

    def _update(self, location) -> None:
        try:
            value = self._fetch(*location)
        except WeatherError as error:
            if location == self._location:
                self.error = str(error)
        else:
            if location == self._location:
                self._value, self._fetched, self.error = value, self._clock(), None
        finally:
            self._busy = False
