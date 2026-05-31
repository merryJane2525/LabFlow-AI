import os
import re
from io import BytesIO
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd
import requests
import streamlit as st

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

try:
    import tomllib
except Exception:  # pragma: no cover
    tomllib = None


BASE_DIR = Path(__file__).resolve().parent
NEIS_BASE = "https://open.neis.go.kr/hub"

PERIOD_LABELS = {
    1: "1교시",
    2: "2교시",
    3: "3교시",
    4: "4교시",
    5: "5교시",
    6: "6교시",
    7: "7교시",
    8: "8교시",
    9: "9교시",
    10: "야간 1교시",
    11: "야간 2교시",
    12: "야간 3교시",
    13: "야간 4교시",
}

PERIOD_TIME_LABELS = {
    1: "08:40-09:30",
    2: "09:40-10:30",
    3: "10:40-11:30",
    4: "11:40-12:30",
    5: "13:30-14:20",
    6: "14:30-15:20",
    7: "15:30-16:20",
    8: "16:30-17:20",
    9: "17:30-18:20",
    10: "19:30-20:20",
    11: "20:30-21:20",
    12: "21:30-22:20",
    13: "22:30-23:20",
}

SCORABLE_PERIODS = list(range(1, 12))
DASHBOARD_PERIODS = [8, 9, 10, 11]
EXCLUDED_PERIODS = {12, 13}
WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"]

DEFAULT_SCHOOL = {
    "ATPT_OFCDC_SC_CODE": "K10",
    "ATPT_OFCDC_SC_NM": "강원특별자치도교육청",
    "SD_SCHUL_CODE": "7801101",
    "SCHUL_NM": "강원과학고등학교",
}

LAB_REQUIRED_COLUMNS = [
    "lab_id",
    "lab_name",
    "category",
    "equipment",
    "has_fume_hood",
    "capacity",
    "safety_level",
    "open_periods",
]

RULE_REQUIRED_COLUMNS = ["keyword", "field", "required_equipment", "ppe", "waste", "warning"]

HARD_SCHEDULE_KEYWORDS = ["시험", "고사", "평가", "모의고사"]
SOFT_SCHEDULE_KEYWORDS = ["행사", "체험학습", "대회", "입시설명회", "건강검진"]

ALWAYS_ALLOWED_SUBJECTS = ["r&e", "연구", "과제연구", "자율탐구", "탐구"]
CONDITIONAL_SUBJECTS = ["창체", "자율", "동아리"]
BLOCKED_SUBJECTS = [
    "수학",
    "영어",
    "국어",
    "물리",
    "화학",
    "생명과학",
    "지구과학",
    "진로",
    "통합과학",
    "한국사",
]

HEURISTIC_RULES = [
    {
        "keywords": ["구리", "니켈", "납", "중금속"],
        "field": "환경화학",
        "required_equipment": ["전자저울", "UV-vis 분광광도계"],
        "ppe": ["보안경", "니트릴장갑", "실험복"],
        "waste": ["중금속 폐액"],
        "warning": "중금속 폐액은 일반 폐액과 분리해 회수합니다.",
        "needs_hood": False,
    },
    {
        "keywords": ["염산", "황산", "질산"],
        "field": "화학",
        "required_equipment": ["후드"],
        "ppe": ["보안경", "니트릴장갑", "실험복"],
        "waste": ["산성 폐액"],
        "warning": "강산 취급이므로 후드 내 작업을 권장합니다.",
        "needs_hood": True,
    },
    {
        "keywords": ["수산화나트륨"],
        "field": "화학",
        "required_equipment": [],
        "ppe": ["보안경", "니트릴장갑", "실험복"],
        "waste": ["염기성 폐액"],
        "warning": "강염기 시약이므로 피부 접촉과 비산에 주의합니다.",
        "needs_hood": False,
    },
    {
        "keywords": ["아세톤", "에탄올", "메탄올"],
        "field": "화학",
        "required_equipment": [],
        "ppe": ["보안경", "니트릴장갑", "실험복"],
        "waste": ["유기용매 폐액"],
        "warning": "인화성 물질이므로 화기 사용을 금지합니다.",
        "needs_hood": False,
    },
    {
        "keywords": ["pcr", "전기영동", "대장균", "배양"],
        "field": "생명과학",
        "required_equipment": ["PCR", "전기영동", "마이크로피펫", "원심분리기"],
        "ppe": ["장갑", "실험복"],
        "waste": ["생명과학 실험 폐기물"],
        "warning": "오염 방지를 위해 시료와 작업대를 분리 관리합니다.",
        "needs_hood": False,
    },
    {
        "keywords": ["흡착", "알지네이트", "활성탄", "나노입자"],
        "field": "환경화학",
        "required_equipment": ["전자저울", "자석교반기"],
        "ppe": ["보안경", "마스크", "장갑", "실험복"],
        "waste": ["시료별 분리 폐기"],
        "warning": "분말 비산과 흡입에 주의합니다.",
        "needs_hood": False,
    },
    {
        "keywords": ["co2"],
        "field": "환경과학",
        "required_equipment": ["CO2 센서"],
        "ppe": ["보안경", "장갑"],
        "waste": ["기체 시료 폐기물"],
        "warning": "밀폐 용기 압력 상승에 주의합니다.",
        "needs_hood": False,
    },
]


def ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def clean_html(text: str) -> str:
    if not isinstance(text, str):
        return ""
    text = text.replace("<br/>", "\n").replace("<br>", "\n")
    return re.sub(r"<.*?>", "", text).strip()


def safe_secrets_get(key: str, default: str = "") -> str:
    try:
        value = st.secrets.get(key, default)
        return str(value).strip() if value else default
    except Exception:
        return default


def read_secrets_file() -> Dict[str, Any]:
    path = BASE_DIR / ".streamlit" / "secrets.toml"
    if not path.exists() or tomllib is None:
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def is_valid_neis_key(value: str) -> bool:
    normalized = str(value or "").strip()
    if not normalized:
        return False
    invalid_markers = [
        "api",
        "발급",
        "받아",
        "받으",
        "입력",
        "your",
        "key",
        "여기에",
        "placeholder",
        "?",
    ]
    lowered = normalized.lower()
    return not any(marker in lowered for marker in invalid_markers)


def load_neis_api_key() -> Tuple[str, str]:
    env_key = os.getenv("NEIS_API_KEY", "").strip()
    if is_valid_neis_key(env_key):
        return env_key, "environment"

    streamlit_key = safe_secrets_get("NEIS_API_KEY", "")
    if is_valid_neis_key(streamlit_key):
        return streamlit_key, "streamlit-secrets"

    file_key = str(read_secrets_file().get("NEIS_API_KEY", "")).strip()
    if is_valid_neis_key(file_key):
        return file_key, "secrets.toml"

    return "", "demo"


@st.cache_data(ttl=3600)
def neis_get(endpoint: str, key: str, params: Dict[str, Any]) -> Dict[str, Any]:
    query = {"KEY": key, "Type": "json", "pIndex": 1, "pSize": 100}
    query.update({k: v for k, v in params.items() if v not in [None, ""]})
    url = f"{NEIS_BASE}/{endpoint}"
    try:
        response = requests.get(url, params=query, timeout=12)
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        return {"error": str(exc), "url": url, "params": query}


def extract_rows(payload: Dict[str, Any], root_key: str) -> List[Dict[str, Any]]:
    if not isinstance(payload, dict) or root_key not in payload:
        return []
    section = payload[root_key]
    if not isinstance(section, list):
        return []
    for block in section:
        if isinstance(block, dict) and "row" in block:
            return block["row"]
    return []


def search_school(school_name: str, key: str) -> pd.DataFrame:
    if not key:
        return pd.DataFrame([DEFAULT_SCHOOL | {"SCHUL_NM": school_name or DEFAULT_SCHOOL["SCHUL_NM"]}])
    payload = neis_get("schoolInfo", key, {"SCHUL_NM": school_name})
    rows = extract_rows(payload, "schoolInfo")
    if not rows:
        return pd.DataFrame([DEFAULT_SCHOOL | {"SCHUL_NM": school_name or DEFAULT_SCHOOL["SCHUL_NM"]}])
    return pd.DataFrame(rows)


def demo_schedule(start: date, end: date) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    for current in pd.date_range(start, end, freq="D"):
        if current.weekday() == 2:
            rows.append({"date": current.date(), "EVENT_NM": "R&E 집중 운영일", "AA_YMD": ymd(current.date())})
        if current.weekday() == 4:
            rows.append({"date": current.date(), "EVENT_NM": "학교 행사 준비", "AA_YMD": ymd(current.date())})
    return pd.DataFrame(rows)


def demo_timetable(start: date, end: date, grade: int, class_nm: int) -> pd.DataFrame:
    subjects = {
        1: "수학",
        2: "영어",
        3: "국어",
        4: "화학",
        5: "생명과학",
        6: "R&E" if class_nm % 2 == 1 else "자율탐구",
        7: "동아리" if class_nm % 2 == 0 else "연구",
    }
    rows: List[Dict[str, Any]] = []
    for current in pd.date_range(start, end, freq="D"):
        if current.weekday() >= 5:
            continue
        for period in range(1, 8):
            rows.append(
                {
                    "date": current.date(),
                    "period": period,
                    "subject": subjects[period],
                    "GRADE": grade,
                    "CLASS_NM": class_nm,
                }
            )
    return pd.DataFrame(rows)


def get_schedule(key: str, office: str, school_code: str, start: date, end: date) -> Tuple[pd.DataFrame, str]:
    if not key:
        return demo_schedule(start, end), "demo"
    payload = neis_get(
        "SchoolSchedule",
        key,
        {
            "ATPT_OFCDC_SC_CODE": office,
            "SD_SCHUL_CODE": school_code,
            "AA_FROM_YMD": ymd(start),
            "AA_TO_YMD": ymd(end),
        },
    )
    rows = extract_rows(payload, "SchoolSchedule")
    if not rows:
        return demo_schedule(start, end), "demo"
    df = pd.DataFrame(rows)
    if "AA_YMD" in df.columns:
        df["date"] = pd.to_datetime(df["AA_YMD"], format="%Y%m%d", errors="coerce").dt.date
    return df, "live"


def get_timetable(
    key: str,
    office: str,
    school_code: str,
    start: date,
    end: date,
    grade: int,
    class_nm: int,
) -> Tuple[pd.DataFrame, str]:
    if not key:
        return demo_timetable(start, end, grade, class_nm), "demo"
    payload = neis_get(
        "hisTimetable",
        key,
        {
            "ATPT_OFCDC_SC_CODE": office,
            "SD_SCHUL_CODE": school_code,
            "TI_FROM_YMD": ymd(start),
            "TI_TO_YMD": ymd(end),
            "GRADE": str(grade),
            "CLASS_NM": str(class_nm),
        },
    )
    rows = extract_rows(payload, "hisTimetable")
    if not rows:
        return demo_timetable(start, end, grade, class_nm), "demo"
    df = pd.DataFrame(rows)
    if "ALL_TI_YMD" in df.columns:
        df["date"] = pd.to_datetime(df["ALL_TI_YMD"], format="%Y%m%d", errors="coerce").dt.date
    if "PERIO" in df.columns:
        df["period"] = pd.to_numeric(df["PERIO"], errors="coerce").astype("Int64")
    if "ITRT_CNTNT" in df.columns:
        df["subject"] = df["ITRT_CNTNT"].fillna("")
    if "CLASS_NM" not in df.columns:
        df["CLASS_NM"] = class_nm
    if "GRADE" not in df.columns:
        df["GRADE"] = grade
    return df, "live"


def read_csv_korean_safe(path: Path) -> pd.DataFrame:
    encodings = ["utf-8-sig", "utf-8", "cp949", "euc-kr"]
    for encoding in encodings:
        try:
            return pd.read_csv(path, encoding=encoding)
        except (UnicodeDecodeError, ValueError):
            continue
    return pd.read_csv(path)


@st.cache_data
def load_labs() -> Tuple[pd.DataFrame, List[str]]:
    df = read_csv_korean_safe(BASE_DIR / "data" / "labs.csv")
    return prepare_labs_df(df)


def prepare_labs_df(df: pd.DataFrame) -> Tuple[pd.DataFrame, List[str]]:
    missing_columns = [column for column in LAB_REQUIRED_COLUMNS if column not in df.columns]
    if missing_columns:
        return pd.DataFrame(), missing_columns
    df = df.copy()
    df["equipment_list"] = df["equipment"].fillna("").apply(
        lambda value: [item.strip() for item in str(value).split(";") if item.strip()]
    )
    df["open_period_list"] = df["open_periods"].fillna("").apply(
        lambda value: [int(item.strip()) for item in str(value).split(";") if item.strip().isdigit()]
    )
    df["has_fume_hood"] = df["has_fume_hood"].fillna("N").astype(str).str.upper()
    return df, []


