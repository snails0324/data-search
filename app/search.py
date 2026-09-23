from __future__ import annotations

import html
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from base64 import urlsafe_b64decode
from dataclasses import asdict, dataclass
from typing import Any, Callable
from urllib.parse import parse_qs, quote_plus, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .config import (
    GOOGLE_SEARCH_API_KEY,
    GOOGLE_SEARCH_ENGINE_ID,
    SEARCH_API_KEY,
    SEARCH_API_URL,
    SOURCE_CATALOG_QUERY_LIMIT,
    SOURCE_CATALOG_RESULTS_PER_QUERY,
    SOURCE_DOMAIN_TARGET,
    SOURCE_QUERY_LIMIT,
    SOURCE_SEARCH_PAGES,
)
from .llm import OllamaClient


HEADERS = {
    "User-Agent": "DataSearch/0.1 (local research tool; contact owner before high-volume use)",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.7",
}

LIST_FALLBACK_SOURCES = (
    ("tai2.ntu.edu.tw", "https://tai2.ntu.edu.tw/", "臺灣植物資訊整合平台"),
    ("tbd.tbn.org.tw", "https://tbd.tbn.org.tw/", "臺灣生物多樣性資訊入口網"),
    ("flora.naturestore.com.tw", "https://flora.naturestore.com.tw/", "臺灣植物資料庫"),
    ("tlpg.hsiliu.org.tw", "https://tlpg.hsiliu.org.tw/", "臺灣植物圖鑑"),
    ("nativetree.forest.gov.tw", "https://nativetree.forest.gov.tw/", "臺灣原生樹木資料"),
    ("edutreemap.moe.edu.tw", "https://edutreemap.moe.edu.tw/", "校園樹木資料"),
    ("taipei-trees.org", "https://taipei-trees.org/", "台北市樹木資料"),
    ("taiwan-trees.org", "https://taiwan-trees.org/", "Taiwan Trees"),
    ("theme.forest.gov.tw", "https://theme.forest.gov.tw/", "臺灣原生樹木種苗網"),
    ("zh-tw.jardineriaon.com", "https://zh-tw.jardineriaon.com/", "植物種類資料"),
)
DISEASE_LIST_FALLBACK_SOURCES = (
    ("health99.hpa.gov.tw", "https://health99.hpa.gov.tw/", "國民健康署健康九九"),
    ("www.cdc.gov.tw", "https://www.cdc.gov.tw/", "衛生福利部疾病管制署"),
    ("www.mohw.gov.tw", "https://www.mohw.gov.tw/", "衛生福利部"),
    ("www.nhi.gov.tw", "https://www.nhi.gov.tw/", "衛生福利部中央健康保險署"),
    ("zh.wikipedia.org", "https://zh.wikipedia.org/", "維基百科疾病條目"),
    ("medlineplus.gov", "https://medlineplus.gov/", "MedlinePlus health topics"),
    ("www.mayoclinic.org", "https://www.mayoclinic.org/", "Mayo Clinic diseases and conditions"),
    ("www.ntuh.gov.tw", "https://www.ntuh.gov.tw/", "國立臺灣大學醫學院附設醫院"),
)
MOTOR_NUMERIC_FALLBACK_SOURCES = (
    (
        "www.nidec.com",
        "https://www.nidec.com/en/product/search/category/B101/M102/S100/NCJ-25H/",
        "NIDEC 25H Series DC motor product data",
        "官方產品頁，包含額定電壓、運轉電流、額定轉速與空載轉速。",
    ),
    (
        "www.nidec-components.com",
        "https://www.nidec-components.com/us/product/list/015002/",
        "NIDEC Components DC geared motors",
        "官方產品清單，包含額定轉速與起動電流等規格。",
    ),
    (
        "eshop.faulhaber.com",
        "https://eshop.faulhaber.com/en/1506N012SR-IE2-8/1506N012SR-IE2-8",
        "FAULHABER DC motor product data",
        "官方產品頁，包含空載電流與馬達轉速規格。",
    ),
    (
        "www.pololu.com",
        "https://www.pololu.com/product/3482",
        "Pololu DC gearmotor product data",
        "產品頁連結至直流齒輪馬達性能資料與電流、轉速曲線。",
    ),
    (
        "www.dingsmotionusa.com",
        "https://www.dingsmotionusa.com/brushed-coreless-dc-10-mm",
        "Dings Motion brushed coreless DC motors",
        "產品頁包含電壓、電流與空載轉速等馬達規格。",
    ),
    (
        "www.parvalux.com",
        "https://www.parvalux.com/product/pm5-range/",
        "Parvalux PM5 permanent magnet DC motor",
        "官方產品頁包含轉速、電壓、功率與電流／扭矩規格。",
    ),
    (
        "data.mendeley.com",
        "https://data.mendeley.com/datasets/5xvg43r9r8",
        "Mendeley DC Motor Control and Current Calibration Dataset",
        "公開實驗資料包含馬達電流感測、PWM、轉速與系統辨識紀錄。",
    ),
)
SENSOR_NUMERIC_FALLBACK_SOURCES = (
    (
        "archive.ics.uci.edu",
        "https://archive.ics.uci.edu/dataset/270/gas+sensor+array+drift+dataset",
        "UCI Gas Sensor Array Drift at Different Concentrations",
        "16 個化學感測器在 6 種氣體與不同濃度下的量測資料，適合分析濃度與感測器反應。",
    ),
    (
        "archive.ics.uci.edu",
        "https://archive.ics.uci.edu/dataset/322/gas+sensor+array+under+dynamic+gas+mixtures",
        "UCI Gas Sensor Array Under Dynamic Gas Mixtures",
        "16 個化學感測器對不同氣體混合物與濃度的長時間序列資料。",
    ),
    (
        "archive.ics.uci.edu",
        "https://archive.ics.uci.edu/dataset/309/gas+sensor+array+exposed+to+turbulent+gas+mixtures.",
        "UCI Gas Sensor Array Exposed to Turbulent Gas Mixtures",
        "氣體混合物與感測器陣列的動態量測資料，可作為反應與時間序列來源。",
    ),
    (
        "datadryad.org",
        "https://datadryad.org/dataset/doi:10.5061/dryad.pg4f4qrxz",
        "Dryad High-speed Odour Sensing Dataset",
        "電子鼻與 PID 的氣味量測試驗資料，包含濃度、氣體種類與多次試驗。",
    ),
    (
        "zenodo.org",
        "https://zenodo.org/records/8299895",
        "Zenodo MOx Sensor Odour Pulses Dataset",
        "MOx 電子鼻在不同氣味濃度脈衝下的感測器記錄。",
    ),
    (
        "figshare.com",
        "https://figshare.com/articles/dataset/Sensor_data/21761078",
        "Figshare Electronic Nose Sensor Data",
        "電子鼻感測器陣列與氣體量測資料，可作為數值資料候選來源。",
    ),
    (
        "archive.ics.uci.edu",
        "https://archive.ics.uci.edu/dataset/308/gas+sensor+array+under+flow+modulation",
        "UCI Gas Sensor Array Under Flow Modulation",
        "氣體感測器陣列的時間序列與流量調制資料，可分析氣體脈衝與感測器反應。",
    ),
    (
        "archive-beta.ics.uci.edu",
        "https://archive-beta.ics.uci.edu/dataset/251/gas+sensor+arrays+in+open+sampling+settings",
        "UCI Gas Sensor Arrays in Open Sampling Settings",
        "72 個金屬氧化物氣體感測器的長時間序列與多種化學氣體量測資料。",
    ),
    (
        "archive-beta.ics.uci.edu",
        "https://archive-beta.ics.uci.edu/dataset/1081/gas+sensor+array+low-concentration",
        "UCI Gas Sensor Array Low-Concentration",
        "低濃度氣體與感測器陣列反應資料，包含濃度標籤與 CSV 檔案。",
    ),
    (
        "pmc.ncbi.nlm.nih.gov",
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC4510048/",
        "Chemical Gas Sensor Array Dataset Article",
        "開放存取研究文章，說明化學氣體感測器資料、氣體種類、濃度與感測器反應。",
    ),
    (
        "jordifonollosa.wordpress.com",
        "https://jordifonollosa.wordpress.com/downloads/public-datasets/",
        "Jordi Fonollosa Public Gas Sensor Datasets",
        "研究者公開整理的氣體感測器、火災偵測與居家活動監測資料入口。",
    ),
    (
        "www.sciencedirect.com",
        "https://www.sciencedirect.com/science/article/pii/S235234091500027X",
        "Gas Sensor Array Under Flow Modulation Article",
        "資料文章說明氣體脈衝、感測器陣列時間序列與公開 UCI 資料位置。",
    ),
    (
        "github.com",
        "https://github.com/opensmell/interoperability",
        "OpenSmell Dataset Interoperability",
        "開放研究專案，整理 UCI 氣體感測器與 SmellNet 資料集的下載與使用方式。",
    ),
    (
        "arxiv.org",
        "https://arxiv.org/abs/2307.06556",
        "Metal Oxide Gas Sensor Array for VOC Analysis",
        "學術論文，探討金屬氧化物氣體感測器陣列、VOC 混合物與數值分析。",
    ),
    (
        "arxiv.org",
        "https://arxiv.org/abs/2102.12990",
        "Metal-Oxide Sensor Array for Selective Gas Detection",
        "學術論文，探討混合氣體中的金屬氧化物感測器陣列與選擇性偵測。",
    ),
    (
        "www.nature.com",
        "https://www.nature.com/articles/s41597-025-05993-8",
        "Long-Term Drift Gas Sensor Dataset Article",
        "Scientific Data 論文與長期氣體感測器漂移資料集入口。",
    ),
)
ELECTRICAL_NUMERIC_FALLBACK_SOURCES = (
    (
        "archive.ics.uci.edu",
        "https://archive.ics.uci.edu/dataset/235/individual+household+electric+power+consumption",
        "UCI Individual Household Electric Power Consumption",
        "一分鐘取樣的長時間電力資料，包含電壓與安培的 current intensity 欄位。",
    ),
    (
        "archive.ics.uci.edu",
        "https://archive.ics.uci.edu/dataset/325/dataset+for+sensorless+drive+diagnosis",
        "UCI Sensorless Drive Diagnosis",
        "以電流驅動訊號建立的感測資料，可用於電流訊號與設備狀態分析。",
    ),
    (
        "www.nist.gov",
        "https://www.nist.gov/noac/technology/current-and-voltage",
        "NIST Current and Voltage Measurement",
        "美國國家標準技術研究院的電流與電壓量測資料與方法說明。",
    ),
    (
        "techweb.rohm.com.tw",
        "https://techweb.rohm.com/product/circuit-design/electric-circuit-design/21732/",
        "ROHM DC Circuits Fundamentals",
        "直流電路中的電流、電壓與電阻關係及量測基礎。",
    ),
    (
        "zenodo.org",
        "https://zenodo.org/records/19653544",
        "Zenodo PV Electrical Voltage and Current Measurements",
        "公開 CSV 電力資料，包含直流／交流電壓與電流的時間序列量測。",
    ),
    (
        "www.nature.com",
        "https://www.nature.com/articles/s41597-020-0389-7",
        "PLAID Electrical Voltage and Current Dataset",
        "公開家電電壓與電流量測資料，提供高取樣率 CSV 與 metadata。",
    ),
    (
        "figshare.com",
        "https://doi.org/10.6084/m9.figshare.11605074",
        "PLAID 2014 Electrical Measurements",
        "Figshare 公開家電電壓與電流量測資料集。",
    ),
    (
        "figshare.com",
        "https://doi.org/10.6084/m9.figshare.11605215",
        "PLAID 2017 Electrical Measurements",
        "Figshare 擴充版家電電壓與電流量測資料集。",
    ),
    (
        "search-data.ubfc.fr",
        "https://search-data.ubfc.fr/FR-13002091000019-2023-03-06-03_AMPERE-Detection-and-diagnostics-of-rotor-and.html",
        "AMPERE Motor Current and Speed Dataset",
        "公開馬達驅動資料，包含轉速、電流、電壓與振動量測。",
    ),
    (
        "www.mdpi.com",
        "https://www.mdpi.com/2306-5729/10/11/170",
        "Electrical Measurement Dataset for Smart Energy",
        "公開 CSV 電氣量測資料，包含三相電壓、電流、功率與時間戳記。",
    ),
    (
        "arxiv.org",
        "https://arxiv.org/abs/2003.07273",
        "Data Set Description for Electrical Motor Behaviour",
        "學術資料集說明，探討電動機電氣行為與可供分析的量測資料。",
    ),
    (
        "www.nature.com",
        "https://www.nature.com/articles/s41597-022-01252-2",
        "Residential Smart Meter Voltage and Current Dataset",
        "Scientific Data 論文，提供原始電壓、電流與功率資料說明。",
    ),
)
SEARCH_ENGINE_DOMAINS = {"bing.com", "google.com", "duckduckgo.com", "yahoo.com"}
LOW_VALUE_SEARCH_DOMAINS = {
    "dictionary.cambridge.org",
    "www.merriam-webster.com",
    "www.collinsdictionary.com",
    "www.dictionary.com",
    "modrinth.com",
    "curseforge.com",
    "drugs.com",
    "britannica.com",
}
PUBLIC_SOURCE_SEARCH_DOMAINS = (
    "zenodo.org",
    "figshare.com",
    "datadryad.org",
    "data.mendeley.com",
    "osf.io",
    "archive.ics.uci.edu",
    "data.gov",
    "data.nasa.gov",
    "huggingface.co",
    "github.com",
    "arxiv.org",
    "pmc.ncbi.nlm.nih.gov",
    "sciencedirect.com",
    "nature.com",
    "mdpi.com",
    "journals.plos.org",
    "data.dataverse.harvard.edu",
    "dataverse.harvard.edu",
    "data.europa.eu",
    "catalog.data.gov",
    "data.gov.tw",
    "registry.opendata.aws",
    "data.world",
    "kaggle.com",
    "paperswithcode.com",
    "researchgate.net",
    "ieeexplore.ieee.org",
    "link.springer.com",
    "onlinelibrary.wiley.com",
    "tandfonline.com",
    "frontiersin.org",
    "scielo.org",
    "stackoverflow.com",
    "stackexchange.com",
    "instructables.com",
    "hackaday.io",
    "archive.org",
    "commons.wikimedia.org",
)
SOCIAL_SOURCE_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "reddit.com",
    "old.reddit.com",
    "x.com",
    "twitter.com",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "pinterest.com",
    "linkedin.com",
    "threads.net",
    "t.me",
)
SOCIAL_DISCOVERY_DOMAINS = (
    "youtube.com",
    "reddit.com",
    "x.com",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "pinterest.com",
    "linkedin.com",
)
SOURCE_QUERY_STOP_TERMS = {
    "dataset", "data", "csv", "open", "download", "database", "research", "paper", "academic",
    "article", "technical", "report", "repository", "raw", "specification", "datasheet",
    "measurement", "records", "survey", "study", "資料", "資料集", "數據", "數據集", "下載",
    "資料庫", "研究", "論文", "文章", "報告", "量測", "紀錄", "規格", "測試",
}
SOURCE_EVIDENCE_MARKERS = (
    "dataset", "data set", "csv", "database", "research", "paper", "article", "study", "report",
    "measurement", "experiment", "specification", "datasheet", "資料集", "資料庫", "數據",
    "研究", "論文", "文章", "報告", "量測", "實驗", "規格", "測試", "紀錄",
)
VISIBLE_SOURCE_LIMIT = 600


