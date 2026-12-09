from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import time
from collections import deque
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser
from typing import Any

import httpx
from bs4 import BeautifulSoup
from openpyxl import Workbook
from PIL import Image

from . import db
from .config import (
    DEFAULT_TARGET_ITEMS,
    EXPORT_DIR,
    MAX_IMAGE_ITEMS,
    MAX_CANDIDATE_URLS,
    MAX_CRAWL_DEPTH,
    MAX_PAGES_PER_DOMAIN,
    MAX_RETRIES,
    MAX_TEXT_ITEMS,
    LIST_CRAWL_DEPTH,
    LIST_TARGET_ITEMS,
    PROCESSED_DIR,
    RAW_HTML_DIR,
    RAW_IMAGE_DIR,
    RAW_TEXT_DIR,
)
from .llm import OllamaClient


USER_AGENT = "DataSearch/0.1 (local research tool)"
TRANSACTION_QUERY_MARKERS = ("公司", "廠商", "推薦", "價格", "購買", "報價", "產品", "商品", "服務")
OFF_TOPIC_TITLE_MARKERS = (
    "公司", "廠商", "推薦", "價格", "購買", "報價", "產品", "商品", "服務",
    "專賣", "門市", "標示牌", "解說牌", "警告", "禁止",
)
LIST_NOISE_MARKERS = (
    "插枝繁殖", "扦插", "繁殖", "摘心", "修剪", "播種", "栽培", "種植",
    "灌溉", "施肥", "土壤", "日照", "分類", "清單", "列表", "指南", "基礎",
    "植物", "花卉", "樹木",
)
LIST_LINK_SKIP_MARKERS = (
    "首頁", "回首頁", "關於我們", "聯絡我們", "登入", "註冊", "會員中心",
    "購物車", "隱私權", "服務條款", "網站地圖", "搜尋結果", "分享",
)
LIST_QUERY_MARKERS = ("種類", "名稱", "清單", "列表", "列出", "有哪些", "名單")
PLANT_TOPIC_MARKERS = ("植物", "花卉", "園藝", "樹木", "草本", "木本", "蔬菜", "作物", "蕨類", "香草")
DISEASE_QUERY_MARKERS = ("病症", "疾病", "病名", "症狀", "病種", "病理")
DISEASE_TOPIC_MARKERS = ("病症", "疾病", "病名", "症狀", "病理", "感染", "臨床", "醫療", "衛教")
SENSOR_TOPIC_MARKERS = (
    "感測器", "感測", "電子鼻", "嗅覺", "氣味", "氣體", "sensor", "sensing",
    "e-nose", "electronic nose", "odor", "odour", "gas sensor", "sensor array", "voc",
)
NUMERIC_EVIDENCE_MARKERS = (
    "數值", "數據", "資料", "dataset", "data set", "measurement", "measured", "response",
    "concentration", "resistance", "voltage", "current", "signal", "ppm", "ppb", "table",
    "csv", "數值", "量測", "濃度", "輸出", "電阻", "電壓", "電流",
)
DISEASE_NON_NAME_ITEMS = {
    "病症", "疾病", "病名", "症狀", "病因", "病理", "診斷", "治療", "預防", "用藥",
    "藥物", "疫苗", "檢查", "併發症", "風險", "患者", "病人", "醫師", "衛教", "健康",
    "疾病分類", "疾病種類", "常見疾病", "常見病症", "疾病清單", "病症清單", "傳染病",
    "慢性病", "急性病", "感染", "醫療科別", "內科", "外科", "兒科", "婦產科",
}
LIST_NON_NAME_ITEMS = {
    "果實", "種子", "花粉", "毬果", "雌毬花", "雄毬花", "幼苗", "植物病害",
    "真菌病害", "病害", "病蟲害", "害蟲", "蟲害", "魚類", "乳牛", "鮑魚",
    "褐根病", "胸徑", "樹高", "冠幅", "喬木", "灌木", "闊葉林", "落葉林",
    "蕨類", "苔蘚", "肉桂家族", "樟腦油", "樟樹油", "樟腦丸", "二氯苯",
    "木本", "藤本", "草本", "綠葉", "針葉樹", "香菇", "木耳", "蘑菇", "微型蔬菜",
    "豆類", "奇亞籽", "辣椒種子", "橄欖種子", "黑西瓜子", "枯死松樹", "花蕾",
    "蛋白", "乳礦物鹽", "牛奶鹼性蛋白", "羅望子多糖", "抗氧化物質", "酸角種皮色素",
    "樟腦", "雞油", "印楝油",
    "侏羅紀", "PALMAE", "落葉", "秸桿", "畜便", "人糞尿", "石灰", "尿素",
    "磷酸二氫鉀", "硫酸亞鐵", "刺蛾", "葉蟎", "天牛", "金龜子", "多酚", "維生素 C",
    "亞麻油酸", "葉酸", "花青素", "保護眼睛", "歷史溯源", "波斯", "伊朗", "中國",
    "臨潼", "驪山", "秦唐文化", "張騫", "安石國", "漢代", "絲綢之路", "上林苑",
    "溫泉宮", "女媧氏", "吉祥物", "多子多福", "唐代", "宋代", "明清", "民俗",
    "傳統民俗", "石榴書畫", "石榴肚兜", "石榴餅模", "石榴篆刻", "石榴剪紙", "石榴發繡",
    "石榴攝影", "石榴荷包", "石榴地毯", "石榴麵塑", "石榴托盤", "石榴領帶", "中國服飾文化",
    "石榴裙", "花語詩文", "郭沫若", "楊萬里", "文化寓意", "國際", "西班牙", "國徽",
    "國花", "鐘馗", "西安市花", "插花主客", "草坪草", "空地", "大花香水", "木材",
    "飼料", "肥料", "工業原料", "園林規劃設計", "城市園林綠化", "內蒙古自治區", "鄂爾多斯市",
    "天驕人造板公司", "白樺脂醇", "槐花二醇", "葡萄糖", "葡萄糖醛酸", "槐花米甲素", "乙素",
    "丙素", "芸香甙", "黃酮", "鞣質", "銀杏葉", "銀杏樹", "銀杏果", "銀杏提取物",
    "銀杏製劑", "銀杏枕頭", "銀杏茶", "銀杏酒", "銀杏膏", "樟木子", "樟樹葉", "樟樹皮",
    "桑椹", "桑木", "枯枝", "樹皮", "桑杈", "車轅", "桑弧", "桑子酒", "桑葉", "桑枝",
    "桑白皮", "桑菊飲", "篩苗", "腐殖土", "泥炭土", "河沙", "無土培育", "蛭石", "珍珠岩",
    "營養液", "遲效性肥料", "休眠期", "血竭", "麒麟竭", "防腐劑", "蔡希陶", "昆明黑龍潭",
    "佛焰苞", "花萼", "花葯", "新會", "園林綠化", "木材價值", "醫藥用途",
    "紅樹", "禾草", "棗椰林", "Callitris", "Diospyros", "Ficus", "Tamarindus",
}
LIST_CODE_PATTERN = re.compile(r"^(?:PT|ID|NO?)[\s_-]*\d+$", re.IGNORECASE)
LIST_LATIN_GROUP_PATTERN = re.compile(r"(?:aceae|idae|ales)$", re.IGNORECASE)
LIST_MEASUREMENT_PATTERN = re.compile(
    r"(?:胸徑|樹高|冠幅|徑級|尺寸|公分|公尺|公頃|申請|租地|工作站|活動|資訊|推廣|展登場|管理處|"
    r"該樹|位於|生長|生育|樹況|砍除|認養|協力|商業銀行|枝條|冠狀變種|變種)"
)
LIST_ANIMAL_PATTERN = re.compile(
    r"(?:白蝶|鳥|蜥蜴|青蛙|魚類|乳牛|鮑魚|害蟲|蟲害|果蠅|雄蜂|毛蟲|蚜蟲|粉蝨|粉蠔|薊馬|"
    r"紅蜘蛛|象鼻蟲|大黃蜂|病$|殺菌劑|農藥|木炭|枯死)"
)
LIST_NON_PLANT_PATTERN = re.compile(
    r"(?:蛋白|多糖|色素|抗氧化|礦物鹽|種皮|物質$|精油|樹脂|油$|"
    r"糞尿|磷酸|硫酸|維生素|油酸|花青素|原料|飼料|肥料|木材|提取物|製劑|"
    r"歷史|文化|民俗|服飾|書畫|剪紙|攝影|地毯|麵塑|托盤|領帶|"
    r"形成|適應|乾旱|高溫|灌水|降雨|積雪|覆蓋|材料|植株|採收|每畝|公園|"
    r"市$|縣$|省$|自治區$|公司$|銀行$|規劃|設計|綠化|用途|價值)"
)
LIST_SENTENCE_PATTERN = re.compile(r"[，。；：:;,.!?！？~～]|\d")
LIST_SINGLE_LATIN_PATTERN = re.compile(r"^[A-Z][A-Z\s-]{3,}$")
LIST_SINGLE_LATIN_WORD_PATTERN = re.compile(r"^[A-Z][a-z]+$")
DISEASE_NOISE_PATTERN = re.compile(
    r"(?:症狀|病因|病理|治療|預防|診斷|檢查|用藥|藥物|疫苗|醫療科別|患者|病人|病例|衛教|"
    r"併發症|風險因子|風險|感染途徑|感染方式|就醫|照護|護理|分類|種類|清單|名錄|資料庫|網站|網址|"
    r"防治|指引|篩檢|計畫|措施|調整|新增|自主防疫|變異株|檢測|公告|"
    r"第[一二三四五六七八九十\d]+(?:類|型|項|章|頁))"
)
DISEASE_SUBTYPE_PATTERN = re.compile(r"^(?:[A-Za-z0-9]+|[一二三四五六七八九十]+)型$|^clade[\w-]+$", re.IGNORECASE)
DISEASE_DATE_PATTERN = re.compile(r"\d{4}/\d{1,2}/\d{1,2}")
DISEASE_CODE_PATTERN = re.compile(r"^[A-Z]{2,6}(?:[-/][A-Z0-9]+)?(?:\d+(?:\.\d+)*)?$", re.IGNORECASE)
DISEASE_CODE_ALLOWLIST = {"covid-19", "q fever", "bse"}
DISEASE_VECTOR_PATTERN = re.compile(r"(?:^.*(?:蜱|蠅|蚊)$)|^Deer fly$|^[A-Z][a-z]+(?: [a-z]+){1,3}$")
DISEASE_FORM_PATTERN = re.compile(r"型$")
DISEASE_SENTENCE_PUNCT_PATTERN = re.compile(r"[，。；：:;,.!?！？~～]")
_ROBOTS_CACHE: dict[str, bool] = {}


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_name(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", value)[:100]


def _domain(url: str) -> str:
    return (urlparse(url).netloc or "").lower().split(":")[0].removeprefix("www.")


def _same_domain(url: str, domains: set[str]) -> bool:
    normalized_domains = {str(domain).lower().removeprefix("www.") for domain in domains}
    return _domain(url) in normalized_domains


def _keyword_terms(query: str) -> list[str]:
    terms = [term.lower() for term in re.split(r"[\s,，、;；|]+", query) if term.strip()]
    cjk = "".join(char for char in query if "\u4e00" <= char <= "\u9fff")
    terms.extend(cjk[index : index + 2].lower() for index in range(max(0, len(cjk) - 1)))
    return list(dict.fromkeys(term for term in terms if len(term) >= 2))


def _is_relevant(query: str, title: str, content: str, plan: dict[str, Any] | None = None) -> bool:
    terms = _keyword_terms(query)
    if not terms:
        return True
    haystack = f"{title}\n{content[:8000]}".lower()
    query_lower = query.lower()
    title_and_url = title.lower()
    if not any(marker in query_lower for marker in TRANSACTION_QUERY_MARKERS):
        if any(marker in title_and_url for marker in OFF_TOPIC_TITLE_MARKERS):
            return False
    if any(marker in query for marker in LIST_QUERY_MARKERS):
        # List pages frequently use a category heading rather than repeating
        # the exact user phrase. Require a topic signal, then let the local
        # model decide which names are valid.
        if any(marker in query for marker in DISEASE_QUERY_MARKERS):
            return any(marker in haystack for marker in DISEASE_TOPIC_MARKERS)
        if "植物" in query and not any(marker in haystack for marker in PLANT_TOPIC_MARKERS):
            return False
        return any(term in haystack for term in terms if len(term) >= 2)
    motor_query = any(marker in query_lower for marker in ("馬達", "電動機", "直流", "dc motor", "dc-motor"))
    numeric_query = any(marker in query_lower for marker in ("電流", "轉速", "current", "speed", "rpm", "電壓", "規格", "數據"))
    plan_text = " ".join(
        [
            str(item)
            for item in ((plan or {}).get("text_queries", []) if isinstance(plan, dict) else [])
            if str(item).strip()
        ]
    ).casefold()
    sensor_query = any(marker.casefold() in f"{query_lower} {plan_text}" for marker in SENSOR_TOPIC_MARKERS)
    if sensor_query and (numeric_query or any(marker in f"{query_lower} {plan_text}" for marker in NUMERIC_EVIDENCE_MARKERS)):
        sensor_signal = any(marker.casefold() in haystack for marker in SENSOR_TOPIC_MARKERS)
        numeric_signal = any(marker.casefold() in haystack for marker in NUMERIC_EVIDENCE_MARKERS)
        if sensor_signal and numeric_signal:
            return True
    if motor_query and numeric_query:
        motor_signal = any(marker in haystack for marker in ("馬達", "電動機", "直流", "motor", "gearmotor", "dc motor"))
        numeric_signal = any(marker in haystack for marker in ("電流", "轉速", "current", "speed", "rpm", "voltage", "torque", "specification"))
        if motor_signal and numeric_signal:
            return True
    # Source discovery deliberately expands Chinese queries into English
    # synonyms.  Use those same plan terms here; otherwise a useful English
    # paper is rejected simply because the original query was Chinese.
    if isinstance(plan, dict):
        alternate_terms = []
        for alternate in plan.get("text_queries", []):
            alternate_terms.extend(_keyword_terms(str(alternate)))
        alternate_terms = [
            term for term in dict.fromkeys(alternate_terms)
            if term not in {"data", "dataset", "csv", "paper", "research", "article", "資料", "數據", "資料集", "研究", "論文"}
        ]
        matched_alternates = sum(1 for term in alternate_terms if term in haystack)
        if matched_alternates >= (2 if len(alternate_terms) >= 2 else 1):
            return True
    normalized_query = " ".join(query.lower().split())
    if normalized_query and normalized_query in haystack:
        return True
    matched_terms = sum(term in haystack for term in set(terms))
    required_terms = 1 if len(terms) == 1 else 2
    return matched_terms >= required_terms


def _clean_text(content: str) -> str:
    """Normalize extracted article text and remove repeated boilerplate lines."""
    lines: list[str] = []
    seen: set[str] = set()
    boilerplate = ("網站導覽", "cookie", "privacy policy", "隱私權政策", "登入", "註冊")
    for raw_line in content.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = " ".join(raw_line.split())
        if len(line) < 2:
            continue
        normalized = line.casefold()
        if normalized in seen:
            continue
        if len(line) <= 80 and any(marker.casefold() in normalized for marker in boilerplate):
            continue
        seen.add(normalized)
        lines.append(line)
    return "\n".join(lines).strip()


def _link_is_relevant(query: str, url: str, anchor_text: str) -> bool:
    """Only follow an internal link when its visible label or URL matches the query."""
    return _is_relevant(query, anchor_text, url)


def _list_link_is_relevant(url: str, anchor_text: str) -> bool:
    """Explore useful same-site pages for a large name-list task."""
    path = urlparse(url).path.lower()
    if any(path.endswith(extension) for extension in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".pdf", ".zip")):
        return False
    label = " ".join(anchor_text.split())
    if any(marker in label for marker in LIST_LINK_SKIP_MARKERS):
        return False
    topic_markers = (
        "植物", "花卉", "園藝", "樹木", "草本", "木本", "蔬菜", "作物", "香草", "花名",
        "病症", "疾病", "病名", "症狀", "病理", "醫療", "臨床", "衛教",
    )
    return len(label) >= 2 or any(marker in path for marker in topic_markers)