def read_uploaded_csv_korean_safe(uploaded_file: Any) -> pd.DataFrame:
    raw = uploaded_file.getvalue() if hasattr(uploaded_file, "getvalue") else uploaded_file.read()
    encodings = ["utf-8-sig", "utf-8", "cp949", "euc-kr"]
    for encoding in encodings:
        try:
            return pd.read_csv(BytesIO(raw), encoding=encoding)
        except (UnicodeDecodeError, ValueError):
            continue
    return pd.read_csv(BytesIO(raw))


@st.cache_data
def load_rules() -> Tuple[pd.DataFrame, List[str]]:
    df = read_csv_korean_safe(BASE_DIR / "data" / "safety_rules.csv")
    missing_columns = [column for column in RULE_REQUIRED_COLUMNS if column not in df.columns]
    if missing_columns:
        return pd.DataFrame(), missing_columns
    df = df.copy()
    for column in RULE_REQUIRED_COLUMNS:
        df[column] = df[column].fillna("")
    return df, []


def parse_class_numbers(class_text: str) -> Tuple[List[int], List[str]]:
    if not class_text.strip():
        return [], []
    valid_numbers: List[int] = []
    invalid_tokens: List[str] = []
    seen = set()
    for token in class_text.split(","):
        token = token.strip()
        if not token:
            continue
        if token.isdigit():
            value = int(token)
            if value not in seen:
                valid_numbers.append(value)
                seen.add(value)
        else:
            invalid_tokens.append(token)
    return valid_numbers, invalid_tokens


def normalize_subject_name(subject_name: str) -> str:
    text = clean_html(subject_name).lower()
    return re.sub(r"\s+", "", text)


def classify_subject_for_leave(subject_name: str) -> str:
    normalized = normalize_subject_name(subject_name)
    if not normalized:
        return "leave_available"
    if any(keyword in normalized for keyword in ALWAYS_ALLOWED_SUBJECTS):
        return "leave_available"
    if any(keyword in normalized for keyword in CONDITIONAL_SUBJECTS):
        return "conditional"
    if any(keyword in normalized for keyword in BLOCKED_SUBJECTS):
        return "blocked"
    return "blocked"


def get_busy_periods_by_class(timetable_df: pd.DataFrame) -> Dict[int, Dict[date, Dict[int, Dict[str, str]]]]:
    result: Dict[int, Dict[date, Dict[int, Dict[str, str]]]] = {}
    if timetable_df.empty:
        return result
    df = timetable_df.copy()
    df["CLASS_NM"] = pd.to_numeric(df["CLASS_NM"], errors="coerce").fillna(0).astype(int)
    df["period"] = pd.to_numeric(df["period"], errors="coerce").fillna(0).astype(int)
    for _, row in df.iterrows():
        class_num = int(row["CLASS_NM"])
        current_date = row["date"]
        period = int(row["period"])
        subject = str(row.get("subject", ""))
        status = classify_subject_for_leave(subject)
        result.setdefault(class_num, {}).setdefault(current_date, {})[period] = {
            "subject": subject,
            "status": status,
        }
    return result


def build_timetable_basis_for_period(class_statuses: Dict[int, Dict[str, str]]) -> str:
    return ", ".join(f"{class_num}반 {info['subject']} ({info['status_label']})" for class_num, info in sorted(class_statuses.items()))


def calculate_common_leave_periods(
    timetables: List[pd.DataFrame],
    start: date,
    end: date,
) -> Tuple[Dict[date, List[Dict[str, Any]]], pd.DataFrame, Dict[int, Dict[date, Dict[int, Dict[str, str]]]]]:
    merged = pd.concat(timetables, ignore_index=True) if timetables else pd.DataFrame(columns=["date", "period", "subject", "CLASS_NM"])
    busy_by_class = get_busy_periods_by_class(merged)
    class_numbers = sorted(busy_by_class.keys()) if busy_by_class else []

    common_leave_periods: Dict[date, List[Dict[str, Any]]] = {}
    rows: List[Dict[str, Any]] = []

    for ts in pd.date_range(start, end, freq="D"):
        current_date = ts.date()
        entries: List[Dict[str, Any]] = []
        for period in SCORABLE_PERIODS:
            per_class_status: Dict[int, Dict[str, str]] = {}
            overall_status = "available"
            blocked_reasons: List[str] = []
            for class_num in class_numbers:
                info = busy_by_class.get(class_num, {}).get(current_date, {}).get(period, {})
                subject = info.get("subject", "수업 없음")
                status = info.get("status", "leave_available")
                label_map = {"leave_available": "이석 가능", "conditional": "조건부 가능", "blocked": "이석 불가"}
                per_class_status[class_num] = {
                    "subject": subject,
                    "status": status,
                    "status_label": label_map[status],
                }
                if status == "blocked":
                    overall_status = "blocked"
                    blocked_reasons.append(f"{class_num}반 {subject}")
                elif status == "conditional" and overall_status != "blocked":
                    overall_status = "conditional"

            if period in EXCLUDED_PERIODS:
                overall_status = "blocked"
                blocked_reasons.append("야간 3~4교시는 운영 규칙상 제외")

            if current_date.weekday() >= 5:
                overall_status = "blocked"
                blocked_reasons = ["주말은 이석 불가로 설정되어 후보에서 제외됩니다."]

            if not class_numbers:
                overall_status = "available"
                if current_date.weekday() >= 5:
                    overall_status = "blocked"
                    blocked_reasons = ["주말은 이석 불가로 설정되어 후보에서 제외됩니다."]

            if overall_status == "available":
                basis = (
                    f"{', '.join(f'{num}반' for num in class_numbers)} 모두 해당 교시에 일반 수업이 없어 공통 이석 가능 시간으로 판단되었습니다."
                    if class_numbers
                    else "참여 반 정보가 없어 공통 이석 가능 후보로만 표시됩니다."
                )
            elif overall_status == "conditional":
                basis = f"{', '.join(f'{num}반' for num in class_numbers)} 중 창체/자율/동아리 교시가 포함되어 조건부 가능 시간으로 판단되었습니다."
            else:
                basis = " / ".join(blocked_reasons) if blocked_reasons else "운영 규칙상 제외되었습니다."

            entry = {
                "date": current_date,
                "weekday": WEEKDAY_KO[current_date.weekday()],
                "period": period,
                "period_label": PERIOD_LABELS[period],
                "status": overall_status,
                "basis": basis,
                "class_details": per_class_status,
            }
            entries.append(entry)
            rows.append(
                {
                    "date": current_date,
                    "weekday": WEEKDAY_KO[current_date.weekday()],
                    "period": PERIOD_LABELS[period],
                    "status": overall_status,
                    "basis": basis,
                    "class_detail": build_timetable_basis_for_period(per_class_status) if per_class_status else "데이터 없음",
                }
            )
        common_leave_periods[current_date] = entries

    return common_leave_periods, pd.DataFrame(rows), busy_by_class