@dataclass
class SearchResult:
    media_type: str
    domain: str
    result_url: str
    asset_url: str | None
    title: str
    snippet: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def domain_of(url: str) -> str:
    return (urlparse(url).netloc or "").lower().split(":")[0].removeprefix("www.")


SENSOR_QUERY_MARKERS = (
    "感測器", "感測", "電子鼻", "嗅覺", "氣味", "氣體", "sensor", "electronic nose",
    "e-nose", "odor", "odour", "gas", "voc", "volatile",
)
SENSOR_MEASUREMENT_MARKERS = (
    "數值", "數據", "資料", "濃度", "輸出", "讀值", "反應", "靈敏度", "response",
    "reading", "signal", "concentration", "sensitivity", "data",
)


def _is_sensor_numeric_query(query: str) -> bool:
    lowered = query.casefold()
    return any(marker.casefold() in lowered for marker in SENSOR_QUERY_MARKERS) and any(
        marker.casefold() in lowered for marker in SENSOR_MEASUREMENT_MARKERS
    )


def _is_sensor_query(query: str) -> bool:
    lowered = query.casefold()
    return any(marker.casefold() in lowered for marker in SENSOR_QUERY_MARKERS)


def _is_electrical_numeric_query(query: str) -> bool:
    lowered = query.casefold()
    return any(
        marker.casefold() in lowered
        for marker in ("電流", "電壓", "電阻", "功率", "current", "voltage", "resistance", "power", "ampere")
    )


def _valid_url(url: str) -> bool:
    return url.startswith(("http://", "https://")) and bool(domain_of(url))


def _unwrap_bing_url(url: str) -> str:
    """Resolve Bing's /ck/a redirect links to the actual result URL."""
    parsed = urlparse(url)
    encoded = parse_qs(parsed.query).get("u", [""])[0]
    if not encoded:
        return url
    # Bing prefixes the URL-safe base64 payload with a small marker (usually a1).
    payload = encoded[2:] if encoded.startswith("a1") else encoded
    try:
        decoded = urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return url
    return decoded if _valid_url(decoded) else url