def _entity_label_for_query(query: str) -> str:
    if any(marker in query for marker in DISEASE_QUERY_MARKERS):
        return "病症名稱"
    if "植物" in query:
        return "植物名稱"
    if any(marker in query for marker in ("顏色", "色彩", "色名", "色號", "色碼")):
        return "顏色名稱"
    return "項目名稱"


def _list_extraction_context(plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "query": str(plan.get("query", "")),
        "collection_subject": str(plan.get("collection_subject", "")),
        "include_rules": [str(item) for item in plan.get("include_rules", []) if str(item).strip()],
        "exclude_rules": [str(item) for item in plan.get("exclude_rules", []) if str(item).strip()],
    }


def _clean_list_item(value: Any, entity_label: str = "項目名稱") -> str:
    item = " ".join(str(value).strip().split()).strip(" -•·,，。；;:：")
    if len(item) < 2 or len(item) > 60:
        return ""
    if LIST_CODE_PATTERN.fullmatch(item) or LIST_LATIN_GROUP_PATTERN.search(item) or LIST_SINGLE_LATIN_PATTERN.fullmatch(item):
        return ""
    if "病症" in entity_label or "疾病" in entity_label:
        if (
            item in DISEASE_NON_NAME_ITEMS
            or DISEASE_NOISE_PATTERN.search(item)
            or DISEASE_DATE_PATTERN.search(item)
            or DISEASE_SUBTYPE_PATTERN.fullmatch(item.replace(" ", ""))
            or (DISEASE_CODE_PATTERN.fullmatch(item.replace(" ", "")) and item.casefold() not in DISEASE_CODE_ALLOWLIST)
            or DISEASE_VECTOR_PATTERN.fullmatch(item)
        ):
            return ""
        if DISEASE_SENTENCE_PUNCT_PATTERN.search(item) and (not re.search(r"[A-Za-z0-9]", item) or re.search(r"\d", item)):
            return ""
        if not re.search(r"[A-Za-z0-9]", item) and len(item) > 18:
            return ""
        if DISEASE_FORM_PATTERN.search(item) and not re.search(r"(?:病|症|炎|感染|癌|腫瘤|肺炎|肝炎|腦炎|菌血症|症候群)$", item):
            return ""
        return item
    if "植物" in entity_label:
        if (
            LIST_SINGLE_LATIN_WORD_PATTERN.fullmatch(item)
            or item in LIST_NON_NAME_ITEMS
            or LIST_MEASUREMENT_PATTERN.search(item)
            or LIST_ANIMAL_PATTERN.search(item)
            or LIST_NON_PLANT_PATTERN.search(item)
        ):
            return ""
        if LIST_SENTENCE_PATTERN.search(item) and not re.search(r"[A-Za-z]", item):
            return ""
        if "植物" not in item and not re.search(r"[A-Za-z]", item) and len(item) > 12:
            return ""
        if any(marker in item for marker in LIST_NOISE_MARKERS):
            return ""
        if item.endswith(("科", "屬", "目", "綱", "門", "界")):
            return ""
        return item
    if LIST_SINGLE_LATIN_WORD_PATTERN.fullmatch(item):
        return ""
    if LIST_SENTENCE_PATTERN.search(item) and not re.search(r"[A-Za-z0-9]", item):
        return ""
    if not re.search(r"[A-Za-z0-9]", item) and len(item) > 18:
        return ""
    return item


