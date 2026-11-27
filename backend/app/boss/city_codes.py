import re

BOSS_CITY_CODES: dict[str, str] = {
    "全国": "100010000",
    "北京": "101010100",
    "上海": "101020100",
    "广州": "101280100",
    "深圳": "101280600",
    "杭州": "101210100",
    "南京": "101190100",
    "苏州": "101190400",
    "武汉": "101200100",
    "成都": "101270100",
    "西安": "101110100",
    "福州": "101230100",
    "厦门": "101230200",
    "泉州": "101230500",
    "长沙": "101250100",
    "郑州": "101180100",
    "重庆": "101040100",
    "天津": "101030100",
    "青岛": "101120200",
    "济南": "101120100",
    "合肥": "101220100",
    "宁波": "101210400",
    "无锡": "101190200",
    "东莞": "101281600",
    "佛山": "101280800",
    "珠海": "101280700",
    "大连": "101070200",
    "沈阳": "101070100",
    "南昌": "101240100",
    "昆明": "101290100",
}

_SPLIT_RE = re.compile(r"[·\-/\s,，、]+")


def _clean_city_token(token: str) -> str:
    cleaned = token.strip()
    if cleaned.endswith("市") and len(cleaned) >= 2:
        cleaned = cleaned[:-1]
    return cleaned


def normalize_city_name(city: str) -> str:
    raw = (city or "").strip()
    if not raw:
        return ""
    parts = [p for p in _SPLIT_RE.split(raw) if p]
    if not parts:
        return ""
    return _clean_city_token(parts[0])


def resolve_boss_city_code(city: str) -> str:
    norm = normalize_city_name(city)
    if norm in BOSS_CITY_CODES:
        return BOSS_CITY_CODES[norm]
    return BOSS_CITY_CODES["全国"]


def city_matches_targets(job_city: str, target_cities: list[str]) -> bool:
    targets = [_clean_city_token(c) for c in target_cities if c and c.strip()]
    if not targets or "全国" in targets:
        return True
    raw = (job_city or "").strip()
    if not raw:
        return True

    segments = [_clean_city_token(seg) for seg in _SPLIT_RE.split(raw) if seg]
    primary_segments = segments[:2] if segments else [_clean_city_token(raw)]
    for target in targets:
        if any(seg == target or seg.startswith(target) for seg in primary_segments):
            return True
    return False


def list_supported_cities() -> list[dict[str, str]]:
    return [{"name": name, "code": code} for name, code in BOSS_CITY_CODES.items()]