def _unwrap_google_url(url: str) -> str:
    """Resolve Google's /url redirect links without following search pages."""
    if url.startswith("//"):
        url = "https:" + url
    parsed = urlparse(url)
    if parsed.path in {"/url", "/url/"}:
        query = parse_qs(parsed.query)
        target = (query.get("q") or query.get("url") or [""])[0]
        if _valid_url(target):
            return target
    return url


def _query_terms(query: str) -> list[str]:
    words = [
        word.lower()
        for word in query.replace("，", " ").replace(",", " ").split()
        if word.strip() and not word.lower().startswith(("site:", "filetype:", "intitle:"))
    ]
    cjk = "".join(char for char in query if "\u4e00" <= char <= "\u9fff")
    words.extend(cjk[index : index + 2].lower() for index in range(max(0, len(cjk) - 1)))
    return list(dict.fromkeys(word for word in words if len(word) >= 2))


def _relevant_result(query: str, result: SearchResult) -> bool:
    terms = _query_terms(query)
    if not terms:
        return True
    haystack = " ".join((result.title, result.snippet, result.result_url, result.asset_url or "")).lower()
    matched_terms = {term for term in terms if term in haystack}
    if any(marker in query for marker in ("植物", "花卉", "園藝", "樹木", "草本", "木本", "蔬菜", "作物", "蕨類")):
        topic_markers = ("植物", "花卉", "園藝", "樹木", "草本", "木本", "蔬菜", "作物", "蕨類", "香草")
        if not any(marker in haystack for marker in topic_markers):
            return False
        # Chinese search engines often split a compound term differently;
        # one matching topic term is enough after the topic-marker check.
        return bool(matched_terms)
    if any(marker in query for marker in ("病症", "疾病", "病名", "症狀", "病種", "病理")):
        topic_markers = ("病症", "疾病", "病名", "症狀", "病理", "感染", "臨床", "醫療", "衛教")
        if not any(marker in haystack for marker in topic_markers):
            return False
        return bool(matched_terms) or any(marker in haystack for marker in topic_markers)
    return len(matched_terms) >= (2 if len(terms) > 1 else 1)


def _topic_relevant_result(query: str, result: SearchResult) -> bool:
    """A wider topic gate for technical queries with long generated phrases.

    Long Chinese/English search phrases can have no exact two-token overlap in
    a result title even when the page is a useful technical source. This gate
    keeps the topic boundary while allowing those results into source review.
    """
    if result.domain in LOW_VALUE_SEARCH_DOMAINS:
        return False
    haystack = " ".join((result.title, result.snippet, result.result_url, result.asset_url or "")).casefold()
    if _is_sensor_query(query):
        topic_markers = ("感測器", "電子鼻", "sensor", "sensing", "e-nose", "gas sensor", "sensor array")
        evidence_markers = (
            "dataset", "data set", "csv", "measurement", "concentration", "response", "calibration",
            "資料集", "數據集", "量測", "濃度", "反應", "感測資料", "time series",
        )
    elif _is_electrical_numeric_query(query):
        topic_markers = ("電流", "電壓", "電阻", "功率", "current", "voltage", "resistance", "power", "ampere")
        evidence_markers = (
            "dataset", "data set", "csv", "measurement", "time series", "specification", "electrical",
            "資料集", "數據集", "量測", "測量", "時間序列", "規格", "電路", "電力",
        )
    else:
        return False
    return any(marker.casefold() in haystack for marker in topic_markers) and any(
        marker.casefold() in haystack for marker in evidence_markers
    )


def _base_topic_match(query: str, result: SearchResult) -> bool:
    """Keep a candidate when at least one meaningful part of the topic appears."""
    terms = [term for term in _query_terms(query) if term not in {"資料", "數據", "查詢", "種類", "名稱", "清單"}]
    if not terms:
        return True
    haystack = " ".join((result.title, result.snippet, result.result_url, result.asset_url or "")).casefold()
    return any(term.casefold() in haystack for term in terms)


def _source_topic_terms(query: str) -> list[str]:
    return [
        term for term in _query_terms(query)
        if term.casefold() not in {value.casefold() for value in SOURCE_QUERY_STOP_TERMS}
    ]


def _generic_source_match(base_query: str, search_query: str, result: SearchResult) -> bool:
    """Require topic overlap plus a source-like page signal for new topics."""
    haystack = " ".join((result.title, result.snippet, result.result_url, result.asset_url or "")).casefold()
    cjk_query_tokens = [
        token.strip()
        for token in search_query.split()
        if token.strip()
        and any("\u4e00" <= char <= "\u9fff" for char in token)
        and token.casefold() not in {value.casefold() for value in SOURCE_QUERY_STOP_TERMS}
    ]
    if cjk_query_tokens:
        # Overlapping two-character CJK slices (機械／械手／手臂) are not
        # independent evidence. For a compound Chinese topic, require the
        # longest actual query token to appear in the title/snippet/URL. This
        # blocks unrelated catalog records that merely mention one common
        # character pair in a long abstract.
        topic_phrase = max(cjk_query_tokens, key=len).casefold()
        return topic_phrase in haystack
    topic_terms = _source_topic_terms(search_query) or _source_topic_terms(base_query)
    if not topic_terms:
        return False
    latin_terms = [term for term in topic_terms if any("a" <= char <= "z" for char in term.casefold())]
    def latin_forms(term: str) -> set[str]:
        value = term.casefold()
        forms = {value}
        for suffix in ("ic", "ing", "ed", "es", "s"):
            if len(value) > len(suffix) + 3 and value.endswith(suffix):
                forms.add(value[: -len(suffix)])
        return forms

    matched = sum(
        1
        for term in topic_terms
        if any(form in haystack for form in latin_forms(term))
    )
    threshold = 2 if len(latin_terms) >= 2 or len(topic_terms) >= 3 else 1
    if matched < threshold:
        return False
    if result.domain in PUBLIC_SOURCE_SEARCH_DOMAINS:
        return True
    # Ordinary official, industry, news and technical websites are valid
    # candidates too. The topic-overlap threshold above is the main gate;
    # source evidence is only used to rank/filter obvious search noise.
    return True


def _source_result_relevant(base_query: str, search_query: str, result: SearchResult) -> bool:
    """Use a generic topic gate for every new user query.

    Topic-specific gates remain available for technical categories, but source
    discovery must not require a hard-coded fallback for an unfamiliar topic.
    """
    if result.domain in SEARCH_ENGINE_DOMAINS or result.domain in LOW_VALUE_SEARCH_DOMAINS:
        return False
    if _is_sensor_query(base_query) or _is_electrical_numeric_query(base_query):
        return _topic_relevant_result(base_query, result) or _topic_relevant_result(search_query, result)
    return _generic_source_match(base_query, search_query, result)


IMAGE_QUERY_STOP_TERMS = {
    "image", "images", "photo", "photos", "picture", "pictures", "visual", "reference",
    "original", "official", "video", "videos", "music", "album", "cover", "art", "artwork",
    "concert", "performance", "behind", "scenes", "reaction", "collection", "gallery",
    "the", "a", "an", "of", "to", "for", "and", "you", "up", "never", "gonna", "give",
}


def _image_page_relevant(query: str, result: SearchResult) -> bool:
    """Keep metadata images only when the source page matches the topic.

    Image search providers can return wildly unrelated thumbnails.  For the
    metadata fallback, compare meaningful query terms against the title and
    snippet, while treating media-format words as search instructions rather
    than topic words.  Compact matching also handles aliases such as
    ``Rickroll`` versus ``Rick roll``.
    """
    terms = [
        term for term in _query_terms(query)
        if term.casefold() not in IMAGE_QUERY_STOP_TERMS and len(term.strip()) >= 2
    ]
    if not terms:
        return False
    title_text = " ".join((result.title, result.snippet)).casefold()
    haystack = "".join(char for char in title_text if char.isalnum())
    compact_terms = ["".join(char for char in term.casefold() if char.isalnum()) for term in terms]
    matched = [term for term, compact in zip(terms, compact_terms) if compact and compact in haystack]
    if not matched:
        return False
    # Chinese topic terms are usually compact two-character units; any
    # matching CJK unit is useful evidence.  Latin topics need either two
    # matches (Rick + roll) or one distinctive word (Astley, Rickroll, etc.).
    if any(any("\u4e00" <= char <= "\u9fff" for char in term) for term in matched):
        return True
    if len(matched) >= 2 or any(len(term) >= 5 for term in matched):
        return True
    compact_phrase = "".join(compact_terms)
    return bool(compact_phrase and compact_phrase in haystack)