def _target_count(plan: dict[str, Any], kind: str = "text") -> int:
    """Return the post-cleaning target for one data stream."""
    if kind == "list":
        value = plan.get("list_target") or plan.get("target_count") or LIST_TARGET_ITEMS
    elif kind == "image":
        value = plan.get("image_target") or plan.get("target_count") or MAX_IMAGE_ITEMS
    else:
        value = plan.get("target_count") or (LIST_TARGET_ITEMS if plan.get("intent_type") == "list" else DEFAULT_TARGET_ITEMS)
    try:
        return max(1, min(int(value), 10000))
    except (TypeError, ValueError):
        return DEFAULT_TARGET_ITEMS


def _is_pagination_link(current_url: str, link: str, anchor: Any) -> bool:
    """Recognize common pagination links without relying on a site-specific CSS selector."""
    if link == current_url:
        return False
    text = " ".join(anchor.get_text(" ", strip=True).split()).casefold()
    rel = " ".join(anchor.get("rel", [])).casefold()
    if rel in {"next", "prev", "previous"} or any(token in text for token in ("下一頁", "上一頁", "next", "previous", "›", "»", "‹", "«")):
        return True
    if text.isdigit() and len(text) <= 4:
        return True
    parsed = urlparse(link)
    current = urlparse(current_url)
    if parsed.path != current.path and re.search(r"/(?:page|p)/\d+/?$", parsed.path, re.IGNORECASE):
        return True
    query_keys = set(parse_query_keys(parsed.query))
    return bool(query_keys.intersection({"page", "p", "offset", "start", "from", "cursor", "after"}))


