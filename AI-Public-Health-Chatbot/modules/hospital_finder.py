import json
import math
from urllib.parse import urlencode
from urllib.request import Request, urlopen

HOSPITAL_SEARCH_RADIUS_KM = 5


def _read_json(request, timeout):
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _facility(name, phone, opening_hours, address, latitude, longitude):
    latitude = float(latitude)
    longitude = float(longitude)
    return {
        "name": name or "Unnamed hospital",
        "phone": phone or None,
        "opening_hours": opening_hours or None,
        "address": address or "",
        "lat": latitude,
        "lon": longitude,
        "directions": f"https://www.openstreetmap.org/directions?to={latitude}%2C{longitude}",
    }


def _unique_hospitals(facilities, latitude, longitude):
    unique = []
    seen = set()
    for facility in facilities:
        key = (round(facility["lat"], 5), round(facility["lon"], 5))
        if key not in seen:
            seen.add(key)
            unique.append(facility)
    unique.sort(key=lambda facility: _distance_km(
        latitude, longitude, facility["lat"], facility["lon"]
    ))
    return unique[:60]


def _distance_km(latitude, longitude, other_latitude, other_longitude):
    latitude = math.radians(latitude)
    other_latitude = math.radians(other_latitude)
    latitude_delta = other_latitude - latitude
    longitude_delta = math.radians(other_longitude - longitude)
    distance = (
        math.sin(latitude_delta / 2) ** 2
        + math.cos(latitude) * math.cos(other_latitude) * math.sin(longitude_delta / 2) ** 2
    )
    distance = min(1, max(0, distance))
    return 6371 * 2 * math.atan2(math.sqrt(distance), math.sqrt(1 - distance))


def _overpass_hospitals(latitude, longitude):
    query = f"""
    [out:json][timeout:12];
    (
      node["amenity"="hospital"](around:{HOSPITAL_SEARCH_RADIUS_KM * 1000},{latitude},{longitude});
      way["amenity"="hospital"](around:{HOSPITAL_SEARCH_RADIUS_KM * 1000},{latitude},{longitude});
      relation["amenity"="hospital"](around:{HOSPITAL_SEARCH_RADIUS_KM * 1000},{latitude},{longitude});
      node["healthcare"="hospital"](around:{HOSPITAL_SEARCH_RADIUS_KM * 1000},{latitude},{longitude});
      way["healthcare"="hospital"](around:{HOSPITAL_SEARCH_RADIUS_KM * 1000},{latitude},{longitude});
      relation["healthcare"="hospital"](around:{HOSPITAL_SEARCH_RADIUS_KM * 1000},{latitude},{longitude});
    );
    out center tags;
    """
    request = Request(
        "https://overpass-api.de/api/interpreter",
        data=urlencode({"data": query}).encode("utf-8"),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "PublicHealthAssistant/1.0",
        },
        method="POST",
    )
    payload = _read_json(request, timeout=12)
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
        raise ValueError("Overpass returned an invalid hospital response.")
    facilities = []
    for element in payload.get("elements", []):
        if not isinstance(element, dict):
            continue
        tags = element.get("tags", {})
        if not isinstance(tags, dict):
            continue
        if tags.get("amenity") != "hospital" and tags.get("healthcare") != "hospital":
            continue
        phone = tags.get("phone") or tags.get("contact:phone")
        opening_hours = tags.get("opening_hours")
        center = element.get("center", {})
        latitude_value = element.get("lat", center.get("lat"))
        longitude_value = element.get("lon", center.get("lon"))
        if latitude_value is None or longitude_value is None:
            continue
        address = ", ".join(
            part for part in (tags.get("addr:street"), tags.get("addr:city")) if part
        )
        try:
            facility = _facility(
                tags.get("name"),
                phone,
                opening_hours,
                address,
                latitude_value,
                longitude_value,
            )
        except (TypeError, ValueError):
            continue
        if _distance_km(latitude, longitude, facility["lat"], facility["lon"]) <= HOSPITAL_SEARCH_RADIUS_KM:
            facilities.append(facility)
    return _unique_hospitals(facilities, latitude, longitude)


def _nominatim_hospitals(latitude, longitude):
    latitude_delta = HOSPITAL_SEARCH_RADIUS_KM / 111.32
    longitude_delta = min(
        180,
        latitude_delta / max(abs(math.cos(math.radians(latitude))), 0.01),
    )
    viewbox = (
        max(-180, longitude - longitude_delta),
        min(90, latitude + latitude_delta),
        min(180, longitude + longitude_delta),
        max(-90, latitude - latitude_delta),
    )
    query = urlencode({
        "q": "hospital",
        "format": "jsonv2",
        "limit": "50",
        "bounded": "1",
        "viewbox": ",".join(str(value) for value in viewbox),
        "addressdetails": "1",
        "extratags": "1",
    })
    request = Request(
        f"https://nominatim.openstreetmap.org/search?{query}",
        headers={
            "User-Agent": "PublicHealthAssistant/1.0",
            "Accept": "application/json",
            "Accept-Language": "en",
        },
    )
    results = _read_json(request, timeout=10)
    if not isinstance(results, list):
        raise ValueError("Nominatim returned an invalid hospital response.")

    facilities = []
    for item in results:
        if not isinstance(item, dict):
            continue
        tags = item.get("extratags") or {}
        if not isinstance(tags, dict):
            continue
        is_hospital = (
            item.get("type") == "hospital"
            or tags.get("amenity") == "hospital"
            or tags.get("healthcare") == "hospital"
        )
        phone = tags.get("phone") or tags.get("contact:phone")
        opening_hours = tags.get("opening_hours")
        latitude_value = item.get("lat")
        longitude_value = item.get("lon")
        if not is_hospital or latitude_value is None or longitude_value is None:
            continue
        try:
            facility = _facility(
                item.get("name") or item.get("display_name", "").split(",")[0],
                phone,
                opening_hours,
                item.get("display_name", ""),
                latitude_value,
                longitude_value,
            )
        except (TypeError, ValueError):
            continue
        if _distance_km(latitude, longitude, facility["lat"], facility["lon"]) <= HOSPITAL_SEARCH_RADIUS_KM:
            facilities.append(facility)
    return _unique_hospitals(facilities, latitude, longitude)


def find_hospitals(latitude, longitude):
    overpass_error = None
    try:
        facilities = _overpass_hospitals(latitude, longitude)
        if facilities:
            return facilities
    except (OSError, ValueError) as error:
        overpass_error = error

    try:
        return _nominatim_hospitals(latitude, longitude)
    except (OSError, ValueError) as error:
        if overpass_error:
            raise OSError("OpenStreetMap hospital services are unavailable.") from error
        raise OSError("OpenStreetMap could not complete the hospital search.") from error