def generate_available_blocks(
    common_leave_periods: Dict[date, List[Dict[str, Any]]],
    duration_periods: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    blocks: List[Dict[str, Any]] = []
    excluded: List[Dict[str, Any]] = []

    for current_date, entries in common_leave_periods.items():
        allowed_entries = [entry for entry in entries if entry["status"] in {"available", "conditional"}]
        periods = [entry["period"] for entry in allowed_entries]
        entry_map = {entry["period"]: entry for entry in allowed_entries}

        for start_period in SCORABLE_PERIODS:
            block = list(range(start_period, start_period + duration_periods))
            if any(period not in SCORABLE_PERIODS for period in block):
                excluded.append({"date": current_date, "block": block, "reason": "운영 가능 교시 범위를 초과했습니다."})
                continue
            if not set(block).issubset(periods):
                missing = [PERIOD_LABELS[p] for p in block if p not in periods]
                excluded.append({"date": current_date, "block": block, "reason": f"공통 이석 가능 교시가 부족합니다: {', '.join(missing)}"})
                continue

            block_entries = [entry_map[period] for period in block]
            block_status = "conditional" if any(entry["status"] == "conditional" for entry in block_entries) else "available"
            blocks.append(
                {
                    "date": current_date,
                    "weekday": WEEKDAY_KO[current_date.weekday()],
                    "periods": block,
                    "period_block": " ~ ".join(PERIOD_LABELS[p] for p in block),
                    "time_block": " / ".join(PERIOD_TIME_LABELS[p] for p in block),
                    "status": block_status,
                    "basis": " / ".join(dict.fromkeys(entry["basis"] for entry in block_entries)),
                    "class_details": block_entries,
                }
            )
    return blocks, excluded


def evaluate_schedule_conflict(schedule_df: pd.DataFrame, current_date: date) -> Dict[str, Any]:
    result = {
        "schedule_score": 30,
        "schedule_penalty": 0,
        "schedule_status": "clean",
        "events": [],
        "excluded": False,
        "schedule_basis": "해당 날짜에 주요 학사일정 충돌이 없어 감점 없이 추천되었습니다.",
    }
    if schedule_df.empty or "date" not in schedule_df.columns:
        return result
    day_events = schedule_df[schedule_df["date"] == current_date]
    if day_events.empty:
        return result

    events = []
    hard_hit = False
    soft_penalty = 0
    for _, row in day_events.iterrows():
        event_name = clean_html(str(row.get("EVENT_NM", row.get("EVENT_CNTNT", ""))))
        if not event_name:
            continue
        events.append(event_name)
        if any(keyword in event_name for keyword in HARD_SCHEDULE_KEYWORDS):
            hard_hit = True
        elif any(keyword in event_name for keyword in SOFT_SCHEDULE_KEYWORDS):
            soft_penalty += 15
        else:
            soft_penalty += 8

    result["events"] = events
    if hard_hit:
        result["schedule_score"] = 0
        result["schedule_penalty"] = 30
        result["schedule_status"] = "excluded"
        result["excluded"] = True
        result["schedule_basis"] = "해당 날짜에 시험/고사/평가 계열 학사일정이 있어 후보에서 제외되었습니다."
        return result

    result["schedule_penalty"] = soft_penalty
    result["schedule_score"] = max(0, 30 - soft_penalty)
    result["schedule_status"] = "warning" if soft_penalty else "clean"
    if soft_penalty:
        result["schedule_basis"] = "해당 날짜에 학교 행사가 있어 학사일정 점수가 감점되었습니다."
    return result


def extract_experiment_requirements(description: str, rules: pd.DataFrame) -> Dict[str, Any]:
    desc = description.strip()
    lowered = desc.lower()
    required_equipment = set()
    ppe = set()
    waste = set()
    warnings = []
    matched_keywords = []
    fields = []
    needs_hood = False

    for _, row in rules.iterrows():
        keyword = str(row.get("keyword", "")).strip()
        if keyword and keyword.lower() in lowered:
            matched_keywords.append(keyword)
            if row.get("field"):
                fields.append(str(row["field"]))
            for item in str(row.get("required_equipment", "")).split(";"):
                item = item.strip()
                if item:
                    required_equipment.add(item)
                    if item == "후드":
                        needs_hood = True
            for item in str(row.get("ppe", "")).split(";"):
                item = item.strip()
                if item:
                    ppe.add(item)
            for item in str(row.get("waste", "")).split(";"):
                item = item.strip()
                if item:
                    waste.add(item)
            warning = clean_html(str(row.get("warning", "")))
            if warning:
                warnings.append(warning)

    for rule in HEURISTIC_RULES:
        if any(keyword in lowered for keyword in rule["keywords"]):
            matched_keywords.extend(rule["keywords"])
            fields.append(rule["field"])
            for item in rule["required_equipment"]:
                required_equipment.add(item)
            for item in rule["ppe"]:
                ppe.add(item)
            for item in rule["waste"]:
                waste.add(item)
            warnings.append(rule["warning"])
            needs_hood = needs_hood or rule["needs_hood"]

    extra_map = {
        "ph": "pH meter",
        "pcr": "PCR",
        "전기영동": "전기영동",
        "원심분리기": "원심분리기",
        "마이크로피펫": "마이크로피펫",
        "전자저울": "전자저울",
        "자석교반기": "자석교반기",
        "uv-vis": "UV-vis 분광광도계",
        "uv vis": "UV-vis 분광광도계",
        "분광광도계": "UV-vis 분광광도계",
        "열화상 카메라": "열화상 카메라",
        "온도 센서": "온도 센서",
        "망원경": "망원경",
        "편광현미경": "편광현미경",
    }
    for keyword, equipment in extra_map.items():
        if keyword in lowered:
            required_equipment.add(equipment)

    if "후드" in lowered:
        needs_hood = True
        required_equipment.add("후드")

    if not ppe:
        ppe.update(["보안경", "장갑", "실험복"])
    if not waste:
        waste.add("실험실 지도교사 확인 후 분리 배출")
    if not warnings:
        warnings.append("실험 전 안전교육과 MSDS 확인이 필요합니다.")

    return {
        "field": " / ".join(sorted(set(fields))) if fields else "일반 실험",
        "required_equipment": sorted(required_equipment),
        "ppe": sorted(ppe),
        "waste": sorted(waste),
        "warnings": list(dict.fromkeys(warnings)),
        "matched_keywords": sorted(set(matched_keywords)),
        "needs_hood": needs_hood,
    }


def normalize_experiment_text(text: str) -> Tuple[str, str]:
    cleaned = clean_html(text).lower()
    compact = re.sub(r"[\s_\-/,():.\[\]{}]+", "", cleaned)
    return cleaned, compact


def keyword_in_text(raw_text: str, compact_text: str, keyword: str) -> bool:
    lowered_keyword = str(keyword or "").strip().lower()
    if not lowered_keyword:
        return False
    compact_keyword = re.sub(r"[\s_\-/,():.\[\]{}]+", "", lowered_keyword)
    return lowered_keyword in raw_text or compact_keyword in compact_text


def add_requirement_items(target: set, raw_value: Any) -> None:
    for item in str(raw_value or "").split(";"):
        item = item.strip()
        if item:
            target.add(item)


EXPERIMENT_EQUIPMENT_ALIASES = {
    "ph": "pH meter",
    "phmeter": "pH meter",
    "ph미터": "pH meter",
    "pcr": "PCR",
    "thermalcycler": "PCR",
    "전자저울": "전자저울",
    "저울": "전자저울",
    "uvvis": "UV-vis 분광광도계",
    "uv-vis": "UV-vis 분광광도계",
    "분광광도계": "UV-vis 분광광도계",
    "spectrophotometer": "UV-vis 분광광도계",
    "자석교반기": "자석교반기",
    "교반기": "자석교반기",
    "원심분리기": "원심분리기",
    "centrifuge": "원심분리기",
    "마이크로피펫": "마이크로피펫",
    "micropipette": "마이크로피펫",
    "피펫": "마이크로피펫",
    "전기영동": "전기영동",
    "gel": "전기영동",
    "겔전기영동": "전기영동",
    "멸균기": "멸균기",
    "배양기": "배양기",
    "incubator": "배양기",
    "동결건조기": "동결건조기",
    "열화상카메라": "열화상 카메라",
    "열화상": "열화상 카메라",
    "thermalcamera": "열화상 카메라",
    "온도센서": "온도 센서",
    "temperaturesensor": "온도 센서",
    "3d프린터": "3D 프린터",
    "3dprinter": "3D 프린터",
    "레이저커팅기": "레이저커팅기",
    "lasercutter": "레이저커팅기",
    "초고속카메라": "초고속 카메라",
    "망원경": "망원경",
    "편광현미경": "편광현미경",
    "sem": "SEM",
    "ftir": "FT-IR",
    "nmr": "NMR",
}


def infer_field_from_text(raw_text: str, compact_text: str) -> str:
    field_aliases = {
        "분자생물학": ["pcr", "dna", "rna", "유전자", "전기영동"],
        "생명과학": ["단백질", "효소", "배양", "대장균", "세포", "미생물"],
        "환경화학": ["흡착", "중금속", "구리", "니켈", "납", "수질", "오염"],
        "화학": ["염산", "황산", "질산", "아세톤", "에탄올", "메탄올", "용매"],
        "물리": ["열화상", "단열", "온도", "레이저", "진동", "속도"],
        "지구과학": ["망원경", "광물", "편광", "대기", "co2"],
    }
    for field_name, aliases in field_aliases.items():
        if any(keyword_in_text(raw_text, compact_text, alias) for alias in aliases):
            return field_name
    return "일반 실험"


def extract_experiment_requirements(description: str, rules: pd.DataFrame) -> Dict[str, Any]:
    desc = description.strip()
    lowered, compact = normalize_experiment_text(desc)
    required_equipment = set()
    ppe = set()
    waste = set()
    warnings = []
    matched_keywords = []
    fields = []
    needs_hood = False

    for _, row in rules.iterrows():
        keyword = str(row.get("keyword", "")).strip()
        if keyword and keyword_in_text(lowered, compact, keyword):
            matched_keywords.append(keyword)
            if row.get("field"):
                fields.append(str(row["field"]))
            add_requirement_items(required_equipment, row.get("required_equipment", ""))
            add_requirement_items(ppe, row.get("ppe", ""))
            add_requirement_items(waste, row.get("waste", ""))
            warning = clean_html(str(row.get("warning", "")))
            if warning:
                warnings.append(warning)

    for rule in HEURISTIC_RULES:
        if any(keyword_in_text(lowered, compact, keyword) for keyword in rule["keywords"]):
            matched_keywords.extend(rule["keywords"])
            fields.append(rule["field"])
            required_equipment.update(rule["required_equipment"])
            ppe.update(rule["ppe"])
            waste.update(rule["waste"])
            warnings.append(rule["warning"])
            needs_hood = needs_hood or rule["needs_hood"]

    for alias, equipment in EXPERIMENT_EQUIPMENT_ALIASES.items():
        if keyword_in_text(lowered, compact, alias):
            required_equipment.add(equipment)

    if keyword_in_text(lowered, compact, "후드") or keyword_in_text(lowered, compact, "hood"):
        needs_hood = True
        required_equipment.add("후드")

    if "후드" in required_equipment:
        needs_hood = True

    inferred_field = infer_field_from_text(lowered, compact)
    if inferred_field:
        fields.append(inferred_field)

    if not matched_keywords and not required_equipment:
        warnings.append("실험 설명이 포괄적이어서 일반 안전 규칙으로 해석했습니다. 핵심 시약이나 장비명을 더 적으면 정확도가 올라갑니다.")

    if not ppe:
        ppe.update(["보안경", "장갑", "실험복"])
    if not waste:
        waste.add("실험실 지침에 따라 시료별 분리 배출")
    if not warnings:
        warnings.append("실험 전 안전교육과 MSDS 확인이 필요합니다.")

    return {
        "field": " / ".join(sorted(set(fields))) if fields else "일반 실험",
        "required_equipment": sorted(required_equipment),
        "ppe": sorted(ppe),
        "waste": sorted(waste),
        "warnings": list(dict.fromkeys(warnings)),
        "matched_keywords": sorted(set(matched_keywords)),
        "needs_hood": needs_hood,
    }


def evaluate_lab_match(lab: pd.Series, requirements: Dict[str, Any]) -> Dict[str, Any]:
    req_equipment = set(requirements["required_equipment"])
    lab_equipment = set(lab["equipment_list"])
    matched = sorted(req_equipment & lab_equipment)
    missing = sorted(req_equipment - lab_equipment)
    match_ratio = len(matched) / max(len(req_equipment), 1) if req_equipment else 1.0
    equipment_score = 35 + int(match_ratio * 35) - 12 * len(missing)

    hood_bonus = 0
    hood_comment = "후드 조건과 무관"
    if requirements["needs_hood"]:
        if lab["has_fume_hood"] == "Y":
            hood_bonus = 12
            hood_comment = "후드 필요 조건을 충족합니다."
        else:
            hood_bonus = -30
            hood_comment = "후드 필요 조건을 충족하지 못합니다."

    safety_score = max(0, 20 - int(lab["safety_level"]) * 2 + hood_bonus)
    return {
        "lab_equipment_score": max(0, equipment_score),
        "safety_score": max(0, safety_score),
        "matched_equipment": matched,
        "missing_equipment": missing,
        "hood_comment": hood_comment,
        "lab_basis": f"장비 충족률 {int(match_ratio * 100)}%, {hood_comment}",
    }


def explain_public_data_basis(row: pd.Series) -> Dict[str, str]:
    return {
        "timetable_basis": row["timetable_basis"],
        "schedule_basis": row["schedule_basis"],
        "public_data_basis": f"{row['data_mode_label']} 기준으로 시간표 {row['timetable_rows']}행, 학사일정 {row['schedule_rows']}행이 계산에 반영되었습니다.",
    }


def generate_candidates(
    available_blocks: List[Dict[str, Any]],
    schedule_df: pd.DataFrame,
    labs: pd.DataFrame,
    requirements: Dict[str, Any],
    duration_periods: int,
    avoid_late: bool,
    data_mode_label_text: str,
    timetable_rows: int,
    schedule_rows: int,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    candidates: List[Dict[str, Any]] = []
    excluded: List[Dict[str, Any]] = []
    astronomy_mode = is_astronomy_observation_experiment(requirements, requirements.get("field", ""))

    for block in available_blocks:
        current_date = block["date"]
        schedule_info = evaluate_schedule_conflict(schedule_df, current_date)
        if schedule_info["excluded"]:
            excluded.append({"date": current_date, "period_block": block["period_block"], "lab_name": "-", "reason": schedule_info["schedule_basis"]})
            continue

        continuity_score = 20 + duration_periods * 5
        timetable_score = 100 if block["status"] == "available" else 70

        time_penalty = 0
        time_penalty_reasons: List[str] = []
        if any(period == 9 for period in block["periods"]):
            time_penalty += 4
            time_penalty_reasons.append("석식 인접 시간대")
        if any(period >= 10 for period in block["periods"]) and not astronomy_mode:
            time_penalty += 8
            time_penalty_reasons.append("야간 시간대")
        if avoid_late and any(period >= 10 for period in block["periods"]) and not astronomy_mode:
            time_penalty += 10
            time_penalty_reasons.append("늦은 시간 피하기 옵션 반영")

        astronomy_bonus = 0
        astronomy_basis = "일반 실험 시간대 규칙 적용"
        if astronomy_mode:
            astronomy_timing = evaluate_astronomy_observation_timing(block, current_date)
            if astronomy_timing["excluded"]:
                excluded.append({"date": current_date, "period_block": block["period_block"], "lab_name": "-", "reason": astronomy_timing["basis"]})
                continue
            astronomy_bonus = astronomy_timing["bonus"]
            astronomy_basis = astronomy_timing["basis"]
            time_penalty = max(0, time_penalty + astronomy_timing["penalty_adjustment"])
            continuity_score += 6 if len(block["periods"]) >= 2 else 0
            if len(block["periods"]) >= 3:
                continuity_score += 4
            time_penalty_reasons.append("천체 관측 실험은 야간 시간 패널티를 완화함")

        for _, lab in labs.iterrows():
            if not set(block["periods"]).issubset(set(lab["open_period_list"])):
                excluded.append({"date": current_date, "period_block": block["period_block"], "lab_name": lab["lab_name"], "reason": "실험실 사용 가능 교시와 맞지 않아 제외했습니다."})
                continue

            lab_info = evaluate_lab_match(lab, requirements)
            final_score = (
                timetable_score
                + continuity_score
                + lab_info["lab_equipment_score"]
                + lab_info["safety_score"]
                + schedule_info["schedule_score"]
                + astronomy_bonus
                - time_penalty
            )

            basis = explain_public_data_basis(
                pd.Series(
                    {
                        "timetable_basis": block["basis"],
                        "schedule_basis": schedule_info["schedule_basis"],
                        "data_mode_label": data_mode_label_text,
                        "timetable_rows": timetable_rows,
                        "schedule_rows": schedule_rows,
                    }
                )
            )

            candidates.append(
                {
                    "date": current_date,
                    "weekday": block["weekday"],
                    "period_block": block["period_block"],
                    "time_block": block["time_block"],
                    "lab_name": lab["lab_name"],
                    "category": lab["category"],
                    "timetable_score": timetable_score,
                    "continuity_score": continuity_score,
                    "lab_equipment_score": lab_info["lab_equipment_score"],
                    "safety_score": lab_info["safety_score"],
                    "schedule_score": schedule_info["schedule_score"],
                    "astronomy_bonus": astronomy_bonus,
                    "time_penalty": time_penalty,
                    "final_score": final_score,
                    "matched_equipment": ", ".join(lab_info["matched_equipment"]) if lab_info["matched_equipment"] else "-",
                    "missing_equipment": ", ".join(lab_info["missing_equipment"]) if lab_info["missing_equipment"] else "-",
                    "ppe": ", ".join(requirements["ppe"]),
                    "waste": ", ".join(requirements["waste"]),
                    "warnings": " / ".join(requirements["warnings"][:3]),
                    "timetable_basis": basis["timetable_basis"],
                    "schedule_basis": basis["schedule_basis"],
                    "public_data_basis": basis["public_data_basis"],
                    "schedule_events": ", ".join(schedule_info["events"]) if schedule_info["events"] else "없음",
                    "lab_basis": lab_info["lab_basis"],
                    "astronomy_basis": astronomy_basis,
                    "time_penalty_basis": ", ".join(time_penalty_reasons) if time_penalty_reasons else "없음",
                    "score_breakdown": (
                        f"timetable_score={timetable_score}, continuity_score={continuity_score}, "
                        f"lab_equipment_score={lab_info['lab_equipment_score']}, safety_score={lab_info['safety_score']}, "
                        f"schedule_score={schedule_info['schedule_score']}, astronomy_bonus={astronomy_bonus}, time_penalty={time_penalty}"
                    ),
                }
            )

    candidate_df = pd.DataFrame(candidates)
    excluded_df = pd.DataFrame(excluded)
    if candidate_df.empty:
        return candidate_df, excluded_df
    return candidate_df.sort_values("final_score", ascending=False).reset_index(drop=True), excluded_df
def data_mode_label(schedule_source: str, timetable_sources: List[str]) -> str:
    if schedule_source == "live" and timetable_sources and all(source == "live" for source in timetable_sources):
        return "나이스 공공데이터 연결됨"
    if schedule_source == "demo" and all(source == "demo" for source in timetable_sources):
        return "데모 데이터로 실행 중"
    return "일부 공공데이터 호출 실패, 데모 데이터 보완 사용"


def build_run_bundle(
    api_key: str,
    selected_school: Dict[str, Any],
    start: date,
    end: date,
    grade: int,
    class_numbers: List[int],
    duration_periods: int,
    avoid_late: bool,
    experiment_desc: str,
    custom_labs_df: pd.DataFrame | None = None,
) -> Dict[str, Any]:
    labs, missing_lab_columns = prepare_labs_df(custom_labs_df) if custom_labs_df is not None else load_labs()
    rules, missing_rule_columns = load_rules()
    if missing_lab_columns:
        return {"errors": [f"labs.csv에 필요한 컬럼이 없습니다: {', '.join(missing_lab_columns)}"]}
    if missing_rule_columns:
        return {"errors": [f"safety_rules.csv에 필요한 컬럼이 없습니다: {', '.join(missing_rule_columns)}"]}

    schedule_df, schedule_source = get_schedule(api_key, selected_school["ATPT_OFCDC_SC_CODE"], selected_school["SD_SCHUL_CODE"], start, end)

    timetables: List[pd.DataFrame] = []
    timetable_sources: List[str] = []
    for class_num in class_numbers:
        table_df, source = get_timetable(
            api_key,
            selected_school["ATPT_OFCDC_SC_CODE"],
            selected_school["SD_SCHUL_CODE"],
            start,
            end,
            grade,
            class_num,
        )
        table_df = table_df.copy()
        table_df["CLASS_NM"] = class_num
        timetables.append(table_df)
        timetable_sources.append(source)

    requirements = extract_experiment_requirements(experiment_desc, rules)
    common_leave_periods, common_leave_df, busy_by_class = calculate_common_leave_periods(timetables, start, end)
    available_blocks, excluded_blocks = generate_available_blocks(common_leave_periods, duration_periods)
    mode_label_text = data_mode_label(schedule_source, timetable_sources)
    candidates, excluded_candidates = generate_candidates(
        available_blocks,
        schedule_df,
        labs,
        requirements,
        duration_periods,
        avoid_late,
        mode_label_text,
        sum(len(frame) for frame in timetables),
        len(schedule_df),
    )
    excluded_df = (
        pd.concat([pd.DataFrame(excluded_blocks), excluded_candidates], ignore_index=True)
        if excluded_blocks or not excluded_candidates.empty
        else pd.DataFrame()
    )

    return {
        "labs": labs,
        "rules": rules,
        "requirements": requirements,
        "schedule_df": schedule_df,
        "schedule_source": schedule_source,
        "timetables": timetables,
        "timetable_sources": timetable_sources,
        "data_mode_label": mode_label_text,
        "common_leave_periods": common_leave_periods,
        "common_leave_df": common_leave_df,
        "busy_by_class": busy_by_class,
        "available_blocks": available_blocks,
        "excluded_df": excluded_df,
        "candidates": candidates,
        "class_numbers": class_numbers,
    }


def render_calculation_expander(bundle: Dict[str, Any]) -> None:
    with st.expander("참여 반별 수업 교시 보기", expanded=False):
        for class_num, date_map in bundle["busy_by_class"].items():
            rows = []
            for current_date, period_map in date_map.items():
                rows.append({"날짜": current_date, "수업 교시": ", ".join(f"{PERIOD_LABELS[p]}:{i['subject']}" for p, i in sorted(period_map.items()))})
            st.write(f"{class_num}반")
            st.dataframe(pd.DataFrame(rows), width="stretch")

    with st.expander("공통 이석 가능 교시 보기", expanded=False):
        st.dataframe(bundle["common_leave_df"], width="stretch")

    with st.expander("생성된 후보 시간 블록 보기", expanded=False):
        block_rows = [{"날짜": b["date"], "요일": b["weekday"], "시간대": b["period_block"], "근거": b["basis"], "상태": b["status"]} for b in bundle["available_blocks"]]
        st.dataframe(pd.DataFrame(block_rows), width="stretch")

    with st.expander("후보별 점수 breakdown 보기", expanded=False):
        if bundle["candidates"].empty:
            st.info("점수 계산된 후보가 없습니다.")
        else:
            cols = ["date", "weekday", "period_block", "lab_name", "timetable_score", "continuity_score", "lab_equipment_score", "safety_score", "schedule_score", "time_penalty", "final_score", "score_breakdown"]
            st.dataframe(bundle["candidates"][cols], width="stretch")

    with st.expander("제외된 후보와 제외 사유 보기", expanded=False):
        if bundle["excluded_df"].empty:
            st.info("제외된 후보가 없습니다.")
        else:
            st.dataframe(bundle["excluded_df"], width="stretch")


def _status_chip_text(status: str) -> str:
    return {
        "available": "가능",
        "conditional": "조건부",
        "blocked": "불가",
    }.get(str(status), str(status))


def _style_calc_table(value: Any) -> str:
    text = str(value)
    if "가능" in text:
        return "background-color: rgba(20, 184, 166, 0.16); color: #0f766e; font-weight: 700;"
    if "조건부" in text:
        return "background-color: rgba(245, 158, 11, 0.16); color: #b45309; font-weight: 700;"
    if "불가" in text:
        return "background-color: rgba(239, 68, 68, 0.12); color: #b91c1c; font-weight: 700;"
    return ""


def build_class_timetable_matrix(date_map: Dict[date, Dict[int, Dict[str, str]]]) -> pd.DataFrame:
    dates = sorted(date_map.keys())
    columns = [f"{current.strftime('%m/%d')} {WEEKDAY_KO[current.weekday()]}" for current in dates]
    matrix_rows: Dict[str, List[str]] = {}
    for period in range(1, 9):
        row_values: List[str] = []
        for current in dates:
            info = date_map.get(current, {}).get(period)
            subject = clean_html(str(info.get("subject", "")).strip()) if info else ""
            row_values.append(subject if subject else "수업없음")
        matrix_rows[f"{PERIOD_LABELS.get(period, str(period))}\n{PERIOD_TIME_LABELS.get(period, '')}"] = row_values
    return pd.DataFrame(matrix_rows, index=columns).T


def build_common_leave_matrix(common_leave_periods: Dict[date, List[Dict[str, Any]]]) -> pd.DataFrame:
    dates = sorted(common_leave_periods.keys())
    columns = [f"{current.strftime('%m/%d')} {WEEKDAY_KO[current.weekday()]}" for current in dates]
    matrix_rows: Dict[str, List[str]] = {}
    for period in DASHBOARD_PERIODS:
        row_values: List[str] = []
        for current in dates:
            entry = next((item for item in common_leave_periods.get(current, []) if item["period"] == period), None)
            row_values.append(_status_chip_text(entry["status"]) if entry else "불가")
        matrix_rows[f"{PERIOD_LABELS.get(period, str(period))}\n{PERIOD_TIME_LABELS.get(period, '')}"] = row_values
    return pd.DataFrame(matrix_rows, index=columns).T


def build_available_blocks_matrix(available_blocks: List[Dict[str, Any]]) -> pd.DataFrame:
    if not available_blocks:
        return pd.DataFrame()
    rows = []
    for block in available_blocks:
        rows.append(
            {
                "날짜": block["date"],
                "요일": block["weekday"],
                "후보 시간 블록": block["period_block"],
                "실제 시간": block["time_block"],
                "상태": _status_chip_text(block["status"]),
                "판단 근거": block["basis"],
            }
        )
    return pd.DataFrame(rows)


def _style_plain_matrix(df: pd.DataFrame) -> pd.io.formats.style.Styler:
    return df.style.set_properties(**{"white-space": "pre-wrap", "text-align": "center"})


def render_calculation_expander(bundle: Dict[str, Any]) -> None:
    with st.expander("참여 반별 수업 교시 보기", expanded=False):
        if not bundle["busy_by_class"]:
            st.info("표시할 반별 시간표가 없습니다.")
        else:
            for class_num, date_map in sorted(bundle["busy_by_class"].items()):
                st.markdown(f"### {class_num}반 시간표")
                st.dataframe(_style_plain_matrix(build_class_timetable_matrix(date_map)), width="stretch")

    with st.expander("공통 이석 가능 교시", expanded=False):
        common_matrix = build_common_leave_matrix(bundle["common_leave_periods"])
        if common_matrix.empty:
            st.info("공통 이석 가능 교시가 아직 계산되지 않았습니다.")
        else:
            st.caption("가능, 조건부, 불가 상태를 시간표처럼 확인할 수 있습니다.")
            st.dataframe(common_matrix.style.map(_style_calc_table).set_properties(**{"text-align": "center"}), width="stretch")

    with st.expander("생성된 후보 시간 블록 보기", expanded=False):
        blocks_df = build_available_blocks_matrix(bundle["available_blocks"])
        if blocks_df.empty:
            st.info("생성된 후보 시간 블록이 없습니다.")
        else:
            st.dataframe(blocks_df.style.map(_style_calc_table, subset=["상태"]), width="stretch")

    with st.expander("후보별 점수 breakdown 보기", expanded=False):
        if bundle["candidates"].empty:
            st.info("점수 계산된 후보가 없습니다.")
        else:
            cols = ["date", "weekday", "period_block", "lab_name", "timetable_score", "continuity_score", "lab_equipment_score", "safety_score", "schedule_score", "time_penalty", "final_score", "score_breakdown"]
            st.dataframe(bundle["candidates"][cols], width="stretch")

    with st.expander("제외된 후보와 제외 사유 보기", expanded=False):
        if bundle["excluded_df"].empty:
            st.info("제외된 후보가 없습니다.")
        else:
            st.dataframe(bundle["excluded_df"], width="stretch")


def render_public_data_tab(bundle: Dict[str, Any], selected_school: Dict[str, Any]) -> None:
    st.markdown("### 공공데이터 근거")
    st.write(f"- 선택 학교명: {selected_school.get('SCHUL_NM', DEFAULT_SCHOOL['SCHUL_NM'])}")
    st.write(f"- 교육청 코드: {selected_school.get('ATPT_OFCDC_SC_CODE', DEFAULT_SCHOOL['ATPT_OFCDC_SC_CODE'])}")
    st.write(f"- 학교 코드: {selected_school.get('SD_SCHUL_CODE', DEFAULT_SCHOOL['SD_SCHUL_CODE'])}")
    st.write(f"- 데이터 모드: {bundle['data_mode_label']}")
    st.write(f"- 불러온 학사일정 행 수: {len(bundle['schedule_df'])}")
    st.write(f"- 불러온 시간표 행 수: {sum(len(frame) for frame in bundle['timetables'])}")
    st.write(f"- 참여 반 목록: {', '.join(map(str, bundle['class_numbers']))}")

    with st.expander("날짜별 공통 이석 가능 교시 표", expanded=True):
        st.dataframe(bundle["common_leave_df"], width="stretch")

    with st.expander("학사일정 이벤트 목록", expanded=False):
        if bundle["schedule_df"].empty:
            st.info("학사일정 데이터가 없습니다.")
        else:
            cols = [col for col in ["date", "EVENT_NM"] if col in bundle["schedule_df"].columns]
            st.dataframe(bundle["schedule_df"][cols], width="stretch")

    with st.expander("시간표 원본 일부", expanded=False):
        merged = pd.concat(bundle["timetables"], ignore_index=True) if bundle["timetables"] else pd.DataFrame()
        if merged.empty:
            st.info("시간표 데이터가 없습니다.")
        else:
            cols = [col for col in ["date", "CLASS_NM", "period", "subject"] if col in merged.columns]
            st.dataframe(merged[cols].head(40), width="stretch")


def build_dashboard_css() -> None:
    st.markdown(
        """
        <style>
        [data-testid="stSidebar"] {
            display: none;
        }
        .stApp {
            background:
                radial-gradient(circle at top right, rgba(14, 165, 233, 0.12), transparent 24%),
                radial-gradient(circle at top left, rgba(45, 212, 191, 0.10), transparent 20%),
                linear-gradient(180deg, #f7fbff 0%, #eef6fb 100%);
        }
        .block-container {
            max-width: 1420px;
            padding-top: 2.2rem;
            padding-bottom: 3rem;
        }
        .hero, .input-panel, .status-bar, .result-panel, .soft-box, .matrix-wrap {
            background: rgba(255, 255, 255, 0.94);
            border: 1px solid rgba(148, 163, 184, 0.18);
            box-shadow: 0 12px 32px rgba(15, 23, 42, 0.07);
            border-radius: 24px;
        }
        .hero {
            padding: 2rem 2.2rem;
            margin-bottom: 1rem;
        }
        .hero h1 {
            margin: 0 0 0.35rem 0;
            font-size: 2.3rem;
            line-height: 1.05;
            color: #0f172a;
            letter-spacing: -0.03em;
        }
        .subtitle {
            font-size: 1.04rem;
            font-weight: 700;
            color: #0369a1;
            margin-bottom: 0.75rem;
        }
        .description {
            color: #475569;
            line-height: 1.65;
        }
        .input-panel {
            padding: 1rem 1.15rem;
            margin-bottom: 1rem;
        }
        .panel-title {
            font-size: 1.06rem;
            font-weight: 800;
            color: #0f172a;
            margin-bottom: 0.18rem;
        }
        .panel-desc {
            color: #64748b;
            font-size: 0.92rem;
            margin-bottom: 0.2rem;
        }
        .status-bar {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.8rem;
            padding: 0.9rem 1rem;
            margin-bottom: 1rem;
        }
        .status-tile {
            padding: 0.8rem 0.9rem;
            border-radius: 18px;
            background: linear-gradient(180deg, #ffffff, #f8fbff);
            border: 1px solid rgba(148, 163, 184, 0.16);
        }
        .status-label {
            font-size: 0.78rem;
            color: #64748b;
            margin-bottom: 0.25rem;
        }
        .status-value {
            font-size: 1rem;
            font-weight: 700;
            color: #0f172a;
        }
        .matrix-wrap {
            padding: 1rem;
            overflow-x: auto;
        }
        .matrix {
            width: 100%;
            border-collapse: separate;
            border-spacing: 0.45rem;
        }
        .matrix th {
            padding: 0.65rem 0.45rem;
            text-align: center;
            color: #475569;
            font-size: 0.85rem;
        }
        .matrix td {
            min-width: 110px;
            padding: 0.9rem 0.35rem;
            text-align: center;
            font-weight: 700;
            border-radius: 16px;
        }
        .matrix td.available {
            background: rgba(20, 184, 166, 0.18);
            color: #0f766e;
        }
        .matrix td.conditional {
            background: rgba(245, 158, 11, 0.18);
            color: #b45309;
        }
        .matrix td.blocked {
            background: rgba(239, 68, 68, 0.12);
            color: #b91c1c;
        }
        .result-panel, .soft-box {
            padding: 1.1rem 1.15rem;
        }
        .score-row {
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
            margin: 0.95rem 0 1rem;
        }
        .score-chip, .inline-tag {
            display: inline-flex;
            align-items: center;
            padding: 0.35rem 0.7rem;
            border-radius: 999px;
            background: #eff6ff;
            border: 1px solid rgba(59, 130, 246, 0.14);
            color: #1d4ed8;
            font-size: 0.82rem;
            font-weight: 700;
        }
        .detail-block {
            padding-top: 0.8rem;
            margin-top: 0.8rem;
            border-top: 1px solid rgba(148, 163, 184, 0.16);
        }
        .detail-label {
            font-size: 0.82rem;
            font-weight: 800;
            color: #0f172a;
            margin-bottom: 0.28rem;
        }
        .detail-value {
            color: #475569;
            line-height: 1.6;
        }
        div[data-testid="stTextInput"] input,
        div[data-testid="stTextArea"] textarea,
        div[data-testid="stDateInput"] input,
        div[data-testid="stSelectbox"] div[data-baseweb="select"],
        div[data-testid="stNumberInput"] input {
            border-radius: 14px !important;
        }
        div[data-testid="stButton"] > button {
            border-radius: 14px !important;
            min-height: 2.8rem;
            font-weight: 700;
        }
        @media (max-width: 1100px) {
            .status-bar {
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_hero() -> None:
    st.markdown(
        """
        <div class="hero">
            <h1>LabFlow-AI</h1>
            <div class="subtitle">\uad50\uc721 \uacf5\uacf5\ub370\uc774\ud130\ub85c \uc2e4\ud5d8 \uc2dc\uac04\uc744 \ucc3e\ub294 \uc11c\ube44\uc2a4</div>
            <div class="description">
                \uc2dc\uac04\ud45c\uc640 \ud559\uc0ac\uc77c\uc815\uc744 \uac19\uc774 \ubcf4\uace0, \uc2e4\uc81c\ub85c \ube44\ub294 \uc2dc\uac04\uc5d0 \ub9de\ucdb0 \uc2e4\ud5d8\uc2e4\uacfc \uc7a5\ube44\uae4c\uc9c0 \ud55c \ubc88\uc5d0 \ucd94\ucc9c\ud569\ub2c8\ub2e4.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

def render_status_bar(selected_school: Dict[str, Any], bundle: Dict[str, Any] | None, mode_preview: str) -> None:
    school_connected = "\ud655\uc778\ub428" if selected_school else "\ub300\uae30 \uc911"
    timetable_rows = sum(len(frame) for frame in bundle["timetables"]) if bundle and "timetables" in bundle else 0
    schedule_rows = len(bundle["schedule_df"]) if bundle and "schedule_df" in bundle else 0
    mode_label_text = bundle.get("data_mode_label", mode_preview) if bundle else mode_preview
    st.markdown(
        f"""
        <div class="status-bar">
            <div class="status-tile"><div class="status-label">\ud559\uad50 \uc815\ubcf4</div><div class="status-value">{school_connected}</div></div>
            <div class="status-tile"><div class="status-label">\ubd88\ub7ec\uc628 \uc2dc\uac04\ud45c</div><div class="status-value">{timetable_rows}\uac74</div></div>
            <div class="status-tile"><div class="status-label">\ubd88\ub7ec\uc628 \ud559\uc0ac\uc77c\uc815</div><div class="status-value">{schedule_rows}\uac74</div></div>
            <div class="status-tile"><div class="status-label">\ud604\uc7ac \ubaa8\ub4dc</div><div class="status-value">{mode_label_text}</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

def render_horizontal_input_panel() -> None:
    st.markdown(
        """
        <div class="input-strip">
            <div class="input-strip-title">\uc785\ub825 \ud56d\ubaa9</div>
            <div class="input-strip-desc">\ud559\uad50, \uae30\uac04, \ucc38\uc5ec \ubc18, \uc5f0\uc18d \uad50\uc2dc, \uc2e4\ud5d8 \uc124\uba85\ub9cc \ub123\uc73c\uba74 \ubc14\ub85c \ubd84\uc11d\ud560 \uc218 \uc788\uc2b5\ub2c8\ub2e4.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

def render_developer_info() -> None:
    st.markdown(
        """
        <div class="soft-box" style="margin-top: 1.4rem;">
            <div class="panel-title">About</div>
            <div class="panel-desc">다있음 에어랩</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

def render_schedule_matrix(common_leave_periods: Dict[date, List[Dict[str, Any]]]) -> None:
    st.markdown(
        """
        <div class="panel-title">이석 가능 시간표</div>
        <div class="panel-desc">날짜 × 교시 기준으로 공통 이석 가능 여부를 확인할 수 있습니다.</div>
        """,
        unsafe_allow_html=True,
    )
    if not common_leave_periods:
        st.info("분석을 실행하면 날짜별 이석 가능 시간표가 여기에 표시됩니다.")
        return

    dates = list(common_leave_periods.keys())
    header = "".join(
        f"<th>{current.strftime('%m/%d')}<br><span style='font-size:0.72rem'>{WEEKDAY_KO[current.weekday()]}요일</span></th>"
        for current in dates
    )
    rows_html = []
    status_map = {
        "available": ("available", "가능"),
        "conditional": ("conditional", "조건부"),
        "blocked": ("blocked", "불가"),
    }
    for period in DASHBOARD_PERIODS:
        cells = []
        for current in dates:
            entry = next((item for item in common_leave_periods[current] if item["period"] == period), None)
            status_class, label = status_map.get(entry["status"], ("blocked", "불가")) if entry else ("blocked", "불가")
            cells.append(
                f"""
                <td class="{status_class}">
                    <div class="cell-main">{label}</div>
                </td>
                """
            )
        rows_html.append(f"<tr><th>{PERIOD_LABELS[period]}</th>{''.join(cells)}</tr>")

    st.markdown(
        f"""
        <div class="matrix-wrap">
            <table class="matrix">
                <thead><tr><th>교시</th>{header}</tr></thead>
                <tbody>{''.join(rows_html)}</tbody>
            </table>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_top_recommendation_panel(candidates: pd.DataFrame) -> None:
    st.markdown(
        """
        <div class="panel-title">\uac00\uc7a5 \uc798 \ub9de\ub294 \ucd94\ucc9c</div>
        <div class="panel-desc">\uc810\uc218\uac00 \uac00\uc7a5 \ub192\uc740 \uc2dc\uac04\uacfc \uc2e4\ud5d8\uc2e4\uc744 \uba3c\uc800 \ubcf4\uc5ec\uc90d\ub2c8\ub2e4.</div>
        """,
        unsafe_allow_html=True,
    )
    if candidates.empty:
        st.info("\ubd84\uc11d\uc744 \uc2e4\ud589\ud558\uba74 \uac00\uc7a5 \uc798 \ub9de\ub294 \ucd94\ucc9c \uacb0\uacfc\uac00 \uc5ec\uae30\uc5d0 \ud45c\uc2dc\ub429\ub2c8\ub2e4.")
        return

    row = candidates.iloc[0]
    chips = [
        f"final_score {row['final_score']}",
        f"\uc2dc\uac04\ud45c {row['timetable_score']}",
        f"\uc5f0\uc18d \uc2dc\uac04 {row['continuity_score']}",
        f"\uc7a5\ube44 {row['lab_equipment_score']}",
        f"\uc548\uc804 {row['safety_score']}",
        f"\ud559\uc0ac\uc77c\uc815 {row['schedule_score']}",
        f"\ud328\ub110\ud2f0 {row['time_penalty']}",
    ]
    chip_html = "".join(f'<span class="score-chip">{chip}</span>' for chip in chips)
    match_tags = "".join(f'<span class="inline-tag">{item.strip()}</span>' for item in str(row["matched_equipment"]).split(",") if item.strip() and item.strip() != "-")
    missing_tags = "".join(f'<span class="inline-tag">{item.strip()}</span>' for item in str(row["missing_equipment"]).split(",") if item.strip() and item.strip() != "-")
    ppe_tags = "".join(f'<span class="inline-tag">{item.strip()}</span>' for item in str(row["ppe"]).split(",") if item.strip())
    waste_tags = "".join(f'<span class="inline-tag">{item.strip()}</span>' for item in str(row["waste"]).split(",") if item.strip())
    st.markdown(
        f"""
        <div class="result-panel">
            <div class="result-head">
                <div class="eyebrow">Top Pick</div>
                <div class="headline">{row['date']} ({row['weekday']}) {row['period_block']}</div>
                <div class="meta">{row['lab_name']} / {row['category']} / {row['time_block']}</div>
            </div>
            <div class="score-row">{chip_html}</div>
            <div class="detail-block"><div class="detail-label">\uc2dc\uac04\ud45c \uadfc\uac70</div><div class="detail-value">{row['timetable_basis']}</div></div>
            <div class="detail-block"><div class="detail-label">\ud559\uc0ac\uc77c\uc815 \uadfc\uac70</div><div class="detail-value">{row['schedule_basis']} (\uc774\ubca4\ud2b8: {row['schedule_events']})</div></div>
            <div class="detail-block"><div class="detail-label">\uc7a5\ube44 \uadfc\uac70</div><div class="detail-value">{row['lab_basis']}</div><div style="margin-top:0.45rem;">{match_tags or '<span class="inline-tag">\ucda9\uc871 \uc7a5\ube44 \uc5c6\uc74c</span>'}</div><div style="margin-top:0.25rem;">{missing_tags or '<span class="inline-tag">\ubd80\uc871 \uc7a5\ube44 \uc5c6\uc74c</span>'}</div></div>
            <div class="detail-block"><div class="detail-label">\uc548\uc804 \uadfc\uac70</div><div>{ppe_tags}</div><div style="margin-top:0.35rem;">{waste_tags}</div><div class="detail-value" style="margin-top:0.4rem;">{row['warnings']}</div></div>
            <div class="detail-block"><div class="detail-label">\uacf5\uacf5\ub370\uc774\ud130 \ubc18\uc601</div><div class="detail-value">{row['public_data_basis']}</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

def render_recommendation_table(candidates: pd.DataFrame) -> None:
    if candidates.empty:
        st.info("표시할 추가 후보가 없습니다.")
        return
    with st.expander("다른 후보 보기", expanded=False):
        cols = ["date", "weekday", "period_block", "lab_name", "final_score", "timetable_score", "schedule_score", "matched_equipment", "missing_equipment"]
        st.dataframe(candidates[cols], width="stretch")


def render_schedule_matrix(common_leave_periods: Dict[date, List[Dict[str, Any]]]) -> None:
    st.markdown(
        """
        <div class="panel-title">이석 가능 시간표</div>
        <div class="panel-desc">날짜와 교시 기준으로 공통 이석 가능 여부만 표로 보여줍니다.</div>
        """,
        unsafe_allow_html=True,
    )
    if not common_leave_periods:
        st.info("분석을 실행하면 날짜별 이석 가능 시간표가 여기에 표시됩니다.")
        return

    dates = list(common_leave_periods.keys())
    label_map = {"available": "가능", "conditional": "조건부", "blocked": "불가"}
    style_map = {
        "가능": "background-color: rgba(20, 184, 166, 0.18); color: #0f766e; font-weight: 700; text-align: center;",
        "조건부": "background-color: rgba(245, 158, 11, 0.18); color: #b45309; font-weight: 700; text-align: center;",
        "불가": "background-color: rgba(239, 68, 68, 0.12); color: #b91c1c; font-weight: 700; text-align: center;",
    }

    matrix_rows: Dict[str, List[str]] = {}
    for period in DASHBOARD_PERIODS:
        row_values: List[str] = []
        for current in dates:
            day_entries = common_leave_periods.get(current, [])
            entry = next((item for item in day_entries if item["period"] == period), None)
            status = entry["status"] if entry else "blocked"
            row_values.append(label_map.get(status, "불가"))
        matrix_rows[PERIOD_LABELS.get(period, str(period))] = row_values

    matrix_df = pd.DataFrame(
        matrix_rows,
        index=[f"{current.strftime('%m/%d')} {WEEKDAY_KO[current.weekday()]}" for current in dates],
    ).T
    matrix_df.index.name = "교시"

    def apply_style(value: Any) -> str:
        return style_map.get(str(value), "text-align: center;")

    st.table(matrix_df.style.map(apply_style).set_properties(**{"text-align": "center"}))


def render_schedule_matrix(common_leave_periods: Dict[date, List[Dict[str, Any]]]) -> None:
    st.markdown(
        """
        <div class="panel-title">이석 가능 시간표</div>
        <div class="panel-desc">날짜별로 어느 교시가 바로 실험 가능한지, 조건부인지, 불가인지 한눈에 확인할 수 있습니다.</div>
        """,
        unsafe_allow_html=True,
    )
    if not common_leave_periods:
        st.info("분석을 실행하면 날짜별 이석 가능 시간표가 여기에 표시됩니다.")
        return

    dates = list(common_leave_periods.keys())
    label_map = {"available": "가능", "conditional": "조건부", "blocked": "불가"}
    style_map = {
        "가능": "background-color: rgba(20, 184, 166, 0.18); color: #0f766e; font-weight: 700; text-align: center;",
        "조건부": "background-color: rgba(245, 158, 11, 0.18); color: #b45309; font-weight: 700; text-align: center;",
        "불가": "background-color: rgba(239, 68, 68, 0.12); color: #b91c1c; font-weight: 700; text-align: center;",
    }

    summary_cols = st.columns(min(len(dates), 5) or 1, gap="small")
    for idx, current in enumerate(dates[:5]):
        day_entries = common_leave_periods.get(current, [])
        available_count = sum(1 for item in day_entries if item["period"] in DASHBOARD_PERIODS and item["status"] == "available")
        conditional_count = sum(1 for item in day_entries if item["period"] in DASHBOARD_PERIODS and item["status"] == "conditional")
        blocked_count = sum(1 for item in day_entries if item["period"] in DASHBOARD_PERIODS and item["status"] == "blocked")
        with summary_cols[idx]:
            st.metric(
                f"{current.strftime('%m/%d')} {WEEKDAY_KO[current.weekday()]}",
                f"가능 {available_count}칸",
                f"조건부 {conditional_count} / 불가 {blocked_count}",
            )

    st.caption("범례: 가능은 바로 추천 가능한 시간, 조건부는 창체·자율·동아리 등이 포함된 시간, 불가는 수업 충돌 또는 운영 규칙상 제외된 시간입니다.")

    matrix_rows: Dict[str, List[str]] = {}
    for period in DASHBOARD_PERIODS:
        row_values: List[str] = []
        for current in dates:
            day_entries = common_leave_periods.get(current, [])
            entry = next((item for item in day_entries if item["period"] == period), None)
            status = entry["status"] if entry else "blocked"
            row_values.append(label_map.get(status, "불가"))
        matrix_rows[PERIOD_LABELS.get(period, str(period))] = row_values

    matrix_df = pd.DataFrame(
        matrix_rows,
        index=[f"{current.strftime('%m/%d')} {WEEKDAY_KO[current.weekday()]}" for current in dates],
    ).T
    matrix_df.index.name = "교시"

    def apply_style(value: Any) -> str:
        return style_map.get(str(value), "text-align: center;")

    st.table(matrix_df.style.map(apply_style).set_properties(**{"text-align": "center"}))

    detail_options = {f"{current.strftime('%m/%d')} {WEEKDAY_KO[current.weekday()]}": current for current in dates}
    selected_label = st.selectbox("날짜별 분석 근거 보기", list(detail_options.keys()), key="schedule_detail_date")
    selected_date = detail_options[selected_label]
    detail_entries = [item for item in common_leave_periods.get(selected_date, []) if item["period"] in DASHBOARD_PERIODS]

    st.markdown("#### 선택한 날짜 상세")
    for item in detail_entries:
        icon = {"available": "🟢", "conditional": "🟡", "blocked": "🔴"}.get(item["status"], "⚪")
        status_label = label_map.get(item["status"], "불가")
        with st.expander(f"{icon} {item['period_label']} - {status_label}", expanded=item["status"] != "blocked"):
            st.write(item["basis"])



def is_astronomy_observation_experiment(requirements: Dict[str, Any], experiment_desc: str = "") -> bool:
    astronomy_keywords = ["천문", "천체", "관측", "망원경", "별", "행성", "성운", "은하"]
    joined_values = " ".join(
        [
            str(requirements.get("field", "")),
            " ".join(map(str, requirements.get("required_equipment", []))),
            " ".join(map(str, requirements.get("matched_keywords", []))),
            str(experiment_desc or ""),
        ]
    ).lower()
    return any(keyword in joined_values for keyword in astronomy_keywords)


def get_dashboard_periods_for_requirements(requirements: Dict[str, Any], experiment_desc: str = "") -> List[int]:
    if is_astronomy_observation_experiment(requirements, experiment_desc):
        return [8, 9, 10, 11, 12, 13]
    return DASHBOARD_PERIODS


def evaluate_astronomy_observation_timing(block: Dict[str, Any], current_date: date) -> Dict[str, Any]:
    periods = sorted(block["periods"])
    month = current_date.month
    is_summer = month in {5, 6, 7, 8}
    latest_period = max(periods)
    earliest_period = min(periods)

    if is_summer and latest_period < 11:
        return {
            "excluded": True,
            "bonus": 0,
            "penalty_adjustment": 0,
            "basis": "하절기 천체 관측은 일몰 이후 시간이 더 필요해 야간 2교시 이후가 포함된 블록만 추천합니다.",
        }
    if not is_summer and latest_period < 10:
        return {
            "excluded": True,
            "bonus": 0,
            "penalty_adjustment": 0,
            "basis": "천체 관측은 일몰 이후 확보가 필요해 야간 교시가 포함된 블록만 추천합니다.",
        }

    bonus = 0
    reasons: List[str] = []

    if 12 in periods:
        bonus += 12
        reasons.append("야간 3교시 포함")
    if 13 in periods:
        bonus += 16
        reasons.append("야간 4교시 포함")
    if earliest_period >= 11:
        bonus += 10
        reasons.append("완전 야간 관측 블록")
    elif earliest_period >= 10:
        bonus += 4
        reasons.append("일몰 이후 관측 시작")

    if len(periods) >= 2 and all(period >= 11 for period in periods):
        bonus += 8
        reasons.append("연속 암시간 관측 확보")

    return {
        "excluded": False,
        "bonus": bonus,
        "penalty_adjustment": -8,
        "basis": ", ".join(reasons) if reasons else "천문 관측 시간 가산점 없음",
    }


def build_structured_experiment_hint(
    summary: str,
    chemicals: List[str],
    equipment_items: List[str],
    waste_items: List[str],
    safety_notes: List[str],
) -> str:
    chemicals = [item for item in chemicals if item != "해당사항 없음"]
    equipment_items = [item for item in equipment_items if item != "해당사항 없음"]
    waste_items = [item for item in waste_items if item != "해당사항 없음"]
    safety_notes = [item for item in safety_notes if item != "해당사항 없음"]
    parts: List[str] = []
    if summary.strip():
        parts.append(summary.strip())
    if chemicals:
        parts.append(f"주요 시약: {', '.join(chemicals)}")
    if equipment_items:
        parts.append(f"필요 장비: {', '.join(equipment_items)}")
    if waste_items:
        parts.append(f"폐기물/폐액: {', '.join(waste_items)}")
    if safety_notes:
        parts.append(f"안전 메모: {', '.join(safety_notes)}")
    return ". ".join(parts).strip()


def calculate_common_leave_periods(
    timetables: List[pd.DataFrame],
    start: date,
    end: date,
    excluded_periods: set[int] | None = None,
) -> Tuple[Dict[date, List[Dict[str, Any]]], pd.DataFrame, Dict[int, Dict[date, Dict[int, Dict[str, str]]]]]:
    merged = pd.concat(timetables, ignore_index=True) if timetables else pd.DataFrame(columns=["date", "period", "subject", "CLASS_NM"])
    busy_by_class = get_busy_periods_by_class(merged)
    class_numbers = sorted(busy_by_class.keys()) if busy_by_class else []
    blocked_periods = EXCLUDED_PERIODS if excluded_periods is None else excluded_periods

    common_leave_periods: Dict[date, List[Dict[str, Any]]] = {}
    rows: List[Dict[str, Any]] = []

    for ts in pd.date_range(start, end, freq="D"):
        current_date = ts.date()
        entries: List[Dict[str, Any]] = []
        for period in range(1, 14):
            per_class_status: Dict[int, Dict[str, str]] = {}
            overall_status = "available"
            blocked_reasons: List[str] = []
            for class_num in class_numbers:
                info = busy_by_class.get(class_num, {}).get(current_date, {}).get(period, {})
                subject = info.get("subject", "수업 없음")
                status = info.get("status", "leave_available")
                label_map = {"leave_available": "이석 가능", "conditional": "조건부 가능", "blocked": "이석 불가"}
                per_class_status[class_num] = {
                    "subject": subject,
                    "status": status,
                    "status_label": label_map[status],
                }
                if status == "blocked":
                    overall_status = "blocked"
                    blocked_reasons.append(f"{class_num}반 {subject}")
                elif status == "conditional" and overall_status != "blocked":
                    overall_status = "conditional"

            if period in blocked_periods:
                overall_status = "blocked"
                blocked_reasons.append("운영 규칙상 제외된 교시입니다.")

            if current_date.weekday() >= 5:
                overall_status = "blocked"
                blocked_reasons = ["주말은 현재 이석 불가로 설정되어 있습니다."]

            if not class_numbers:
                overall_status = "available"
                if current_date.weekday() >= 5:
                    overall_status = "blocked"
                    blocked_reasons = ["주말은 현재 이석 불가로 설정되어 있습니다."]

            if overall_status == "available":
                basis = (
                    f"{', '.join(f'{num}반' for num in class_numbers)} 모두 해당 교시에 일반 수업이 없어 공통 이석 가능 시간으로 판단했습니다."
                    if class_numbers
                    else "참여 반 정보가 없어 공통 이석 가능 후보로만 표시합니다."
                )
            elif overall_status == "conditional":
                basis = f"{', '.join(f'{num}반' for num in class_numbers)} 중 창체/자율/동아리 교시가 포함되어 조건부 가능 시간으로 판단했습니다."
            else:
                basis = " / ".join(blocked_reasons) if blocked_reasons else "운영 규칙상 제외되었습니다."

            entry = {
                "date": current_date,
                "weekday": WEEKDAY_KO[current_date.weekday()],
                "period": period,
                "period_label": PERIOD_LABELS[period],
                "status": overall_status,
                "basis": basis,
                "class_details": per_class_status,
            }
            entries.append(entry)
            rows.append(
                {
                    "date": current_date,
                    "weekday": WEEKDAY_KO[current_date.weekday()],
                    "period": PERIOD_LABELS[period],
                    "status": overall_status,
                    "basis": basis,
                    "class_detail": build_timetable_basis_for_period(per_class_status) if per_class_status else "데이터 없음",
                }
            )
        common_leave_periods[current_date] = entries

    return common_leave_periods, pd.DataFrame(rows), busy_by_class


def generate_available_blocks(
    common_leave_periods: Dict[date, List[Dict[str, Any]]],
    duration_periods: int,
    scorable_periods: List[int] | None = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    blocks: List[Dict[str, Any]] = []
    excluded: List[Dict[str, Any]] = []
    usable_periods = SCORABLE_PERIODS if scorable_periods is None else scorable_periods

    for current_date, entries in common_leave_periods.items():
        allowed_entries = [entry for entry in entries if entry["status"] in {"available", "conditional"}]
        periods = [entry["period"] for entry in allowed_entries]
        entry_map = {entry["period"]: entry for entry in allowed_entries}

        for start_period in usable_periods:
            block = list(range(start_period, start_period + duration_periods))
            if any(period not in usable_periods for period in block):
                excluded.append({"date": current_date, "block": block, "reason": "운영 가능 교시 범위를 초과했습니다."})
                continue
            if not set(block).issubset(periods):
                missing = [PERIOD_LABELS[p] for p in block if p not in periods]
                excluded.append({"date": current_date, "block": block, "reason": f"공통 이석 가능 교시가 부족합니다: {', '.join(missing)}"})
                continue

            block_entries = [entry_map[period] for period in block]
            block_status = "conditional" if any(entry["status"] == "conditional" for entry in block_entries) else "available"
            blocks.append(
                {
                    "date": current_date,
                    "weekday": WEEKDAY_KO[current_date.weekday()],
                    "periods": block,
                    "period_block": " ~ ".join(PERIOD_LABELS[p] for p in block),
                    "time_block": " / ".join(PERIOD_TIME_LABELS[p] for p in block),
                    "status": block_status,
                    "basis": " / ".join(dict.fromkeys(entry["basis"] for entry in block_entries)),
                    "class_details": block_entries,
                }
            )
    return blocks, excluded


def build_common_leave_matrix(common_leave_periods: Dict[date, List[Dict[str, Any]]]) -> pd.DataFrame:
    dates = sorted(common_leave_periods.keys())
    columns = [f"{current.strftime('%m/%d')} {WEEKDAY_KO[current.weekday()]}" for current in dates]
    dashboard_periods = st.session_state.get("result_bundle", {}).get("dashboard_periods", DASHBOARD_PERIODS)
    matrix_rows: Dict[str, List[str]] = {}
    for period in dashboard_periods:
        row_values: List[str] = []
        for current in dates:
            entry = next((item for item in common_leave_periods.get(current, []) if item["period"] == period), None)
            row_values.append(_status_chip_text(entry["status"]) if entry else "불가")
        matrix_rows[f"{PERIOD_LABELS.get(period, str(period))}\n{PERIOD_TIME_LABELS.get(period, '')}"] = row_values
    return pd.DataFrame(matrix_rows, index=columns).T


def render_schedule_matrix(common_leave_periods: Dict[date, List[Dict[str, Any]]]) -> None:
    st.markdown(
        """
        <div class="panel-title">이석 가능 시간표</div>
        <div class="panel-desc">날짜별로 어떤 교시가 바로 실험 가능한지, 조건부인지, 불가인지 한눈에 확인할 수 있습니다.</div>
        """,
        unsafe_allow_html=True,
    )
    if not common_leave_periods:
        st.info("분석을 실행하면 날짜별 이석 가능 시간표가 여기에 표시됩니다.")
        return

    bundle = st.session_state.get("result_bundle", {}) or {}
    dates = list(common_leave_periods.keys())
    dashboard_periods = bundle.get("dashboard_periods", DASHBOARD_PERIODS)
    label_map = {"available": "가능", "conditional": "조건부", "blocked": "불가"}
    style_map = {
        "가능": "background-color: rgba(20, 184, 166, 0.18); color: #0f766e; font-weight: 700; text-align: center;",
        "조건부": "background-color: rgba(245, 158, 11, 0.18); color: #b45309; font-weight: 700; text-align: center;",
        "불가": "background-color: rgba(239, 68, 68, 0.12); color: #b91c1c; font-weight: 700; text-align: center;",
    }

    summary_cols = st.columns(min(len(dates), 5) or 1, gap="small")
    for idx, current in enumerate(dates[:5]):
        day_entries = common_leave_periods.get(current, [])
        available_count = sum(1 for item in day_entries if item["period"] in dashboard_periods and item["status"] == "available")
        conditional_count = sum(1 for item in day_entries if item["period"] in dashboard_periods and item["status"] == "conditional")
        blocked_count = sum(1 for item in day_entries if item["period"] in dashboard_periods and item["status"] == "blocked")
        with summary_cols[idx]:
            st.metric(
                f"{current.strftime('%m/%d')} {WEEKDAY_KO[current.weekday()]}",
                f"가능 {available_count}칸",
                f"조건부 {conditional_count} / 불가 {blocked_count}",
            )

    if len(dashboard_periods) > len(DASHBOARD_PERIODS):
        st.caption("천문/관측 실험으로 판단되어 야간 3교시와 야간 4교시까지 시간표 분석 범위를 확장했습니다.")
    else:
        st.caption("범례: 가능은 바로 추천 가능한 시간, 조건부는 창체·자율·동아리 등이 포함된 시간, 불가는 수업 충돌 또는 운영 규칙상 제외된 시간입니다.")

    matrix_rows: Dict[str, List[str]] = {}
    for period in dashboard_periods:
        row_values: List[str] = []
        for current in dates:
            day_entries = common_leave_periods.get(current, [])
            entry = next((item for item in day_entries if item["period"] == period), None)
            status = entry["status"] if entry else "blocked"
            row_values.append(label_map.get(status, "불가"))
        matrix_rows[PERIOD_LABELS.get(period, str(period))] = row_values

    matrix_df = pd.DataFrame(
        matrix_rows,
        index=[f"{current.strftime('%m/%d')} {WEEKDAY_KO[current.weekday()]}" for current in dates],
    ).T
    matrix_df.index.name = "교시"

    def apply_style(value: Any) -> str:
        return style_map.get(str(value), "text-align: center;")

    st.table(matrix_df.style.map(apply_style).set_properties(**{"text-align": "center"}))

    detail_options = {f"{current.strftime('%m/%d')} {WEEKDAY_KO[current.weekday()]}": current for current in dates}
    selected_label = st.selectbox("날짜별 분석 근거 보기", list(detail_options.keys()), key="schedule_detail_date")
    selected_date = detail_options[selected_label]
    detail_entries = [item for item in common_leave_periods.get(selected_date, []) if item["period"] in dashboard_periods]

    st.markdown("#### 선택한 날짜 상세")
    for item in detail_entries:
        icon = {"available": "🟢", "conditional": "🟡", "blocked": "🔴"}.get(item["status"], "•")
        status_label = label_map.get(item["status"], "불가")
        with st.expander(f"{icon} {item['period_label']} - {status_label}", expanded=item["status"] != "blocked"):
            st.write(item["basis"])


def build_run_bundle(
    api_key: str,
    selected_school: Dict[str, Any],
    start: date,
    end: date,
    grade: int,
    class_numbers: List[int],
    duration_periods: int,
    avoid_late: bool,
    experiment_desc: str,
    custom_labs_df: pd.DataFrame | None = None,
) -> Dict[str, Any]:
    labs, missing_lab_columns = prepare_labs_df(custom_labs_df) if custom_labs_df is not None else load_labs()
    rules, missing_rule_columns = load_rules()
    if missing_lab_columns:
        return {"errors": [f"labs.csv에 필요한 컬럼이 없습니다: {', '.join(missing_lab_columns)}"]}
    if missing_rule_columns:
        return {"errors": [f"safety_rules.csv에 필요한 컬럼이 없습니다: {', '.join(missing_rule_columns)}"]}

    schedule_df, schedule_source = get_schedule(api_key, selected_school["ATPT_OFCDC_SC_CODE"], selected_school["SD_SCHUL_CODE"], start, end)

    timetables: List[pd.DataFrame] = []
    timetable_sources: List[str] = []
    for class_num in class_numbers:
        table_df, source = get_timetable(
            api_key,
            selected_school["ATPT_OFCDC_SC_CODE"],
            selected_school["SD_SCHUL_CODE"],
            start,
            end,
            grade,
            class_num,
        )
        table_df = table_df.copy()
        table_df["CLASS_NM"] = class_num
        timetables.append(table_df)
        timetable_sources.append(source)

    requirements = extract_experiment_requirements(experiment_desc, rules)
    dashboard_periods = get_dashboard_periods_for_requirements(requirements, experiment_desc)
    excluded_periods = {period for period in range(1, 14) if period not in dashboard_periods}
    scorable_periods = [period for period in range(1, 14) if period not in excluded_periods]
    mode_label_text = data_mode_label(schedule_source, timetable_sources)
    common_leave_periods, common_leave_df, busy_by_class = calculate_common_leave_periods(timetables, start, end, excluded_periods=excluded_periods)
    available_blocks, excluded_blocks = generate_available_blocks(common_leave_periods, duration_periods, scorable_periods=scorable_periods)
    candidates, excluded_candidates = generate_candidates(
        available_blocks,
        schedule_df,
        labs,
        requirements,
        duration_periods,
        avoid_late,
        mode_label_text,
        sum(len(frame) for frame in timetables),
        len(schedule_df),
    )
    excluded_df = (
        pd.concat([pd.DataFrame(excluded_blocks), excluded_candidates], ignore_index=True)
        if excluded_blocks or not excluded_candidates.empty
        else pd.DataFrame()
    )

    return {
        "labs": labs,
        "rules": rules,
        "requirements": requirements,
        "schedule_df": schedule_df,
        "schedule_source": schedule_source,
        "timetables": timetables,
        "timetable_sources": timetable_sources,
        "data_mode_label": mode_label_text,
        "common_leave_periods": common_leave_periods,
        "common_leave_df": common_leave_df,
        "busy_by_class": busy_by_class,
        "available_blocks": available_blocks,
        "excluded_df": excluded_df,
        "candidates": candidates,
        "class_numbers": class_numbers,
        "dashboard_periods": dashboard_periods,
    }
st.set_page_config(page_title="LabFlow-AI", page_icon="🧪", layout="wide")
build_dashboard_css()

api_key, key_source = load_neis_api_key()
is_demo = api_key == ""

if "school_df" not in st.session_state:
    st.session_state.school_df = pd.DataFrame([DEFAULT_SCHOOL])
if "selected_school" not in st.session_state:
    st.session_state.selected_school = DEFAULT_SCHOOL.copy()
if "result_bundle" not in st.session_state:
    st.session_state.result_bundle = None

if (
    st.session_state.selected_school.get("SCHUL_NM") == DEFAULT_SCHOOL["SCHUL_NM"]
    and st.session_state.selected_school.get("SD_SCHUL_CODE") != DEFAULT_SCHOOL["SD_SCHUL_CODE"]
):
    st.session_state.selected_school = DEFAULT_SCHOOL.copy()

if not st.session_state.school_df.empty and "SCHUL_NM" in st.session_state.school_df.columns and "SD_SCHUL_CODE" in st.session_state.school_df.columns:
    school_mask = st.session_state.school_df["SCHUL_NM"].astype(str) == DEFAULT_SCHOOL["SCHUL_NM"]
    if school_mask.any():
        st.session_state.school_df.loc[school_mask, "SD_SCHUL_CODE"] = DEFAULT_SCHOOL["SD_SCHUL_CODE"]
        if "ATPT_OFCDC_SC_CODE" in st.session_state.school_df.columns:
            st.session_state.school_df.loc[school_mask, "ATPT_OFCDC_SC_CODE"] = DEFAULT_SCHOOL["ATPT_OFCDC_SC_CODE"]
        if "ATPT_OFCDC_SC_NM" in st.session_state.school_df.columns:
            st.session_state.school_df.loc[school_mask, "ATPT_OFCDC_SC_NM"] = DEFAULT_SCHOOL["ATPT_OFCDC_SC_NM"]

selected_school = st.session_state.selected_school

render_hero()
render_horizontal_input_panel()

row1 = st.columns([1.2, 1.2, 0.8, 0.8, 0.6, 0.8], gap="medium")
with row1[0]:
    school_name = st.text_input("학교명", value=st.session_state.selected_school.get("SCHUL_NM", DEFAULT_SCHOOL["SCHUL_NM"]))
with row1[1]:
    school_df = st.session_state.school_df if not st.session_state.school_df.empty else pd.DataFrame([DEFAULT_SCHOOL])
    selected_index = st.selectbox(
        "사용할 학교",
        school_df.index.tolist(),
        format_func=lambda idx: f"{school_df.loc[idx, 'SCHUL_NM']} ({school_df.loc[idx, 'ATPT_OFCDC_SC_NM']})",
    )
    st.session_state.selected_school = school_df.loc[selected_index].to_dict()
    selected_school = st.session_state.selected_school
with row1[2]:
    start = st.date_input("시작일", value=date.today())
with row1[3]:
    end = st.date_input("종료일", value=date.today() + timedelta(days=7))
with row1[4]:
    grade = st.number_input("학년", min_value=1, max_value=3, value=3, step=1)
with row1[5]:
    st.markdown("<div style='height:1.8rem;'></div>", unsafe_allow_html=True)
    search_clicked = st.button("학교 검색", use_container_width=True)

if search_clicked:
    st.session_state.school_df = search_school(school_name, api_key)
    if not st.session_state.school_df.empty:
        st.session_state.selected_school = st.session_state.school_df.iloc[0].to_dict()
        selected_school = st.session_state.selected_school
        st.session_state.result_bundle = None
    st.rerun()

row2 = st.columns([0.9, 0.8, 0.9, 2.4, 0.8], gap="medium")
with row2[0]:
    class_text = st.text_input("참여 반", value="1,2", help="예: 1,2,3")
with row2[1]:
    duration_periods = st.slider("연속 교시", min_value=1, max_value=4, value=2)
with row2[2]:
    avoid_late = st.checkbox("늦은 시간 피하기", value=True)
with row2[3]:
    experiment_desc_input = st.text_area(
        "실험 설명",
        value="구리 이온 흡착 실험. pH meter, 전자저울, 자석교반기, UV-vis 분광광도계가 필요하고 중금속 폐액 분리가 필요함.",
        height=96,
    )
with row2[4]:
    st.markdown("<div style='height:1.8rem;'></div>", unsafe_allow_html=True)
    run_btn = st.button("분석 실행", type="primary", use_container_width=True)

with st.expander("실험 설명 보조 템플릿", expanded=False):
    st.caption("자유롭게 적어도 되지만, 아래 항목을 함께 고르면 안전 근거와 장비 판단 정확도가 올라갑니다.")
    helper_col1, helper_col2 = st.columns(2, gap="large")
    with helper_col1:
        template_summary = st.text_input(
            "한 줄 요약",
            value="",
            placeholder="예: 구리 이온 흡착 실험으로 수용액 pH에 따른 제거 효율 비교",
        )
        template_chemicals = st.multiselect(
            "주요 시약/물질",
            [
                "해당사항 없음",
                "염산",
                "황산",
                "질산",
                "수산화나트륨",
                "아세톤",
                "에탄올",
                "메탄올",
                "구리",
                "니켈",
                "철",
                "납",
                "질산은",
                "알지네이트",
                "활성탄",
                "중금속",
                "CO2",
                "단백질",
                "효소",
                "대장균",
            ],
            default=[],
        )
        template_equipment = st.multiselect(
            "필요 장비",
            [
                "해당사항 없음",
                "pH meter",
                "전자저울",
                "자석교반기",
                "UV-vis 분광광도계",
                "PCR",
                "전기영동",
                "마이크로피펫",
                "원심분리기",
                "멸균기",
                "열화상 카메라",
                "온도 센서",
                "망원경",
                "편광현미경",
                "후드",
            ],
            default=[],
        )
    with helper_col2:
        template_waste = st.multiselect(
            "예상 폐기물/폐액",
            [
                "해당사항 없음",
                "중금속 폐액",
                "산성 폐액",
                "염기성 폐액",
                "유기용매 폐액",
                "생명과학 실험 폐기물",
                "시료별 분리 폐기",
            ],
            default=[],
        )
        template_safety = st.multiselect(
            "안전 메모",
            [
                "해당사항 없음",
                "후드 필요 가능성",
                "보안경 필요",
                "장갑 필요",
                "실험복 필요",
                "화기 주의",
                "분말 흡입 주의",
                "압력 주의",
                "멸균 필요",
                "생물안전 주의",
            ],
            default=[],
        )
        template_preview = build_structured_experiment_hint(
            template_summary,
            template_chemicals,
            template_equipment,
            template_waste,
            template_safety,
        )
        if template_preview:
            st.caption("보강될 설명 미리보기")
            st.info(template_preview)

experiment_desc = experiment_desc_input.strip()
template_desc = build_structured_experiment_hint(
    template_summary,
    template_chemicals,
    template_equipment,
    template_waste,
    template_safety,
)
if template_desc:
    experiment_desc = f"{experiment_desc}. {template_desc}" if experiment_desc else template_desc

row3 = st.columns([1.5, 1.2], gap="medium")
with row3[0]:
    uploaded_labs_file = st.file_uploader(
        "학교별 장비 목록 CSV 업로드",
        type=["csv"],
        help="업로드한 CSV가 있으면 기본 labs.csv 대신 이 파일을 추천 계산에 사용합니다.",
    )
with row3[1]:
    template_csv = (BASE_DIR / "data" / "labs.csv").read_bytes()
    st.download_button(
        "장비 목록 템플릿 다운로드",
        data=template_csv,
        file_name="labs_template.csv",
        mime="text/csv",
        use_container_width=True,
    )

custom_labs_df = None
custom_labs_missing_columns: List[str] = []
if uploaded_labs_file is not None:
    try:
        uploaded_df = read_uploaded_csv_korean_safe(uploaded_labs_file)
        custom_labs_df, custom_labs_missing_columns = prepare_labs_df(uploaded_df)
        if custom_labs_missing_columns:
            st.error(f"업로드한 장비 목록 CSV에 필요한 컬럼이 없습니다: {', '.join(custom_labs_missing_columns)}")
        else:
            st.success(f"업로드한 장비 목록 {len(custom_labs_df)}개 실험실을 추천 계산에 사용합니다.")
    except Exception as exc:
        st.error(f"장비 목록 CSV를 읽는 중 오류가 발생했습니다: {exc}")
else:
    st.info("현재는 기본 실험실 데이터(labs.csv)로 추천합니다. 다른 학교는 학교별 장비 목록 CSV를 업로드하는 것을 권장합니다.")

class_numbers, invalid_tokens = parse_class_numbers(class_text)
mode_preview = "데모 데이터로 실행 중" if is_demo else "나이스 공공데이터 연결됨"

validation_messages = []
if not class_text.strip():
    validation_messages.append(("warning", "참여 반 번호가 비어 있습니다. 예: 1,2"))
if invalid_tokens:
    validation_messages.append(("warning", f"숫자가 아닌 참여 반 입력이 제외되었습니다: {', '.join(invalid_tokens)}"))
if start > end:
    validation_messages.append(("error", "시작일이 종료일보다 늦습니다."))
if not experiment_desc.strip():
    validation_messages.append(("warning", "실험 설명이 비어 있습니다."))

if uploaded_labs_file is not None and custom_labs_missing_columns:
    validation_messages.append(("error", f"업로드한 장비 목록 CSV 형식이 올바르지 않습니다: {', '.join(custom_labs_missing_columns)}"))

for level, message in validation_messages:
    getattr(st, level)(message)

if run_btn and not any(level == "error" for level, _ in validation_messages):
    if not class_numbers:
        st.warning("유효한 참여 반 번호가 없어 계산을 진행할 수 없습니다.")
    elif not experiment_desc.strip():
        st.warning("실험 설명을 입력해 주세요.")
    else:
        st.session_state.result_bundle = build_run_bundle(
            api_key,
            selected_school,
            start,
            end,
            int(grade),
            class_numbers,
            duration_periods,
            avoid_late,
            experiment_desc,
            custom_labs_df,
        )

bundle = st.session_state.result_bundle
render_status_bar(selected_school, bundle, mode_preview)

tabs = st.tabs(["이석 가능 시간표", "추천 상세", "공공데이터 근거", "계산 과정"])

with tabs[0]:
    center_col, right_col = st.columns([1.6, 1.0], gap="large")
    with center_col:
        if bundle and bundle.get("errors"):
            for error in bundle["errors"]:
                st.error(error)
        else:
            render_schedule_matrix(bundle["common_leave_periods"] if bundle else {})
    with right_col:
        if bundle and not bundle.get("errors"):
            render_top_recommendation_panel(bundle["candidates"])
        else:
            render_top_recommendation_panel(pd.DataFrame())

with tabs[1]:
    st.markdown(
        """
        <div class="soft-box">
            최우선 추천 결과는 분석 리포트처럼 크게 보여주고, 나머지 후보는 접어서 비교할 수 있게 정리했습니다.
        </div>
        """,
        unsafe_allow_html=True,
    )
    if bundle and bundle.get("errors"):
        for error in bundle["errors"]:
            st.error(error)
    elif bundle and not bundle["candidates"].empty:
        detail_left, detail_right = st.columns([1.1, 1.0], gap="large")
        with detail_left:
            render_top_recommendation_panel(bundle["candidates"])
        with detail_right:
            st.markdown("### 후보 비교")
            render_recommendation_table(bundle["candidates"].iloc[1:] if len(bundle["candidates"]) > 1 else pd.DataFrame())
            with st.expander("전체 후보 CSV 다운로드", expanded=False):
                csv = bundle["candidates"].to_csv(index=False).encode("utf-8-sig")
                st.download_button("추천 결과 CSV 다운로드", data=csv, file_name="labflow_recommendations.csv", mime="text/csv")
    else:
        st.info("분석을 실행하면 추천 상세가 여기에 표시됩니다.")

with tabs[2]:
    if bundle and bundle.get("errors"):
        for error in bundle["errors"]:
            st.error(error)
    elif bundle:
        render_public_data_tab(bundle, selected_school)
    else:
        st.info("분석을 실행하면 공공데이터 근거가 여기에 표시됩니다.")

with tabs[3]:
    if bundle and bundle.get("errors"):
        for error in bundle["errors"]:
            st.error(error)
    elif bundle:
        render_calculation_expander(bundle)
    else:
        st.info("분석을 실행하면 계산 과정이 여기에 표시됩니다.")

render_developer_info()