def parse_query_keys(query: str) -> list[str]:
    """Small dependency-free query-key parser used by pagination detection."""
    return [part.split("=", 1)[0].strip().casefold() for part in query.split("&") if part.strip()]


def _extract_html_list_candidates(html: str, entity_label: str) -> list[str]:
    """Extract obvious list/table/name candidates before invoking Ollama."""
    soup = BeautifulSoup(html, "html.parser")
    selectors = (
        "main li", "article li", "[role='main'] li", "main td", "article td",
        "main h2", "main h3", "article h2", "article h3", "[itemprop='name']",
    )
    candidates: list[str] = []
    seen: set[str] = set()
    for selector in selectors:
        for node in soup.select(selector):
            value = _clean_list_item(node.get_text(" ", strip=True), entity_label)
            key = value.casefold()
            if value and key not in seen:
                seen.add(key)
                candidates.append(value)
    return candidates[:300]


def _robots_allowed(url: str) -> bool:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return False
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    if robots_url in _ROBOTS_CACHE:
        return _ROBOTS_CACHE[robots_url]
    try:
        response = httpx.get(robots_url, headers={"User-Agent": USER_AGENT}, timeout=10)
        if response.status_code >= 400:
            _ROBOTS_CACHE[robots_url] = True
            return True
        parser = RobotFileParser()
        parser.set_url(robots_url)
        parser.parse(response.text.splitlines())
        allowed = parser.can_fetch(USER_AGENT, url)
        _ROBOTS_CACHE[robots_url] = allowed
        return allowed
    except httpx.HTTPError:
        _ROBOTS_CACHE[robots_url] = True
        return True


def _fetch(url: str) -> httpx.Response | None:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = httpx.get(
                url,
                headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.7"},
                follow_redirects=True,
                timeout=25,
            )
            response.raise_for_status()
            return response
        except httpx.HTTPStatusError as error:
            # 404/403 等 4xx 重試也不會成功，只有 429 與 5xx 才重試
            status = error.response.status_code
            if 400 <= status < 500 and status != 429:
                return None
            if attempt < MAX_RETRIES:
                time.sleep(attempt)
        except httpx.HTTPError:
            if attempt < MAX_RETRIES:
                time.sleep(attempt)
    return None


def _extract_text(html: str) -> str:
    try:
        import trafilatura

        extracted = trafilatura.extract(html, include_comments=False, include_tables=True)
        if extracted:
            return extracted.strip()
    except Exception:  # noqa: BLE001 - fallback parser is still useful
        pass
    soup = BeautifulSoup(html, "html.parser")
    for element in soup(["script", "style", "nav", "footer", "header", "aside"]):
        element.decompose()
    return soup.get_text("\n", strip=True)


