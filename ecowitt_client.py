import datetime
import json
import os
import urllib.request

CARDINALS = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
]


def deg_to_cardinal(deg_val):
    """Convert wind direction degrees (0-360) to 16-point compass cardinal."""
    try:
        deg = float(deg_val) % 360.0
    except (TypeError, ValueError):
        return ""
    idx = int((deg + 11.25) // 22.5) % 16
    return CARDINALS[idx]


def _parse_num(val):
    """Extract leading float from strings like '49.3', '1.34 mph', '0.00 in/Hr'."""
    if val is None:
        return None
    text = str(val).strip()
    if not text:
        return None
    token = text.split()[0].rstrip("%")
    try:
        return float(token)
    except ValueError:
        return None


def parse_gw_livedata(raw, gw_ip=""):
    """Parse Ecowitt GW2000X /get_livedata_info JSON into a flat normalized dict."""
    common = {item.get("id"): item for item in raw.get("common_list", []) if isinstance(item, dict)}
    rain = {item.get("id"): item for item in raw.get("piezoRain", []) if isinstance(item, dict)}
    wh25_list = raw.get("wh25", [])
    indoor = wh25_list[0] if wh25_list and isinstance(wh25_list[0], dict) else {}

    out_item = common.get("0x02", {})
    feels_item = common.get("3", {})
    hum_item = common.get("0x07", {})
    dew_item = common.get("0x03", {})
    wind_item = common.get("0x0B", {})
    gust_item = common.get("0x0C", {})
    max_gust_item = common.get("0x19", {})
    dir_item = common.get("0x0A", {})
    solar_item = common.get("0x15", {})
    uv_item = common.get("0x17", {})

    rain_flag = rain.get("srain_piezo", {}).get("val", "0")
    rain_rate_item = rain.get("0x0E", {})
    rain_daily_item = rain.get("0x10", {})
    rain_event_item = rain.get("0x0D", {})

    wind_deg = _parse_num(dir_item.get("val"))
    return {
        "online": True,
        "gw_ip": gw_ip,
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "temp_unit": out_item.get("unit", "F"),
        "outdoor_temp": _parse_num(out_item.get("val")),
        "feels_like": _parse_num(feels_item.get("val")),
        "dew_point": _parse_num(dew_item.get("val")),
        "outdoor_humidity": str(hum_item.get("val", "")).strip(),
        "indoor_temp": _parse_num(indoor.get("intemp")),
        "indoor_unit": indoor.get("unit", "F"),
        "indoor_humidity": str(indoor.get("inhumi", "")).strip(),
        "pressure_rel": str(indoor.get("rel", "")).strip(),
        "wind_speed": _parse_num(wind_item.get("val")),
        "wind_speed_text": str(wind_item.get("val", "")).strip(),
        "wind_gust": _parse_num(gust_item.get("val")),
        "wind_max_daily": _parse_num(max_gust_item.get("val")),
        "wind_dir_deg": int(round(wind_deg)) if wind_deg is not None else None,
        "wind_dir_cardinal": deg_to_cardinal(wind_deg) if wind_deg is not None else "",
        "solar_rad": str(solar_item.get("val", "")).strip(),
        "uv_index": _parse_num(uv_item.get("val")),
        "is_raining": str(rain_flag) == "1",
        "rain_rate": _parse_num(rain_rate_item.get("val")),
        "rain_rate_text": str(rain_rate_item.get("val", "")).strip(),
        "rain_daily": _parse_num(rain_daily_item.get("val")),
        "rain_daily_text": str(rain_daily_item.get("val", "")).strip(),
        "rain_event_text": str(rain_event_item.get("val", "")).strip(),
    }


def fetch_ecowitt_livedata(gw_ip=None, timeout=2.5):
    """Fetch and parse live readings from the local Ecowitt GW2000X gateway."""
    ip = (gw_ip or os.environ.get("ECOWITT_GW_IP", "192.168.0.245")).strip()
    url = f"http://{ip}/get_livedata_info"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        return parse_gw_livedata(raw, gw_ip=ip)
    except Exception as exc:
        return {
            "online": False,
            "gw_ip": ip,
            "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "error": str(exc),
        }
