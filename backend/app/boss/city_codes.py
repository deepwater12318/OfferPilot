"""Boss直聘城市编码映射与城市名匹配工具。

用于将用户配置的目标城市（如“北京”、“上海市”、“深圳·南山区”）标准化为
Boss直聘搜索 URL 所需的 9 位城市编码（如 `101010100`），并提供岗位城市匹配判断。
"""

import re

# Boss直聘官方城市编码字典（用于拼接 https://www.zhipin.com/web/geek/jobs?city={code}）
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

# 常见城市字符串分隔符（如“杭州·余杭区”、“北京-朝阳区”、“上海/浦东”）
_SPLIT_RE = re.compile(r"[·\-/\s,，、]+")


def _clean_city_token(token: str) -> str:
    """清理单个城市词元，去掉多余空白和末尾的“市”字（保留单字情况）。"""
    cleaned = token.strip()
    if cleaned.endswith("市") and len(cleaned) >= 2:
        cleaned = cleaned[:-1]
    return cleaned


def normalize_city_name(city: str) -> str:
    """从原始城市文本中提取并标准化主城市名（如 '北京市·朝阳区' -> '北京'）。"""
    raw = (city or "").strip()
    if not raw:
        return ""
    parts = [p for p in _SPLIT_RE.split(raw) if p]
    if not parts:
        return ""
    return _clean_city_token(parts[0])


def resolve_boss_city_code(city: str) -> str:
    """将城市名称解析为 Boss直聘城市编码，未收录城市默认回退到“全国”。"""
    norm = normalize_city_name(city)
    if norm in BOSS_CITY_CODES:
        return BOSS_CITY_CODES[norm]
    return BOSS_CITY_CODES["全国"]


def city_matches_targets(job_city: str, target_cities: list[str]) -> bool:
    """判断岗位所在城市是否命中用户设定的目标城市列表。

    规则：
    - 目标列表为空或包含“全国”时直接放行；
    - 岗位城市为空时默认放行（避免因页面字段缺失误杀）；
    - 仅取切分后的前两段（主城市/区级）做精确或前缀匹配，防止商圈/街道名误匹配。
    """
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
    """返回前端城市下拉选择器可用的支持城市列表。"""
    return [{"name": name, "code": code} for name, code in BOSS_CITY_CODES.items()]