def _page_title(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.find("title")
    return title.get_text(" ", strip=True) if title else ""


def _store_document(task_id: str, url: str, html: str, title: str, content: str, reason: str) -> int:
    digest = _hash_bytes(content.encode("utf-8", errors="ignore"))
    stem = f"{task_id}_{digest[:16]}"
    html_path = RAW_HTML_DIR / f"{stem}.html"
    text_path = RAW_TEXT_DIR / f"{stem}.txt"
    html_path.write_text(html, encoding="utf-8")
    text_path.write_text(content, encoding="utf-8")
    return db.insert_document(
        {
            "task_id": task_id,
            "source_url": url,
            "title": title,
            "content": content,
            "content_path": str(text_path.relative_to(RAW_HTML_DIR.parent.parent)).replace("\\", "/"),
            "html_path": str(html_path.relative_to(RAW_HTML_DIR.parent.parent)).replace("\\", "/"),
            "content_hash": digest,
            "language": "unknown",
            "relevance_reason": reason,
        }
    )


def _store_image(task_id: str, source_url: str, page_url: str, data: bytes, metadata: dict[str, Any]) -> None:
    digest = _hash_bytes(data)
    mime = metadata.get("mime_type") or "image/jpeg"
    extension = mimetypes.guess_extension(mime) or ".jpg"
    if extension == ".jpe":
        extension = ".jpg"
    path = RAW_IMAGE_DIR / f"{task_id}_{digest[:20]}{extension}"
    path.write_bytes(data)
    db.insert_image(
        {
            "task_id": task_id,
            "source_url": source_url,
            "page_url": page_url,
            "image_path": str(path.relative_to(RAW_IMAGE_DIR.parent.parent)).replace("\\", "/"),
            **metadata,
        }
    )


def _crawl_text(
    task_id: str,
    plan: dict[str, Any],
    domains: list[str],
    stats: dict[str, int] | None = None,
    list_rows: list[dict[str, Any]] | None = None,
    list_seen: set[str] | None = None,
    numeric_rows: list[dict[str, Any]] | None = None,
    numeric_seen: set[str] | None = None,
) -> int:
    if not domains:
        return 0
    stats = stats if stats is not None else {}
    domain_set = set(domains)
    seeds = [source["result_url"] for source in db.selected_sources(task_id, "text")]
    queue: deque[tuple[str, int]] = deque((seed, 0) for seed in seeds)
    visited: set[str] = set()
    domain_visits: dict[str, int] = {}
    count = 0
    list_mode = plan.get("intent_type") == "list"
    numeric_mode = plan.get("intent_type") == "numeric"
    list_target = _target_count(plan, "list") if list_mode else 0
    numeric_target = _target_count(plan, "numeric") if numeric_mode else 0
    list_client = OllamaClient() if list_mode else None
    numeric_client = OllamaClient() if numeric_mode else None
    entity_label = _entity_label_for_query(str(plan.get("query", "")))
    list_context = _list_extraction_context(plan)
    list_rows = list_rows if list_rows is not None else []
    list_seen = list_seen if list_seen is not None else set()
    numeric_rows = numeric_rows if numeric_rows is not None else []
    numeric_seen = numeric_seen if numeric_seen is not None else set()
    crawl_depth = LIST_CRAWL_DEPTH if list_mode else MAX_CRAWL_DEPTH
    db.update_task(
        task_id,
        progress_json={
            "stage": "starting_text",
            "text_count": 0,
            "image_count": 0,
            "visited": 0,
            "candidate_queue": len(queue),
            "selected_domains": len(domain_set),
            "target_count": list_target if list_mode else numeric_target if numeric_mode else _target_count(plan, "text"),
            **({"list_count": 0, "list_target": list_target} if list_mode else {}),
            **({"numeric_count": 0, "numeric_target": numeric_target} if numeric_mode else {}),
        },
    )
    while (
        queue
        and count < MAX_TEXT_ITEMS
        and len(visited) < MAX_CANDIDATE_URLS
        and (not list_mode or len(list_rows) < list_target)
        and (not numeric_mode or len(numeric_rows) < numeric_target)
    ):
        url, depth = queue.popleft()
        url = url.split("#", 1)[0]
        if url in visited or not _same_domain(url, domain_set):
            continue
        domain = _domain(url)
        if domain_visits.get(domain, 0) >= MAX_PAGES_PER_DOMAIN:
            stats["domain_page_limit"] = stats.get("domain_page_limit", 0) + 1
            continue
        visited.add(url)
        domain_visits[domain] = domain_visits.get(domain, 0) + 1
        progress = {
            "stage": "fetching",
            "text_count": count,
            "image_count": 0,
            "visited": len(visited),
            "candidate_queue": len(queue),
            "selected_domains": len(domain_set),
            "current_url": url,
            "current_domain": domain,
            "last_updated": db.now_iso(),
            "numeric_count": len(numeric_rows),
            **({"list_count": len(list_rows), "list_target": list_target} if list_mode else {}),
            **({"numeric_target": numeric_target} if numeric_mode else {}),
        }
        db.update_task(task_id, progress_json=progress)
        if not _robots_allowed(url):
            stats["robots_blocked"] = stats.get("robots_blocked", 0) + 1
            continue
        response = _fetch(url)
        if response is None or "text/html" not in response.headers.get("content-type", "text/html"):
            stats["request_failed_or_non_html"] = stats.get("request_failed_or_non_html", 0) + 1
            continue
        html = response.text
        title = _page_title(html)
        content = _clean_text(_extract_text(html))
        query = str(plan.get("query", ""))
        if len(content) < 120:
            stats["filtered_short"] = stats.get("filtered_short", 0) + 1
        elif not _is_relevant(query, title, content, plan):
            stats["filtered_out_of_scope"] = stats.get("filtered_out_of_scope", 0) + 1
        else:
            digest = _hash_bytes(content.encode("utf-8", errors="ignore"))
            if db.document_hash_exists(task_id, digest):
                stats["filtered_duplicates"] = stats.get("filtered_duplicates", 0) + 1
            else:
                document_id = _store_document(task_id, str(response.url), html, title, content, "query-relevant")
                count += 1
                if list_mode or numeric_mode:
                    db.update_task(
                        task_id,
                        progress_json={
                            "stage": "llm_extract",
                            "text_count": count,
                            "image_count": 0,
                            "visited": len(visited),
                            "candidate_queue": len(queue),
                            "selected_domains": len(domain_set),
                            "current_url": str(response.url),
                            "current_document": title[:160],
                            "last_updated": db.now_iso(),
                            "numeric_count": len(numeric_rows),
                            **({"list_count": len(list_rows), "list_target": list_target} if list_mode else {}),
                            **({"numeric_target": numeric_target} if numeric_mode else {}),
                        },
                    )
                if list_mode and list_client is not None and len(list_rows) < list_target:
                    html_items = _extract_html_list_candidates(html, entity_label)
                    extracted = list_client.extract_list(
                        content,
                        entity_label,
                        list_context["query"],
                        list_context["collection_subject"],
                        list_context["include_rules"],
                        list_context["exclude_rules"],
                    )
                    model_items = extracted.get("items", [])
                    candidates = list(dict.fromkeys([*html_items, *model_items]))
                    validated_items = list_client.validate_list_items(
                        candidates,
                        entity_label,
                        list_context["query"],
                        list_context["collection_subject"],
                        list_context["include_rules"],
                        list_context["exclude_rules"],
                    )
                    cleaned_items: list[str] = []
                    for raw_item in validated_items:
                        if len(list_rows) >= list_target:
                            break
                        normalized = _clean_list_item(raw_item, entity_label)
                        key = normalized.casefold()
                        if not normalized or key in list_seen:
                            continue
                        list_seen.add(key)
                        cleaned_items.append(normalized)
                        list_rows.append(
                            {
                                "名稱": normalized,
                                "來源網址": str(response.url),
                                "文章標題": title,
                                "文件ID": document_id,
                            }
                        )
                    db.insert_extraction(task_id, document_id, {"items": cleaned_items})
                    db.update_task(
                        task_id,
                        progress_json={
                            "stage": "text",
                            "text_count": count,
                            "image_count": 0,
                            "visited": len(visited),
                            "list_count": len(list_rows),
                            "list_target": list_target,
                            "selected_domains": len(domain_set),
                            "current_url": str(response.url),
                            "last_updated": db.now_iso(),
                        },
                    )
                if numeric_mode and numeric_client is not None and len(numeric_rows) < numeric_target:
                    extracted = numeric_client.extract_records(content, plan.get("field_proposal", []))
                    db.insert_extraction(task_id, document_id, extracted)
                    for record in extracted.get("records", []):
                        if not isinstance(record, dict):
                            continue
                        if not any(value not in (None, "", []) for value in record.values()):
                            continue
                        signature = f"{document_id}:{json.dumps(record, ensure_ascii=False, sort_keys=True)}"
                        if signature in numeric_seen:
                            continue
                        numeric_seen.add(signature)
                        numeric_rows.append(record)
                        if len(numeric_rows) >= numeric_target:
                            break
                    db.update_task(
                        task_id,
                        progress_json={
                            "stage": "text",
                            "text_count": count,
                            "image_count": 0,
                            "visited": len(visited),
                            "candidate_queue": len(queue),
                            "numeric_count": len(numeric_rows),
                            "numeric_target": numeric_target,
                            "selected_domains": len(domain_set),
                            "current_url": str(response.url),
                            "last_updated": db.now_iso(),
                        },
                    )
                if not list_mode and not numeric_mode:
                    db.update_task(
                        task_id,
                        progress_json={
                            "stage": "text_saved",
                            "text_count": count,
                            "image_count": 0,
                            "visited": len(visited),
                            "candidate_queue": len(queue),
                            "selected_domains": len(domain_set),
                            "current_url": str(response.url),
                            "last_updated": db.now_iso(),
                        },
                    )
        if depth >= crawl_depth:
            continue
        soup = BeautifulSoup(html, "html.parser")
        for anchor in soup.select("a[href]"):
            link = urljoin(str(response.url), anchor.get("href", "")).split("#", 1)[0]
            anchor_text = anchor.get_text(" ", strip=True)
            pagination = _is_pagination_link(str(response.url), link, anchor)
            if (
                link.startswith(("http://", "https://"))
                and _same_domain(link, domain_set)
                and link not in visited
                and (pagination or (_list_link_is_relevant(link, anchor_text) if list_mode else _link_is_relevant(query, link, anchor_text)))
            ):
                if len(visited) + len(queue) >= MAX_CANDIDATE_URLS:
                    break
                queue.append((link, depth + 1))
    return count


def _crawl_images(task_id: str, domains: list[str], plan: dict[str, Any] | None = None) -> int:
    if not domains:
        return 0
    plan = plan or {}
    domain_set = set(domains)
    count = 0
    target = _target_count(plan, "image")
    seen: set[str] = set()
    db.update_task(
        task_id,
        progress_json={
            "stage": "starting_image",
            "text_count": 0,
            "image_count": 0,
            "image_target": target,
            "selected_domains": len(domain_set),
        },
    )
    for source in db.selected_sources(task_id, "image"):
        if count >= target:
            break
        page_url = source.get("result_url", "")
        image_url = source.get("asset_url") or ""
        if not image_url or image_url in seen or source.get("domain") not in domain_set:
            continue
        seen.add(image_url)
        db.update_task(
            task_id,
            progress_json={
                "stage": "fetching_image",
                "text_count": 0,
                "image_count": count,
                "image_target": target,
                "selected_domains": len(domain_set),
                "current_url": image_url,
                "current_page_url": page_url,
                "last_updated": db.now_iso(),
            },
        )
        if not _robots_allowed(image_url):
            continue
        response = _fetch(image_url)
        if response is None:
            continue
        data = response.content
        if len(data) > 25 * 1024 * 1024:
            continue
        mime = response.headers.get("content-type", "").split(";", 1)[0].lower()
        try:
            with Image.open(BytesIO(data)) as image:
                image.load()
                width, height = image.size
                if width < 64 or height < 64:
                    continue
                detected_mime = Image.MIME.get(image.format, mime or "image/jpeg")
        except Exception:  # noqa: BLE001 - malformed image is skipped
            continue
        _store_image(
            task_id,
            image_url,
            page_url,
            data,
            {
                "title": source.get("title", ""),
                "alt_text": source.get("snippet", ""),
                "width": width,
                "height": height,
                "mime_type": detected_mime,
            },
        )
        count += 1
        db.update_task(
            task_id,
            progress_json={
                "stage": "image_saved",
                "text_count": 0,
                "image_count": count,
                "image_target": target,
                "selected_domains": len(domain_set),
                "current_url": image_url,
                "last_updated": db.now_iso(),
            },
        )
    return count


def _write_processed_manifest(task_id: str, summary: dict[str, Any]) -> None:
    target = PROCESSED_DIR / task_id
    target.mkdir(parents=True, exist_ok=True)
    manifest = target / "manifest.jsonl"
    with manifest.open("w", encoding="utf-8") as handle:
        for document in db.list_documents(task_id, limit=MAX_TEXT_ITEMS):
            handle.write(json.dumps({"type": "text", **document}, ensure_ascii=False) + "\n")
        for image in db.list_images(task_id, limit=MAX_IMAGE_ITEMS):
            handle.write(json.dumps({"type": "image", **image}, ensure_ascii=False) + "\n")
    (target / "cleaning_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


def _format_sheet(sheet) -> None:
    sheet.freeze_panes = "A2"
    if sheet.max_row > 1:
        sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        width = min(max(len(str(cell.value or "")) for cell in column) + 2, 60)
        sheet.column_dimensions[column[0].column_letter].width = width


def _write_sheet(workbook: Workbook, title: str, headers: list[str], rows: list[dict[str, Any]]) -> None:
    sheet = workbook.create_sheet(title)
    sheet.append(headers)
    for row in rows:
        sheet.append([row.get(header, "") for header in headers])
    _format_sheet(sheet)


def _typed_numeric_value(value: Any) -> Any:
    """Keep scalar numeric values as Excel numbers without collapsing ranges."""
    if value is None or isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if not isinstance(value, str):
        return value
    text = " ".join(value.replace("，", ",").split()).strip()
    if not text or re.search(r"\d\s*(?:[-–—~～]|至|到)\s*\d", text):
        return value
    matches = re.findall(r"[-+]?\d+(?:\.\d+)?", text.replace(",", ""))
    if len(matches) != 1:
        return value
    number = float(matches[0])
    return int(number) if number.is_integer() else number


def _export_dataset_excel(
    task_id: str,
    plan: dict[str, Any],
    documents: list[dict[str, Any]],
    images: list[dict[str, Any]],
    summary: dict[str, Any],
    precomputed_list_rows: list[dict[str, Any]] | None = None,
) -> str | None:
    """Export every collection, not only numeric tasks, with a cleaning report."""
    output = EXPORT_DIR / f"{task_id}.xlsx"
    summary["storage_paths"]["excel"] = str(output.resolve())
    workbook = Workbook()
    workbook.remove(workbook.active)

    list_rows: list[dict[str, Any]] = []
    if plan.get("intent_type") == "list" and precomputed_list_rows is not None:
        list_rows = precomputed_list_rows[: max(1, int(plan.get("list_target") or LIST_TARGET_ITEMS))]
    elif plan.get("intent_type") == "list" and documents:
        client = OllamaClient()
        entity_label = _entity_label_for_query(str(plan.get("query", "")))
        list_context = _list_extraction_context(plan)
        list_target = max(1, int(plan.get("list_target") or LIST_TARGET_ITEMS))
        seen_items: set[str] = set()
        cached_extractions = {item["document_id"]: item["payload"] for item in db.list_extractions(task_id)}
        for index, document in enumerate(documents, start=1):
            db.update_task(
                task_id,
                progress_json={
                    "stage": "list_extract",
                    "text_count": index,
                    "image_count": len(images),
                    "list_count": len(list_rows),
                    "list_target": list_target,
                },
            )
            document_id = int(document["id"])
            reused = document_id in cached_extractions
            extracted = cached_extractions.get(document_id) or client.extract_list(
                document.get("content", ""),
                entity_label,
                list_context["query"],
                list_context["collection_subject"],
                list_context["include_rules"],
                list_context["exclude_rules"],
            )
            validated_items = client.validate_list_items(
                extracted.get("items", []),
                entity_label,
                list_context["query"],
                list_context["collection_subject"],
                list_context["include_rules"],
                list_context["exclude_rules"],
            )
            cleaned_items: list[str] = []
            for item in validated_items:
                if len(list_rows) >= list_target:
                    break
                normalized = _clean_list_item(item, entity_label)
                key = normalized.casefold()
                if not normalized or key in seen_items:
                    continue
                seen_items.add(key)
                cleaned_items.append(normalized)
                list_rows.append(
                    {
                        "名稱": normalized,
                        "來源網址": document.get("source_url", ""),
                        "文章標題": document.get("title", ""),
                        "文件ID": document.get("id", ""),
                    }
                )
            # Only keep the post-cleaning list as the formal extraction result.
            # Raw model candidates can include operations such as "修剪" even
            # when the workbook correctly excludes them.
            if not reused:
                db.insert_extraction(task_id, document_id, {"items": cleaned_items})
            if len(list_rows) >= list_target:
                break
    if plan.get("intent_type") == "list":
        summary["list_count"] = len(list_rows)
        summary["list_target"] = max(1, int(plan.get("list_target") or LIST_TARGET_ITEMS))
        summary["list_target_reached"] = len(list_rows) >= summary["list_target"]
        summary["list_shortfall"] = max(0, summary["list_target"] - len(list_rows))
        summary["list_items"] = [row["名稱"] for row in list_rows]
    if list_rows:
        _write_sheet(workbook, "名稱清單", ["名稱", "來源網址", "文章標題", "文件ID"], list_rows)

    text_rows = [
        {
            "文件ID": document.get("id", ""),
            "文章標題": document.get("title", ""),
            "來源網址": document.get("source_url", ""),
            "來源網域": _domain(document.get("source_url", "")),
            "清洗後文字": document.get("content", "")[:32700],
            "完整文字檔": document.get("content_path", ""),
            "原始HTML檔": document.get("html_path", ""),
            "文字字數": len(document.get("content", "")),
            "內容雜湊": document.get("content_hash", ""),
            "抓取時間": document.get("crawled_at", ""),
        }
        for document in documents
    ]
    text_headers = [
        "文件ID", "文章標題", "來源網址", "來源網域", "清洗後文字", "完整文字檔",
        "原始HTML檔", "文字字數", "內容雜湊", "抓取時間",
    ]
    if text_rows:
        _write_sheet(workbook, "文字資料", text_headers, text_rows)

    fields = plan.get("field_proposal", [])
    numeric_rows: list[dict[str, Any]] = []
    if plan.get("intent_type") == "numeric" and fields and documents:
        client = OllamaClient()
        numeric_target = _target_count(plan, "numeric")
        cached_extractions = {item["document_id"]: item["payload"] for item in db.list_extractions(task_id)}
        numeric_seen: set[str] = set()
        for index, document in enumerate(documents, start=1):
            if len(numeric_rows) >= numeric_target:
                break
            db.update_task(
                task_id,
                progress_json={
                    "stage": "extract",
                    "text_count": index,
                    "image_count": len(db.list_images(task_id, 1)),
                    "numeric_count": len(numeric_rows),
                    "numeric_target": numeric_target,
                },
            )
            document_id = int(document["id"])
            extracted = cached_extractions.get(document_id) or client.extract_records(document.get("content", ""), fields)
            for record in extracted.get("records", []):
                if isinstance(record, dict):
                    if not any(value not in (None, "", []) for value in record.values()):
                        continue
                    signature = f"{document.get('id', '')}:{json.dumps(record, ensure_ascii=False, sort_keys=True)}"
                    if signature in numeric_seen:
                        continue
                    numeric_seen.add(signature)
                    cleaned_record = dict(record)
                    for field in fields:
                        field_name = str(field.get("name", "")).strip()
                        if field_name in cleaned_record:
                            cleaned_record[field_name] = _typed_numeric_value(cleaned_record[field_name])
                    numeric_rows.append({
                        **cleaned_record,
                        "來源網址": document.get("source_url", ""),
                        "文章標題": document.get("title", ""),
                        "文件ID": document.get("id", ""),
                    })
                    if len(numeric_rows) >= numeric_target:
                        break
            if document_id not in cached_extractions:
                db.insert_extraction(task_id, document_id, extracted)
    summary["numeric_count"] = len(numeric_rows)
    if plan.get("intent_type") == "numeric":
        summary["numeric_target"] = _target_count(plan, "numeric")
        summary["numeric_target_reached"] = len(numeric_rows) >= summary["numeric_target"]
        summary["numeric_shortfall"] = max(0, summary["numeric_target"] - len(numeric_rows))
    if numeric_rows:
        numeric_headers = list(dict.fromkeys(key for row in numeric_rows for key in row))
        _write_sheet(workbook, "數值資料", numeric_headers, numeric_rows)

    image_rows = [
        {
            "圖片ID": image.get("id", ""),
            "圖片標題": image.get("title", ""),
            "圖片來源網址": image.get("source_url", ""),
            "來源頁面": image.get("page_url", ""),
            "本機圖片檔": image.get("image_path", ""),
            "替代文字": image.get("alt_text", ""),
            "寬度": image.get("width", ""),
            "高度": image.get("height", ""),
            "格式": image.get("mime_type", ""),
            "抓取時間": image.get("crawled_at", ""),
        }
        for image in images
    ]
    if image_rows:
        _write_sheet(
            workbook,
            "圖片資料",
            ["圖片ID", "圖片標題", "圖片來源網址", "來源頁面", "本機圖片檔", "替代文字", "寬度", "高度", "格式", "抓取時間"],
            image_rows,
        )

    report_rows = [
        {"項目": key, "數值": value}
        for key, value in summary.items()
        if key not in {"storage_paths", "list_items"}
    ]
    report_rows.extend({"項目": key, "數值": value} for key, value in summary["storage_paths"].items())
    _write_sheet(workbook, "清洗報告", ["項目", "數值"], report_rows)
    workbook.active = 0
    workbook.save(output)
    return str(output)


def run_task(task_id: str, selected_text_domains: list[str], selected_image_domains: list[str]) -> None:
    task = db.get_task(task_id)
    if not task:
        return
    plan = task["plan"]
    db.update_task(task_id, status="crawling", started_at=db.now_iso(), error=None)
    db.update_task(
        task_id,
        progress_json={
            "stage": "starting",
            "text_count": 0,
            "image_count": 0,
            "selected_text_domains": len(selected_text_domains),
            "selected_image_domains": len(selected_image_domains),
            "target_count": _target_count(plan, "list" if plan.get("intent_type") == "list" else "text"),
        },
    )
    try:
        crawl_stats: dict[str, int] = {}
        live_list_rows: list[dict[str, Any]] = []
        live_list_seen: set[str] = set()
        live_numeric_rows: list[dict[str, Any]] = []
        live_numeric_seen: set[str] = set()
        text_count = (
            _crawl_text(
                task_id,
                plan,
                selected_text_domains,
                crawl_stats,
                live_list_rows,
                live_list_seen,
                live_numeric_rows,
                live_numeric_seen,
            )
            if plan.get("mode") in {"text", "mixed"}
            else 0
        )
        image_count = _crawl_images(task_id, selected_image_domains, plan) if plan.get("mode") in {"image", "mixed"} else 0
        documents = db.search_documents("", task_id=task_id, limit=MAX_TEXT_ITEMS)
        images = db.list_images(task_id, limit=MAX_IMAGE_ITEMS)
        summary: dict[str, Any] = {
            "text_count": text_count,
            "image_count": image_count,
            "data_type": plan.get("data_type", plan.get("intent_type", "general")),
            "target_count": _target_count(plan, "image" if plan.get("mode") == "image" else "text"),
            "cleaned_documents": text_count,
            "numeric_count": len(live_numeric_rows),
            "filtered_out_of_scope": crawl_stats.get("filtered_out_of_scope", 0),
            "filtered_short": crawl_stats.get("filtered_short", 0),
            "filtered_duplicates": crawl_stats.get("filtered_duplicates", 0),
            "robots_blocked": crawl_stats.get("robots_blocked", 0),
            "request_failed_or_non_html": crawl_stats.get("request_failed_or_non_html", 0),
            "retry_policy": f"up to {MAX_RETRIES} attempts per request",
            "storage_paths": {
                "raw_html": str(RAW_HTML_DIR.resolve()),
                "raw_text": str(RAW_TEXT_DIR.resolve()),
                "raw_images": str(RAW_IMAGE_DIR.resolve()),
                "processed": str((PROCESSED_DIR / task_id).resolve()),
                "excel": None,
            },
        }
        if plan.get("intent_type") == "list":
            summary["list_target"] = _target_count(plan, "list")
            summary["list_count"] = len(live_list_rows)
            summary["list_target_reached"] = len(live_list_rows) >= summary["list_target"]
            summary["list_shortfall"] = max(0, summary["list_target"] - len(live_list_rows))
            summary["list_items"] = [row["名稱"] for row in live_list_rows]
        if plan.get("intent_type") == "numeric":
            summary["numeric_target"] = _target_count(plan, "numeric")
            summary["numeric_target_reached"] = len(live_numeric_rows) >= summary["numeric_target"]
            summary["numeric_shortfall"] = max(0, summary["numeric_target"] - len(live_numeric_rows))
        if plan.get("mode") == "image":
            summary["image_target"] = _target_count(plan, "image")
            summary["image_target_reached"] = image_count >= summary["image_target"]
            summary["image_shortfall"] = max(0, summary["image_target"] - image_count)
        if plan.get("intent_type") == "list":
            summary["target_reached"] = summary["list_target_reached"]
            summary["shortfall"] = summary["list_shortfall"]
        elif plan.get("intent_type") == "numeric":
            summary["target_reached"] = summary["numeric_target_reached"]
            summary["shortfall"] = summary["numeric_shortfall"]
        elif plan.get("mode") == "image":
            summary["target_reached"] = summary["image_target_reached"]
            summary["shortfall"] = summary["image_shortfall"]
        elif plan.get("mode") == "mixed":
            summary["target_reached"] = text_count >= summary["target_count"] and image_count >= _target_count(plan, "image")
            summary["shortfall"] = max(
                max(0, summary["target_count"] - text_count),
                max(0, _target_count(plan, "image") - image_count),
            )
        else:
            summary["target_reached"] = text_count >= summary["target_count"]
            summary["shortfall"] = max(0, summary["target_count"] - text_count)
        summary["stop_reason"] = "target_reached" if summary["target_reached"] else "candidate_queue_exhausted_or_limit_reached"
        db.update_task(task_id, status="cleaning", progress_json={"stage": "cleaning", **summary})
        export_path = _export_dataset_excel(
            task_id,
            plan,
            documents,
            images,
            summary,
            live_list_rows if plan.get("intent_type") == "list" else None,
        )
        if export_path:
            summary["export_path"] = export_path
            summary["storage_paths"]["excel"] = str(Path(export_path).resolve())
        _write_processed_manifest(task_id, summary)
        db.update_task(
            task_id,
            status="completed",
            progress_json={"stage": "completed", **summary},
            summary_json=summary,
            export_path=export_path,
            finished_at=db.now_iso(),
        )
    except Exception as exc:  # noqa: BLE001 - task status must be visible in the UI
        db.update_task(
            task_id,
            status="failed",
            error=str(exc),
            progress_json={"stage": "failed", "error": str(exc), "last_updated": db.now_iso()},
            finished_at=db.now_iso(),
        )
