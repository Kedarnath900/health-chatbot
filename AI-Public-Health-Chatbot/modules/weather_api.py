import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def get_weather(latitude, longitude):
    query = urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code",
            "timezone": "auto",
        }
    )
    request = Request(
        f"https://api.open-meteo.com/v1/forecast?{query}",
        headers={"User-Agent": "PublicHealthAssistant/1.0"},
    )
    with urlopen(request, timeout=8) as response:
        payload = json.loads(response.read().decode("utf-8"))
    current = payload.get("current")
    if not current:
        raise ValueError("Weather provider returned no current observation.")
    air_quality = None
    try:
        air_query = urlencode(
            {
                "latitude": latitude,
                "longitude": longitude,
                "current": "us_aqi,pm2_5",
                "timezone": "auto",
            }
        )
        air_request = Request(
            f"https://air-quality-api.open-meteo.com/v1/air-quality?{air_query}",
            headers={"User-Agent": "PublicHealthAssistant/1.0"},
        )
        with urlopen(air_request, timeout=8) as response:
            air_payload = json.loads(response.read().decode("utf-8"))
        air_quality = air_payload.get("current")
    except (OSError, ValueError):
        pass
    return {
        "current": current,
        "units": payload.get("current_units", {}),
        "timezone": payload.get("timezone", "local"),
        "air_quality": air_quality,
        "source": "Open-Meteo",
    }