def _expand_image_queries(queries: list[str]) -> list[str]:
    """Add compact and simplified variants for unstable image search engines."""
    originals = [str(query).strip() for query in queries if str(query).strip()]
    variants: list[str] = []
    for query in originals:
        words = query.split()
        meaningful = [word for word in words if word.casefold() not in IMAGE_QUERY_STOP_TERMS]
        if meaningful:
            variants.append(" ".join(meaningful + ["image"]))
        for index in range(len(meaningful) - 1):
            left, right = meaningful[index : index + 2]
            if left.isascii() and right.isascii() and left.isalpha() and right.isalpha():
                compact = left + right
                remaining = meaningful[:index] + [compact] + meaningful[index + 2 :]
                variants.append(" ".join(remaining + ["image"]))
    return list(dict.fromkeys(variants + originals))[:32]


def _page_image_result(result: SearchResult) -> SearchResult | None:
    """Read an openly published preview image from a relevant result page."""
    try:
        response = httpx.get(
            result.result_url,
            headers=HEADERS,
            follow_redirects=True,
            timeout=8,
        )
        response.raise_for_status()
    except httpx.HTTPError:
        return None
    soup = BeautifulSoup(response.text, "html.parser")
    asset_url = ""
    for selector in (
        'meta[property="og:image"]',
        'meta[property="og:image:url"]',
        'meta[name="twitter:image"]',
        'link[rel="image_src"]',
    ):
        element = soup.select_one(selector)
        if element:
            asset_url = element.get("content") or element.get("href") or ""
            if asset_url:
                asset_url = urljoin(str(response.url), asset_url)
                break
    if not _valid_url(asset_url) or asset_url.startswith("data:"):
        return None
    return SearchResult(
        "image",
        result.domain,
        result.result_url,
        asset_url,
        result.title,
        f"頁面公開 metadata 圖片：{result.snippet}",
    )


def _source_discovery_queries(plan: dict[str, Any], existing: list[str]) -> list[str]:
    """Expand one topic into diverse web, data, academic and community searches."""
    base = str(plan.get("query", "")).strip()
    if not base:
        return list(dict.fromkeys(existing))[:SOURCE_QUERY_LIMIT]
    queries = list(existing)[:24]
    queries.extend(
        [
            f"{base} dataset",
            f"{base} open data CSV",
            f"{base} database download",
            f"{base} research paper",
            f"{base} academic article",
            f"{base} technical report",
            f"{base} repository raw data",
            f"{base} specification datasheet",
            f"{base} official",
            f"{base} manufacturer",
            f"{base} university",
            f"{base} catalog",
            f"{base} manual documentation",
            f"{base} tutorial guide",
            f"{base} forum community",
            f"{base} news report",
            f"{base} review comparison",
            f"{base} PDF",
            f"{base} 中文資料",
            f"{base} English information",
        ]
    )
    # Search each public repository family instead of relying on one fixed
    # fallback domain. These are query variants, so unfamiliar topics work too.
    queries.extend(f"{base} site:{domain}" for domain in PUBLIC_SOURCE_SEARCH_DOMAINS)
    queries.extend(f"{base} site:{domain}" for domain in SOCIAL_DISCOVERY_DOMAINS)
    return list(dict.fromkeys(str(query).strip() for query in queries if str(query).strip()))[:SOURCE_QUERY_LIMIT]


class BingHtmlBackend:
    """A browser-compatible public HTML adapter; no API key is required."""

    def __init__(self) -> None:
        self.client = httpx.Client(headers=HEADERS, follow_redirects=True, timeout=15)

    def search_text(self, query: str, limit: int = 10, first: int = 1) -> list[SearchResult]:
        try:
            response = self.client.get(
                "https://www.bing.com/search",
                params={"q": query, "setlang": "zh-TW", "first": first},
            )
            response.raise_for_status()
        except httpx.HTTPError:
            return []
        soup = BeautifulSoup(response.text, "html.parser")
        results: list[SearchResult] = []
        for item in soup.select("li.b_algo")[:limit]:
            link = item.select_one("h2 a")
            if not link or not _valid_url(link.get("href", "")):
                continue
            paragraph = item.select_one(".b_caption p")
            result_url = _unwrap_bing_url(link["href"])
            if not _valid_url(result_url):
                continue
            results.append(
                SearchResult("text", domain_of(result_url), result_url, None, link.get_text(" ", strip=True), paragraph.get_text(" ", strip=True) if paragraph else "")
            )
        return results

    def search_text_pages(self, query: str, pages: int = 1, per_page: int = 10) -> list[SearchResult]:
        results: list[SearchResult] = []
        for page in range(max(1, pages)):
            page_results = self.search_text(query, limit=per_page, first=(page * per_page) + 1)
            results.extend(page_results)
            if len(page_results) < per_page:
                break
        return results

    def search_images(self, query: str, limit: int = 30, first: int = 1) -> list[SearchResult]:
        try:
            response = self.client.get(
                "https://www.bing.com/images/search",
                params={"q": query, "setlang": "zh-TW", "first": first},
            )
            response.raise_for_status()
        except httpx.HTTPError:
            return []
        soup = BeautifulSoup(response.text, "html.parser")
        results: list[SearchResult] = []
        for item in soup.select("a.iusc")[:limit]:
            raw = item.get("m", "")
            try:
                metadata = json.loads(html.unescape(raw))
            except json.JSONDecodeError:
                continue
            image_url = metadata.get("murl", "")
            page_url = metadata.get("purl", "")
            if not _valid_url(image_url) or not _valid_url(page_url):
                continue
            results.append(
                SearchResult(
                    "image",
                    domain_of(page_url),
                    page_url,
                    image_url,
                    metadata.get("t", "") or item.get("aria-label", ""),
                    metadata.get("desc", ""),
                )
            )
        return results

    def search_image_pages(self, query: str, pages: int = 1, per_page: int = 30) -> list[SearchResult]:
        results: list[SearchResult] = []
        for page in range(max(1, pages)):
            page_results = self.search_images(query, limit=per_page, first=(page * per_page) + 1)
            results.extend(page_results)
            if len(page_results) < per_page:
                break
        return results


class GoogleHtmlBackend:
    """Best-effort public Google Search/Images adapter.

    Google may return a CAPTCHA instead of search results. That case is treated
    as an empty result and is never bypassed; the optional official API adapter
    below can provide stable access when the user configures it.
    """

    def __init__(self) -> None:
        self.client = httpx.Client(
            headers={
                **HEADERS,
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
                ),
            },
            follow_redirects=True,
            timeout=10,
        )

    def _get(self, query: str, *, images: bool = False) -> str:
        params = {
            "q": query,
            "hl": "zh-TW",
            "num": "20",
            "filter": "0",
        }
        if images:
            params["tbm"] = "isch"
        try:
            response = self.client.get("https://www.google.com/search", params=params)
            response.raise_for_status()
        except httpx.HTTPError:
            return ""
        content = response.text
        lowered = content.casefold()
        if "captcha" in lowered or "unusual traffic" in lowered or "enablejs" in lowered:
            return ""
        return content

    def search_text(self, query: str, limit: int = 30) -> list[SearchResult]:
        content = self._get(query)
        if not content:
            return []
        soup = BeautifulSoup(content, "html.parser")
        results: list[SearchResult] = []
        seen: set[str] = set()
        for heading in soup.select("h3")[:limit]:
            link = heading.find_parent("a")
            if not link:
                continue
            result_url = _unwrap_google_url(link.get("href", ""))
            if not _valid_url(result_url) or domain_of(result_url) in SEARCH_ENGINE_DOMAINS:
                continue
            if result_url in seen:
                continue
            seen.add(result_url)
            container = heading.parent.parent if heading.parent and heading.parent.parent else heading
            results.append(
                SearchResult(
                    "text",
                    domain_of(result_url),
                    result_url,
                    None,
                    heading.get_text(" ", strip=True),
                    container.get_text(" ", strip=True),
                )
            )
        return results

    def search_images(self, query: str, limit: int = 30) -> list[SearchResult]:
        content = self._get(query, images=True)
        if not content:
            return []
        soup = BeautifulSoup(content, "html.parser")
        results: list[SearchResult] = []
        seen: set[tuple[str, str]] = set()
        for image in soup.select("img"):
            asset_url = (
                image.get("data-iurl")
                or image.get("data-original")
                or image.get("data-src")
                or image.get("src")
                or ""
            )
            link = image.find_parent("a")
            page_url = _unwrap_google_url(link.get("href", "")) if link else ""
            if not _valid_url(asset_url) or not _valid_url(page_url):
                continue
            if domain_of(page_url) in SEARCH_ENGINE_DOMAINS or asset_url.startswith("data:"):
                continue
            key = (page_url, asset_url)
            if key in seen:
                continue
            seen.add(key)
            results.append(
                SearchResult(
                    "image",
                    domain_of(page_url),
                    page_url,
                    asset_url,
                    image.get("alt", "") or image.get("title", ""),
                    image.get("alt", ""),
                )
            )
            if len(results) >= limit:
                break
        return results


class GoogleCustomSearchBackend:
    """Official Google Programmable Search JSON API adapter, when configured."""

    def __init__(self) -> None:
        self.key = GOOGLE_SEARCH_API_KEY
        self.engine_id = GOOGLE_SEARCH_ENGINE_ID
        self.client = httpx.Client(headers=HEADERS, timeout=15)

    def search(self, query: str, media_type: str, limit: int = 20) -> list[SearchResult]:
        if not self.key or not self.engine_id:
            return []
        params = {
            "key": self.key,
            "cx": self.engine_id,
            "q": query,
            "num": min(limit, 10),
        }
        if media_type == "image":
            params["searchType"] = "image"
        try:
            response = self.client.get("https://www.googleapis.com/customsearch/v1", params=params)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            return []
        results: list[SearchResult] = []
        for item in payload.get("items", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict):
                continue
            if media_type == "image":
                page_url = item.get("image", {}).get("contextLink") or ""
                asset_url = item.get("link") or ""
            else:
                page_url = item.get("link") or ""
                asset_url = None
            if not _valid_url(page_url) or (asset_url is not None and not _valid_url(asset_url)):
                continue
            results.append(
                SearchResult(
                    media_type,
                    domain_of(page_url),
                    page_url,
                    asset_url,
                    str(item.get("title", "")),
                    str(item.get("snippet", "")),
                )
            )
        return results


class GoogleSearchBackend:
    """Combine public Google HTML and the optional official JSON API."""

    def __init__(self) -> None:
        self.html = GoogleHtmlBackend()
        self.api = GoogleCustomSearchBackend()

    def search_text(self, query: str, limit: int = 30) -> list[SearchResult]:
        return self.html.search_text(query, limit) + self.api.search(query, "text", limit)

    def search_images(self, query: str, limit: int = 30) -> list[SearchResult]:
        return self.html.search_images(query, limit) + self.api.search(query, "image", limit)


class OpenAlexBackend:
    """Public scholarly search fallback; no API key is required."""

    def __init__(self) -> None:
        self.client = httpx.Client(
            headers={
                "User-Agent": "DataSearch/0.1 (local research tool; mailto:local@example.com)",
                "Accept": "application/json",
            },
            timeout=20,
        )

    @staticmethod
    def _abstract_text(inverted_index: Any) -> str:
        if not isinstance(inverted_index, dict):
            return ""
        words: list[tuple[int, str]] = []
        for word, positions in inverted_index.items():
            if not isinstance(positions, list):
                continue
            words.extend((int(position), str(word)) for position in positions if isinstance(position, int))
        return " ".join(word for _, word in sorted(words))

    def search_text(self, query: str, limit: int = 10) -> list[SearchResult]:
        try:
            response = self.client.get(
                "https://api.openalex.org/works",
                params={"search": query, "per-page": min(limit, 25)},
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            return []
        results: list[SearchResult] = []
        for item in payload.get("results", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict):
                continue
            locations = [item.get("best_oa_location") or {}, item.get("primary_location") or {}]
            result_url = ""
            # OpenAlex often exposes only a DOI as the landing page even when
            # an openly readable publisher/PDF URL is available. Prefer that
            # URL so the UI shows the actual source domain instead of grouping
            # every paper under doi.org.
            for location in locations:
                if not isinstance(location, dict):
                    continue
                for candidate in (location.get("landing_page_url"), location.get("pdf_url")):
                    if _valid_url(str(candidate or "")) and domain_of(str(candidate)) not in {"doi.org", "dx.doi.org"}:
                        result_url = str(candidate)
                        break
                if result_url:
                    break
            if not result_url:
                for location in locations:
                    if not isinstance(location, dict):
                        continue
                    candidate = str(location.get("landing_page_url") or location.get("pdf_url") or "")
                    if _valid_url(candidate):
                        result_url = candidate
                        break
            result_url = result_url or str(item.get("doi") or "")
            if not _valid_url(result_url):
                continue
            title = str(item.get("title") or "OpenAlex work")
            abstract = self._abstract_text(item.get("abstract_inverted_index"))
            results.append(
                SearchResult(
                    "text",
                    domain_of(result_url),
                    result_url,
                    None,
                    title,
                    abstract[:800],
                )
            )
        return results


class CrossrefBackend:
    """Public scholarly metadata search fallback; no API key is required."""

    def __init__(self) -> None:
        self.client = httpx.Client(
            headers={
                "User-Agent": "DataSearch/0.1 (local research tool; mailto:local@example.com)",
                "Accept": "application/json",
            },
            timeout=20,
        )

    def search_text(self, query: str, limit: int = 10) -> list[SearchResult]:
        try:
            response = self.client.get(
                "https://api.crossref.org/works",
                params={"query.bibliographic": query, "rows": min(limit, 20)},
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            return []
        results: list[SearchResult] = []
        message = payload.get("message", {}) if isinstance(payload, dict) else {}
        for item in message.get("items", []) if isinstance(message, dict) else []:
            if not isinstance(item, dict):
                continue
            candidates: list[str] = []
            resource = item.get("resource") or {}
            if isinstance(resource, dict):
                primary = resource.get("primary") or {}
                if isinstance(primary, dict):
                    candidates.append(str(primary.get("URL") or ""))
            for link in item.get("link") or []:
                if isinstance(link, dict):
                    candidates.append(str(link.get("URL") or ""))
            candidates.append(str(item.get("URL") or ""))
            result_url = next(
                (
                    candidate
                    for candidate in candidates
                    if _valid_url(candidate) and domain_of(candidate) not in {"doi.org", "dx.doi.org"}
                ),
                next((candidate for candidate in candidates if _valid_url(candidate)), ""),
            )
            if not _valid_url(result_url):
                continue
            titles = item.get("title") or []
            title = str(titles[0] if titles else "Crossref work")
            container = item.get("container-title") or []
            journal = str(container[0] if container else "")
            results.append(
                SearchResult(
                    "text",
                    domain_of(result_url),
                    result_url,
                    None,
                    title,
                    journal,
                )
            )
        return results


class PublicCatalogBackend:
    """Search public catalog APIs that do not require a paid search key.

    Search-engine HTML is useful but can be rate-limited or replaced by a
    CAPTCHA. These catalogs provide an independent, query-driven source pool
    for repositories, datasets, papers, technical discussions and archived
    pages. Every returned URL is still passed through the normal relevance and
    user source-selection steps; this class does not fabricate domain entries.
    """

    def __init__(self) -> None:
        self.client = httpx.Client(
            headers={
                **HEADERS,
                "Accept": "application/json",
                "User-Agent": "DataSearch/0.1 (local research tool; public catalog search)",
            },
            follow_redirects=True,
            timeout=15,
        )

    def _get_json(self, url: str, params: dict[str, Any]) -> Any:
        try:
            response = self.client.get(url, params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError):
            return None

    @staticmethod
    def _result(url: str, title: str, snippet: str) -> SearchResult | None:
        if not _valid_url(url):
            return None
        return SearchResult("text", domain_of(url), url, None, title.strip(), snippet.strip())

    def _github(self, query: str, limit: int) -> list[SearchResult]:
        payload = self._get_json(
            "https://api.github.com/search/repositories",
            {"q": query, "sort": "stars", "order": "desc", "per_page": min(limit, 30)},
        )
        results: list[SearchResult] = []
        for item in payload.get("items", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict):
                continue
            result = self._result(
                str(item.get("html_url") or ""),
                str(item.get("full_name") or item.get("name") or "GitHub repository"),
                str(item.get("description") or "GitHub public repository"),
            )
            if result:
                results.append(result)
        return results

    def _gitlab(self, query: str, limit: int) -> list[SearchResult]:
        payload = self._get_json(
            "https://gitlab.com/api/v4/projects",
            {"search": query, "order_by": "star_count", "sort": "desc", "per_page": min(limit, 30)},
        )
        results: list[SearchResult] = []
        for item in payload if isinstance(payload, list) else []:
            if not isinstance(item, dict):
                continue
            result = self._result(
                str(item.get("web_url") or ""),
                str(item.get("name_with_namespace") or item.get("name") or "GitLab project"),
                str(item.get("description") or "GitLab public project"),
            )
            if result:
                results.append(result)
        return results

    def _huggingface(self, query: str, limit: int) -> list[SearchResult]:
        payload = self._get_json(
            "https://huggingface.co/api/datasets",
            {"search": query, "limit": min(limit, 30)},
        )
        results: list[SearchResult] = []
        for item in payload if isinstance(payload, list) else []:
            if not isinstance(item, dict):
                continue
            dataset_id = str(item.get("id") or "")
            card = item.get("cardData") or {}
            description = card.get("description") if isinstance(card, dict) else ""
            result = self._result(
                f"https://huggingface.co/datasets/{dataset_id}" if dataset_id else "",
                dataset_id or "Hugging Face dataset",
                str(description or "Hugging Face public dataset"),
            )
            if result:
                results.append(result)
        return results

    def _zenodo(self, query: str, limit: int) -> list[SearchResult]:
        payload = self._get_json(
            "https://zenodo.org/api/records",
            {"q": query, "size": min(limit, 25), "sort": "bestmatch"},
        )
        results: list[SearchResult] = []
        for item in payload.get("hits", {}).get("hits", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict):
                continue
            links = item.get("links") or {}
            metadata = item.get("metadata") or {}
            result = self._result(
                str(links.get("html") or ""),
                str(metadata.get("title") or "Zenodo record"),
                str(metadata.get("description") or "Zenodo public record"),
            )
            if result:
                results.append(result)
        return results

    def _figshare(self, query: str, limit: int) -> list[SearchResult]:
        payload = self._get_json(
            "https://api.figshare.com/v2/articles",
            {"search_for": query, "page_size": min(limit, 30), "order": "published_date", "order_direction": "desc"},
        )
        results: list[SearchResult] = []
        for item in payload if isinstance(payload, list) else []:
            if not isinstance(item, dict):
                continue
            article_id = item.get("id")
            result = self._result(
                str(item.get("url") or (f"https://figshare.com/articles/{article_id}" if article_id else "")),
                str(item.get("title") or "Figshare article"),
                str(item.get("description") or "Figshare public research data"),
            )
            if result:
                results.append(result)
        return results

    def _datacite(self, query: str, limit: int) -> list[SearchResult]:
        payload = self._get_json(
            "https://api.datacite.org/dois",
            {"query": query, "page[size]": min(limit, 25)},
        )
        results: list[SearchResult] = []
        for item in payload.get("data", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict):
                continue
            attrs = item.get("attributes") or {}
            if not isinstance(attrs, dict):
                continue
            titles = attrs.get("titles") or []
            title = titles[0].get("title") if titles and isinstance(titles[0], dict) else "DataCite work"
            descriptions = attrs.get("descriptions") or []
            description = descriptions[0].get("description") if descriptions and isinstance(descriptions[0], dict) else ""
            result = self._result(str(attrs.get("url") or ""), str(title), str(description))
            if result:
                results.append(result)
        return results

    def _stackexchange(self, query: str, limit: int) -> list[SearchResult]:
        results: list[SearchResult] = []
        for site in (
            "stackoverflow", "robotics", "engineering", "datascience", "opendata",
            "electronics", "ai", "softwareengineering", "diy", "academia",
            "bioinformatics", "stats", "computergraphics", "gis",
        ):
            payload = self._get_json(
                "https://api.stackexchange.com/2.3/search/advanced",
                {"order": "desc", "sort": "relevance", "q": query, "site": site, "pagesize": min(limit, 10)},
            )
            for item in payload.get("items", []) if isinstance(payload, dict) else []:
                if not isinstance(item, dict):
                    continue
                result = self._result(
                    str(item.get("link") or ""),
                    str(item.get("title") or "Stack Exchange question"),
                    BeautifulSoup(str(item.get("excerpt") or ""), "html.parser").get_text(" ", strip=True),
                )
                if result:
                    results.append(result)
        return results

    def _archive(self, query: str, limit: int) -> list[SearchResult]:
        payload = self._get_json(
            "https://archive.org/advancedsearch.php",
            {"q": query, "fl[]": ["identifier", "title", "description"], "rows": min(limit, 25), "output": "json"},
        )
        results: list[SearchResult] = []
        docs = ((payload or {}).get("response") or {}).get("docs", []) if isinstance(payload, dict) else []
        for item in docs:
            if not isinstance(item, dict) or not item.get("identifier"):
                continue
            description = item.get("description")
            if isinstance(description, list):
                description = " ".join(str(value) for value in description)
            result = self._result(
                f"https://archive.org/details/{item['identifier']}",
                str(item.get("title") or item["identifier"]),
                str(description or "Internet Archive public item"),
            )
            if result:
                results.append(result)
        return results

    def _wikipedia(self, query: str, limit: int) -> list[SearchResult]:
        results: list[SearchResult] = []
        for language in ("en", "zh"):
            payload = self._get_json(
                f"https://{language}.wikipedia.org/w/api.php",
                {"action": "query", "list": "search", "srsearch": query, "srlimit": min(limit, 20), "format": "json"},
            )
            for item in payload.get("query", {}).get("search", []) if isinstance(payload, dict) else []:
                if not isinstance(item, dict) or not item.get("title"):
                    continue
                title = str(item["title"])
                result = self._result(
                    f"https://{language}.wikipedia.org/wiki/" + quote_plus(title).replace("+", "_"),
                    title,
                    BeautifulSoup(str(item.get("snippet") or ""), "html.parser").get_text(" ", strip=True),
                )
                if result:
                    results.append(result)
        return results

    def _openlibrary(self, query: str, limit: int) -> list[SearchResult]:
        payload = self._get_json(
            "https://openlibrary.org/search.json",
            {"q": query, "limit": min(limit, 20), "fields": "key,title,subtitle,first_publish_year"},
        )
        results: list[SearchResult] = []
        for item in payload.get("docs", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict) or not item.get("key"):
                continue
            title = str(item.get("title") or "Open Library book")
            subtitle = str(item.get("subtitle") or "")
            year = str(item.get("first_publish_year") or "")
            result = self._result(
                "https://openlibrary.org" + str(item["key"]),
                title,
                " ".join(value for value in (subtitle, year, "Open Library public catalog") if value),
            )
            if result:
                results.append(result)
        return results

    def search_text(self, query: str, limit: int = SOURCE_CATALOG_RESULTS_PER_QUERY) -> list[SearchResult]:
        results: list[SearchResult] = []
        for searcher in (
            self._github,
            self._gitlab,
            self._huggingface,
            self._zenodo,
            self._figshare,
            self._datacite,
            self._stackexchange,
            self._archive,
            self._wikipedia,
            self._openlibrary,
        ):
            try:
                results.extend(searcher(query, limit))
            except Exception:  # noqa: BLE001 - one public catalog must not stop discovery
                continue
        return results


class ConfiguredJsonApiBackend:
    """Optional adapter for a user-configured API returning {results: [...]} JSON."""

    def __init__(self) -> None:
        self.url = SEARCH_API_URL
        self.key = SEARCH_API_KEY
        self.client = httpx.Client(headers=HEADERS, timeout=15)

    def search(self, query: str, media_type: str, limit: int = 20) -> list[SearchResult]:
        if not self.url:
            return []
        headers = {**HEADERS}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        try:
            response = self.client.get(
                self.url,
                params={"q": query, "type": media_type, "limit": limit},
                headers=headers,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            return []
        results: list[SearchResult] = []
        for item in payload.get("results", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict):
                continue
            result_url = item.get("page_url") or item.get("url") or ""
            asset_url = item.get("image_url") if media_type == "image" else None
            if not _valid_url(result_url):
                continue
            results.append(
                SearchResult(
                    media_type,
                    domain_of(result_url),
                    result_url,
                    asset_url,
                    str(item.get("title", "")),
                    str(item.get("snippet", "")),
                )
            )
        return results


def discover_sources(
    plan: dict[str, Any],
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    def report(stage: str, **values: Any) -> None:
        if progress_callback is None:
            return
        try:
            progress_callback({"stage": stage, **values})
        except Exception:  # noqa: BLE001 - progress reporting must not stop discovery
            pass

    collected: dict[tuple[str, str, str, str | None], SearchResult] = {}
    mode = plan.get("mode", "mixed")
    query_text = str(plan.get("query", "")).lower()
    motor_numeric_query = (
        any(marker in query_text for marker in ("馬達", "電動機", "直流", "dc motor", "dc-motor", "motor", "gearmotor", "gear motor"))
        and any(marker in query_text for marker in ("電流", "轉速", "current", "speed", "rpm", "數據", "資料", "規格"))
    )
    sensor_query = _is_sensor_query(query_text)
    sensor_numeric_query = _is_sensor_numeric_query(query_text)
    electrical_numeric_query = _is_electrical_numeric_query(query_text) and not motor_numeric_query and not sensor_query
    text_queries = [str(query) for query in plan.get("text_queries", []) if str(query).strip()]
    if sensor_query:
        text_queries.extend(
            [
                "氣味種類 電子鼻 資料集",
                "odor types electronic nose dataset",
                "氣味感測器 濃度 反應 數據",
                "電子鼻 氣體感測器 資料集",
                "氣體感測器 輸出 濃度 關係",
                "electronic nose gas sensor dataset concentration response",
                "gas sensor array concentration response time series",
                "odor sensor output concentration dataset",
                "氣味感測器 研究論文 資料",
                "電子鼻 氣體感測器 學術論文",
                "site:arxiv.org electronic nose gas sensor dataset",
                "site:pmc.ncbi.nlm.nih.gov gas sensor array",
                "site:sciencedirect.com gas sensor array dataset",
            ]
        )
    if electrical_numeric_query:
        text_queries.extend(
            [
                "電流 時間序列 資料集",
                "電流 感測器 數據集",
                "current measurement dataset ampere csv",
                "electrical current sensor time series dataset",
                "電流 電壓 研究論文 量測資料",
                "current voltage measurement research paper dataset",
                "site:arxiv.org current sensor dataset",
                "site:nature.com electrical current voltage dataset",
                "site:mdpi.com electrical measurement dataset",
            ]
        )
    text_queries = _source_discovery_queries(plan, list(dict.fromkeys(text_queries)))
    report(
        "source_search",
        media_type="text" if mode in {"text", "mixed"} else "image",
        total_queries=len(text_queries) if mode in {"text", "mixed"} else 0,
        completed_queries=0,
        candidate_count=0,
        domain_count=0,
    )
    if mode in {"text", "mixed"} and not motor_numeric_query:
        def fetch_text_results(search_query: str) -> tuple[str, list[SearchResult]]:
            # Keep clients local to each worker so one slow domain does not
            # block every other source query.
            worker_html = BingHtmlBackend()
            worker_google = GoogleSearchBackend()
            worker_api = ConfiguredJsonApiBackend()
            worker_scholar = OpenAlexBackend()
            worker_crossref = CrossrefBackend()
            scholarly_query = any(
                marker in search_query.casefold()
                for marker in (
                    "dataset", "data set", "csv", "research", "paper", "academic", "article",
                    "研究", "論文", "資料集", "數據集", "量測", "實驗", "報告",
                )
            )
            return (
                search_query,
                worker_html.search_text_pages(search_query, pages=SOURCE_SEARCH_PAGES, per_page=10)
                + worker_google.search_text(search_query)
                + worker_api.search(search_query, "text")
                + (worker_scholar.search_text(search_query, limit=25) if scholarly_query else [])
                + (worker_crossref.search_text(search_query, limit=20) if scholarly_query else []),
            )

        # Search engines commonly rate-limit bursts from one local machine.
        # Four workers retain breadth while avoiding all-empty bursts.
        completed_text_queries = 0
        with ThreadPoolExecutor(max_workers=min(4, max(1, len(text_queries)))) as pool:
            futures = [pool.submit(fetch_text_results, str(query)) for query in text_queries]
            for future in as_completed(futures):
                completed_text_queries += 1
                try:
                    search_query, results = future.result()
                except Exception:  # noqa: BLE001 - one failed query must not stop discovery
                    report(
                        "source_search",
                        media_type="text",
                        total_queries=len(text_queries),
                        completed_queries=completed_text_queries,
                        candidate_count=len(collected),
                        domain_count=len({item.domain for item in collected.values()}),
                    )
                    continue
                for result in results:
                    if _source_result_relevant(query_text, search_query, result):
                        collected[(result.media_type, result.domain, result.result_url, result.asset_url)] = result
                report(
                    "source_search",
                    media_type="text",
                    total_queries=len(text_queries),
                    completed_queries=completed_text_queries,
                    candidate_count=len(collected),
                    domain_count=len({item.domain for item in collected.values()}),
                )
        # Search independent public catalogs as a second lane.  This keeps
        # discovery useful when Bing/Google return a repeated navigation page,
        # while still using the user's actual query rather than a fixed topic
        # list.  Restrict catalog calls to the first plain-language queries so
        # site-qualified search variants do not multiply API traffic.
        catalog_queries = [
            query for query in text_queries
            if query.strip() and not query.lstrip().casefold().startswith(("site:", "filetype:", "intitle:"))
        ][:SOURCE_CATALOG_QUERY_LIMIT]
        if query_text and query_text not in catalog_queries:
            catalog_queries.insert(0, query_text)
            catalog_queries = catalog_queries[:SOURCE_CATALOG_QUERY_LIMIT]

        def fetch_catalog_results(search_query: str) -> tuple[str, list[SearchResult]]:
            try:
                return search_query, PublicCatalogBackend().search_text(
                    search_query,
                    limit=SOURCE_CATALOG_RESULTS_PER_QUERY,
                )
            except Exception:  # noqa: BLE001 - catalog discovery is best effort
                return search_query, []

        with ThreadPoolExecutor(max_workers=min(4, max(1, len(catalog_queries)))) as pool:
            catalog_futures = [pool.submit(fetch_catalog_results, query) for query in catalog_queries]
            completed_catalog_queries = 0
            for future in as_completed(catalog_futures):
                completed_catalog_queries += 1
                try:
                    search_query, results = future.result()
                except Exception:  # noqa: BLE001 - one catalog query must not stop discovery
                    report(
                        "public_catalog_search",
                        media_type="text",
                        total_queries=len(catalog_queries),
                        completed_queries=completed_catalog_queries,
                        candidate_count=len(collected),
                        domain_count=len({item.domain for item in collected.values()}),
                    )
                    continue
                for result in results:
                    if _source_result_relevant(query_text, search_query, result):
                        collected[(result.media_type, result.domain, result.result_url, result.asset_url)] = result
                report(
                    "public_catalog_search",
                    media_type="text",
                    total_queries=len(catalog_queries),
                    completed_queries=completed_catalog_queries,
                    candidate_count=len(collected),
                    domain_count=len({item.domain for item in collected.values()}),
                )
        # Recovery pass for transient provider throttling or malformed HTML.
        # It uses a few sequential requests because one clean request is more
        # useful than another large concurrent burst.
        text_count = sum(1 for result in collected.values() if result.media_type == "text")
        if text_count < 3 and query_text:
            recovery_backend = BingHtmlBackend()
            recovery_queries = list(dict.fromkeys([query_text, *text_queries[:5]]))
            for recovery_query in recovery_queries:
                try:
                    recovery_results = recovery_backend.search_text_pages(
                        recovery_query,
                        pages=max(2, SOURCE_SEARCH_PAGES),
                        per_page=10,
                    )
                except Exception:  # noqa: BLE001 - recovery is best effort
                    continue
                for result in recovery_results:
                    if _source_result_relevant(query_text, recovery_query, result):
                        collected[(result.media_type, result.domain, result.result_url, result.asset_url)] = result
                if sum(1 for result in collected.values() if result.media_type == "text") >= 8:
                    break
            # If ordinary web search is temporarily unavailable, use public,
            # query-ranked scholarly indexes rather than a fabricated fixed-
            # domain list. Keep the results selectable as fallback sources.
            if sum(1 for result in collected.values() if result.media_type == "text") < 3:
                fallback_queries = list(dict.fromkeys([query_text, *text_queries[:3]]))
                openalex = OpenAlexBackend()
                crossref = CrossrefBackend()
                fallback_results: list[tuple[str, SearchResult]] = []
                for fallback_query in fallback_queries:
                    fallback_results.extend((fallback_query, result) for result in openalex.search_text(fallback_query, limit=8))
                    fallback_results.extend((fallback_query, result) for result in crossref.search_text(fallback_query, limit=8))
                for fallback_query, result in fallback_results:
                    if _source_result_relevant(query_text, fallback_query, result):
                        collected[(result.media_type, result.domain, result.result_url, result.asset_url)] = result
    if mode in {"image", "mixed"} and not motor_numeric_query:
        image_queries = [str(query) for query in plan.get("image_queries", []) if str(query).strip()]
        base_image_query = str(plan.get("query", "")).strip()
        if base_image_query:
            image_queries.extend(f"{base_image_query} site:{domain}" for domain in SOCIAL_DISCOVERY_DOMAINS)
        unique_image_queries = _expand_image_queries(list(dict.fromkeys(image_queries)))

        def fetch_image_results(search_query: str) -> tuple[str, list[SearchResult]]:
            worker_html = BingHtmlBackend()
            worker_google = GoogleSearchBackend()
            worker_api = ConfiguredJsonApiBackend()
            return (
                search_query,
                worker_html.search_images(search_query)
                + worker_google.search_images(search_query)
                + worker_api.search(search_query, "image"),
            )

        report(
            "image_search",
            media_type="image",
            total_queries=len(unique_image_queries),
            completed_queries=0,
            candidate_count=sum(1 for result in collected.values() if result.media_type == "image"),
            domain_count=len({item.domain for item in collected.values() if item.media_type == "image"}),
        )
        completed_image_queries = 0
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(unique_image_queries)))) as pool:
            futures = [pool.submit(fetch_image_results, query) for query in unique_image_queries]
            for future in as_completed(futures):
                completed_image_queries += 1
                try:
                    search_query, results = future.result()
                except Exception:  # noqa: BLE001 - one failed image query must not stop discovery
                    report(
                        "image_search",
                        media_type="image",
                        total_queries=len(unique_image_queries),
                        completed_queries=completed_image_queries,
                        candidate_count=sum(1 for result in collected.values() if result.media_type == "image"),
                        domain_count=len({item.domain for item in collected.values() if item.media_type == "image"}),
                    )
                    continue
                for result in results:
                    if _image_page_relevant(search_query, result):
                        collected[(result.media_type, result.domain, result.result_url, result.asset_url)] = result
                report(
                    "image_search",
                    media_type="image",
                    total_queries=len(unique_image_queries),
                    completed_queries=completed_image_queries,
                    candidate_count=sum(1 for result in collected.values() if result.media_type == "image"),
                    domain_count=len({item.domain for item in collected.values() if item.media_type == "image"}),
                )
        # Some search engines return no usable image asset for a query even
        # though their normal web search finds relevant public pages. Read only
        # standard preview metadata from those pages as a generic fallback.
        # A provider can return a handful of technically valid but unrelated
        # thumbnails.  Treat fewer than eight relevant image candidates as a
        # miss and supplement them with preview metadata from normal web pages.
        image_candidate_count = sum(1 for result in collected.values() if result.media_type == "image")
        if image_candidate_count < 8:
            def fetch_page_image_results(search_query: str) -> tuple[str, list[SearchResult]]:
                worker_html = BingHtmlBackend()
                page_results = worker_html.search_text(search_query)
                images: list[SearchResult] = []
                for page_result in page_results[:10]:
                    if page_result.domain in SEARCH_ENGINE_DOMAINS or page_result.domain in LOW_VALUE_SEARCH_DOMAINS:
                        continue
                    # Bing's normal web results can contain broad semantic
                    # matches (for example a random page that only contains
                    # the word "image").  Do not turn those pages into image
                    # sources: the page itself must still match the image
                    # query before its public preview metadata is accepted.
                    if not _image_page_relevant(search_query, page_result):
                        continue
                    image_result = _page_image_result(page_result)
                    if image_result:
                        images.append(image_result)
                return search_query, images

            fallback_queries = unique_image_queries[:16]
            with ThreadPoolExecutor(max_workers=min(8, max(1, len(fallback_queries)))) as pool:
                futures = [pool.submit(fetch_page_image_results, query) for query in fallback_queries]
                for future in as_completed(futures):
                    try:
                        _, results = future.result()
                    except Exception:  # noqa: BLE001 - metadata fallback is best effort
                        continue
                    for result in results:
                        collected[(result.media_type, result.domain, result.result_url, result.asset_url)] = result
    raw = [
        {**result.as_dict(), "policy_status": "review"}
        for result in collected.values()
        if result.domain and result.domain not in SEARCH_ENGINE_DOMAINS
    ]
    if plan.get("intent_type") == "list" and mode in {"text", "mixed"}:
        known_domains = {item["domain"] for item in raw}
        query = str(plan.get("query", ""))
        fallback_sources = (
            [(domain, url, title) for domain, url, title, _ in SENSOR_NUMERIC_FALLBACK_SOURCES]
            if _is_sensor_query(query)
            else DISEASE_LIST_FALLBACK_SOURCES
            if any(marker in query for marker in ("病症", "疾病", "病名", "症狀", "病種", "病理"))
            else LIST_FALLBACK_SOURCES
        )
        for domain, url, title in fallback_sources:
            if domain not in known_domains:
                raw.append(
                    {
                        "media_type": "text",
                        "domain": domain,
                        "result_url": url,
                        "asset_url": None,
                        "title": title,
                        "snippet": (
                            "氣味、電子鼻與感測器資料來源"
                            if _is_sensor_query(query)
                            else "疾病與病症名稱資料來源"
                            if fallback_sources is DISEASE_LIST_FALLBACK_SOURCES
                            else "植物種類與名稱資料來源"
                        ),
                        "policy_status": "review",
                        "fallback_source": True,
                    }
                )
    motor_markers = ("馬達", "電動機", "直流", "dc motor", "dc-motor", "motor", "gearmotor", "gear motor")
    numeric_markers = ("電流", "轉速", "current", "speed", "rpm", "數據", "資料", "規格")
    if mode in {"text", "mixed"} and any(marker in query_text for marker in motor_markers) and any(
        marker in query_text for marker in numeric_markers
    ):
        known_domains = {item["domain"] for item in raw}
        for domain, url, title, snippet in MOTOR_NUMERIC_FALLBACK_SOURCES:
            if domain not in known_domains:
                raw.append(
                    {
                        "media_type": "text",
                        "domain": domain,
                        "result_url": url,
                        "asset_url": None,
                        "title": title,
                        "snippet": snippet,
                        "policy_status": "review",
                    }
                )
    if mode in {"text", "mixed"} and sensor_query:
        fallback_urls = {url for _, url, _, _ in SENSOR_NUMERIC_FALLBACK_SOURCES}
        for item in raw:
            if item.get("result_url") in fallback_urls:
                item["fallback_source"] = True
        known_urls = {item["result_url"] for item in raw}
        for domain, url, title, snippet in SENSOR_NUMERIC_FALLBACK_SOURCES:
            if url not in known_urls:
                raw.append(
                    {
                        "media_type": "text",
                        "domain": domain,
                        "result_url": url,
                        "asset_url": None,
                        "title": title,
                        "snippet": snippet,
                        "policy_status": "review",
                        "fallback_source": True,
                    }
                )
    if mode in {"text", "mixed"} and electrical_numeric_query:
        fallback_urls = {url for _, url, _, _ in ELECTRICAL_NUMERIC_FALLBACK_SOURCES}
        for item in raw:
            if item.get("result_url") in fallback_urls:
                item["fallback_source"] = True
        known_urls = {item["result_url"] for item in raw}
        for domain, url, title, snippet in ELECTRICAL_NUMERIC_FALLBACK_SOURCES:
            if url not in known_urls:
                raw.append(
                    {
                        "media_type": "text",
                        "domain": domain,
                        "result_url": url,
                        "asset_url": None,
                        "title": title,
                        "snippet": snippet,
                        "policy_status": "review",
                        "fallback_source": True,
                    }
                )
    reviewer = OllamaClient()
    reviewed: list[dict[str, Any]] = []
    text_query = "；".join(str(query) for query in plan.get("text_queries", [])[:3]) or str(plan.get("query", ""))
    image_query = "；".join(str(query) for query in plan.get("image_queries", [])[:3]) or str(plan.get("query", ""))
    for media_type, query in (("text", text_query), ("image", image_query)):
        group = [item for item in raw if item["media_type"] == media_type]
        if (
            plan.get("intent_type") == "list" and media_type == "text"
        ) or (
            motor_numeric_query and media_type == "text"
        ) or (
            sensor_query and media_type == "text"
        ) or (
            electrical_numeric_query and media_type == "text"
        ):
            # List requests need breadth. Keep relevant text results visible
            # so the user can choose domains instead of letting a conservative
            # LLM review collapse the candidate set to a few sources.
            if (sensor_query or electrical_numeric_query) and media_type == "text":
                # Bing can return dictionary or navigation pages for long
                # Chinese technical queries. Show curated topic sources first
                # instead of exposing false positives as selectable sources.
                curated = [item for item in group if item.get("fallback_source")]
                discovered = [item for item in group if not item.get("fallback_source")]
                reviewed.extend((curated + discovered)[:VISIBLE_SOURCE_LIMIT])
            else:
                reviewed.extend(group[:VISIBLE_SOURCE_LIMIT])
        elif media_type == "text":
            # Text candidates have already passed the generic topic gate. Keep
            # the breadth visible so an unfamiliar query is not reduced to a
            # handful of model-selected pages before the user can choose.
            reviewed.extend(group[:VISIBLE_SOURCE_LIMIT])
        else:
            scored = reviewer.score_sources(query, media_type, group[:VISIBLE_SOURCE_LIMIT])
            # Keep search-engine-filtered image candidates when the local
            # reviewer cannot confidently score any of them.  An empty LLM
            # response should not erase otherwise verifiable source pages.
            reviewed.extend(scored or group[:VISIBLE_SOURCE_LIMIT])
    report(
        "source_search_complete",
        candidate_count=len(reviewed),
        domain_count=len({item.get("domain") for item in reviewed if item.get("domain")}),
        text_count=sum(1 for item in reviewed if item.get("media_type") == "text"),
        image_count=sum(1 for item in reviewed if item.get("media_type") == "image"),
    )
    return reviewed
