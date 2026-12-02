"""產生星語每日運勢 JSON。

--dry-run 只使用 Skyfield 與範例句子。
不加 --dry-run 時，用千問 qwen4-max 的 Reasoning mode 撰寫文字。
分數、幸運色與星曆仍由程式決定。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import jsonschema
from skyfield.api import load
from skyfield.framelib import ecliptic_frame

JETSON_ROOT = Path("/home/wbensonw/WORK/daily_horoscope")
SCRIPT_DIR = Path(__file__).resolve().parent


def resolve_root() -> Path:
    """腳本放在 jetson/ 時，專案根目錄是上一層。

    Jetson 上腳本直接放在 /home/wbensonw/WORK/daily_horoscope，
    執行 python generate_astrology.py 時，根目錄就是該資料夾。
    """
    override = os.environ.get("HOROSCOPE_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    if SCRIPT_DIR.name == "jetson":
        return SCRIPT_DIR.parent
    if SCRIPT_DIR == JETSON_ROOT or JETSON_ROOT.is_dir():
        return JETSON_ROOT
    return SCRIPT_DIR


ROOT = resolve_root()
SCHEMA_PATH = ROOT / "data" / "schema" / "daily_horoscope.schema.json"
OUTPUT_PATHS = (
    ROOT / "data" / "daily_horoscope.json",
    ROOT / "assets" / "sample" / "daily_horoscope.json",
)
EPHEMERIS_DIR = (
    SCRIPT_DIR / "skyfield-data" if SCRIPT_DIR.name == "jetson" else ROOT / "skyfield-data"
)


def prepare_runtime() -> None:
    """切到執行目錄，並沿用已經下載的 de421.bsp。"""
    os.chdir(ROOT)
    EPHEMERIS_DIR.mkdir(parents=True, exist_ok=True)
    stored = EPHEMERIS_DIR / "de421.bsp"
    misplaced = (
        ROOT / "de421.bsp",
        SCRIPT_DIR / "de421.bsp",
        ROOT.parent / "jetson" / "skyfield-data" / "de421.bsp",
        ROOT.parent / "de421.bsp",
    )
    if not stored.exists():
        for candidate in misplaced:
            if candidate.is_file():
                stored.write_bytes(candidate.read_bytes())
                break
    load.directory = str(EPHEMERIS_DIR)

SIGNS = (
    {"id": "aries", "name": "白羊座", "dateRange": "3/21-4/19", "element": "fire"},
    {"id": "taurus", "name": "金牛座", "dateRange": "4/20-5/20", "element": "earth"},
    {"id": "gemini", "name": "雙子座", "dateRange": "5/21-6/21", "element": "air"},
    {"id": "cancer", "name": "巨蟹座", "dateRange": "6/22-7/22", "element": "water"},
    {"id": "leo", "name": "獅子座", "dateRange": "7/23-8/22", "element": "fire"},
    {"id": "virgo", "name": "處女座", "dateRange": "8/23-9/22", "element": "earth"},
    {"id": "libra", "name": "天秤座", "dateRange": "9/23-10/23", "element": "air"},
    {"id": "scorpio", "name": "天蠍座", "dateRange": "10/24-11/22", "element": "water"},
    {"id": "sagittarius", "name": "射手座", "dateRange": "11/23-12/21", "element": "fire"},
    {"id": "capricorn", "name": "摩羯座", "dateRange": "12/22-1/19", "element": "earth"},
    {"id": "aquarius", "name": "水瓶座", "dateRange": "1/20-2/18", "element": "air"},
    {"id": "pisces", "name": "雙魚座", "dateRange": "2/19-3/20", "element": "water"},
)

PALETTE = (
    {"name": "霧霾藍", "hex": "#8FA4B5"},
    {"name": "豆沙粉", "hex": "#C4A4A4"},
    {"name": "灰綠", "hex": "#A3B5A0"},
    {"name": "燕麥米", "hex": "#D9CBB8"},
    {"name": "灰紫", "hex": "#B7A8C4"},
    {"name": "霧玫瑰", "hex": "#D4B2B2"},
    {"name": "淺卡其", "hex": "#C2B49A"},
    {"name": "灰藍", "hex": "#9AABBE"},
    {"name": "奶油杏", "hex": "#E2CDB5"},
    {"name": "鼠尾草綠", "hex": "#9AAE9A"},
    {"name": "淡紫灰", "hex": "#C5B8C9"},
    {"name": "暖石灰", "hex": "#B7A99A"},
)

PHASES = (
    ("new", "新月"),
    ("waxing_crescent", "峨眉月"),
    ("first_quarter", "上弦月"),
    ("waxing_gibbous", "盈凸月"),
    ("full", "滿月"),
    ("waning_gibbous", "虧凸月"),
    ("last_quarter", "下弦月"),
    ("waning_crescent", "殘月"),
)

FRICTION = {"fire": "water", "water": "fire", "earth": "air", "air": "earth"}

HEALTH_HIGH_FORBIDDEN = ("生病", "就醫", "醫院", "受傷", "不適", "病痛")
HEALTH_LOW_FORBIDDEN = ("狀態極佳", "精力充沛", "非常健康", "身體極好")
LOVE_LOW_FORBIDDEN = ("感情大豐收", "桃花爆棚", "愛情大勝", "戀愛豐收")
SIMPLIFIED_MARKERS = "国这们时发对会来过还为爱气业财经东车门问电话开关点实现应该让进种样头无从历医疗钱买卖个仅"
QWEN_MODEL = "qwen4-max"
DEFAULT_BASE_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1"
MAX_RETRIES = 2


def stable_index(date_str: str, sign_index: int, salt: int, size: int) -> int:
    value = salt * 131 + sign_index * 17
    for char in date_str:
        value = (value * 33 + ord(char)) % 1_000_003
    return value % size


def score_for(date_str: str, sign_index: int, salt: int) -> int:
    return stable_index(date_str, sign_index, salt, 5) + 1


def sign_name(sign_id: str) -> str:
    for sign in SIGNS:
        if sign["id"] == sign_id:
            return sign["name"]
    raise KeyError(sign_id)


def local_noon(date_str: str, timezone_name: str) -> datetime:
    year, month, day = (int(part) for part in date_str.split("-"))
    zone = ZoneInfo(timezone_name)
    return datetime(year, month, day, 12, 0, 0, tzinfo=zone)


def moon_phase(angle: float) -> tuple[str, str]:
    index = int((angle % 360 + 22.5) // 45) % 8
    return PHASES[index]


def compute_sky(moment: datetime) -> dict:
    timescale = load.timescale()
    ephemeris = load("de421.bsp")
    earth = ephemeris["earth"]
    sun = ephemeris["sun"]
    moon = ephemeris["moon"]
    sky_time = timescale.from_datetime(moment.astimezone(ZoneInfo("UTC")))
    observer = earth.at(sky_time)
    sun_position = observer.observe(sun).apparent()
    moon_position = observer.observe(moon).apparent()
    _sun_lat, sun_lon, _sun_distance = sun_position.frame_latlon(ecliptic_frame)
    _moon_lat, moon_lon, _moon_distance = moon_position.frame_latlon(ecliptic_frame)
    sun_sign = SIGNS[int(sun_lon.degrees % 360 // 30)]["id"]
    moon_sign = SIGNS[int(moon_lon.degrees % 360 // 30)]["id"]
    phase_angle = (moon_lon.degrees - sun_lon.degrees) % 360
    phase_id, phase_name = moon_phase(phase_angle)
    illumination = round(float(moon_position.fraction_illuminated(sun)), 2)
    return {
        "sunSign": sun_sign,
        "moonSign": moon_sign,
        "moonPhase": phase_id,
        "moonPhaseName": phase_name,
        "moonIllumination": illumination,
    }


def choose_text(options: tuple[str, ...], date_str: str, sign_index: int, salt: int) -> str:
    return options[stable_index(date_str, sign_index, salt, len(options))]


def build_sign(sign: dict, sign_index: int, date_str: str, sky: dict) -> dict:
    overall = score_for(date_str, sign_index, 1)
    love = score_for(date_str, sign_index, 2)
    career = score_for(date_str, sign_index, 3)
    wealth = score_for(date_str, sign_index, 4)
    health = score_for(date_str, sign_index, 5)
    color = PALETTE[stable_index(date_str, sign_index, 6, len(PALETTE))]
    lucky_number = stable_index(date_str, sign_index, 7, 9) + 1
    sun = sign_name(sky["sunSign"])
    moon = sign_name(sky["moonSign"])
    phase = sky["moonPhaseName"]
    sky_line = f"今天太陽在{sun}、月亮在{moon}，月相是{phase}"

    if overall >= 4:
        closing = "把精神放在一件你早就想完成的小事，做完就很好。"
    elif overall <= 2:
        closing = "今天適合把事情縮小，先做十分鐘，再決定要不要繼續。"
    else:
        closing = "維持原來的步調就夠，完成眼前這一項再看下一項。"

    if love >= 4:
        love_text = choose_text(
            (
                "適合把感謝說出口，一小句真心話就很加分。",
                "今天容易感受到對方的好意，記得也溫柔地回應一下。",
            ),
            date_str,
            sign_index,
            11,
        )
    elif love <= 2:
        love_text = choose_text(
            (
                "感情上先聽對方把話說完，不必急著下結論。",
                "今天適合給彼此一點空間，一句溫柔的話就夠。",
            ),
            date_str,
            sign_index,
            11,
        )
    else:
        love_text = "感情維持穩定就好，一起吃頓簡單的飯也很足夠。"

    if career >= 4:
        career_text = choose_text(
            (
                "工作上適合把最重要的一件事先做完。",
                "你的想法今天容易被聽進去，先講結論再補原因。",
            ),
            date_str,
            sign_index,
            12,
        )
    elif career <= 2:
        career_text = choose_text(
            (
                "先完成手邊最小的那一件，不必一次改掉全部。",
                "會議裡先記下問題，下午再回覆會更清楚。",
            ),
            date_str,
            sign_index,
            12,
        )
    else:
        career_text = "按原本的清單往下做，完成兩件就很好。"

    if wealth >= 4:
        wealth_text = choose_text(
            (
                "金錢上適合核對一筆帳，把不清楚的數字寫下來。",
                "今天適合比較價格再決定，不急著加購。",
            ),
            date_str,
            sign_index,
            13,
        )
    elif wealth <= 2:
        wealth_text = choose_text(
            (
                "先不要臨時大額花費，把想買的東西放到明天再看。",
                "記下一筆今天的開銷，就已經幫未來的自己。",
            ),
            date_str,
            sign_index,
            13,
        )
    else:
        wealth_text = "維持原有預算就好，小額消費前先看一眼餘額。"

    if health >= 4:
        health_text = choose_text(
            (
                "今天身體感覺輕快，散步、喝水、準時休息就很夠。",
                "適合做一點伸展，讓肩膀放鬆。",
            ),
            date_str,
            sign_index,
            14,
        )
    elif health <= 2:
        health_text = choose_text(
            (
                "今天適合把步調放輕，早點休息，不要硬撐。",
                "事情可以拆小一點做，留時間給自己喘口氣。",
            ),
            date_str,
            sign_index,
            14,
        )
    else:
        health_text = "維持平常的作息就好，飯後走一走會更舒服。"

    do_pool = (
        "把今天最重要的一件事寫下來",
        "出門前挑一件接近幸運色的小物",
        "跟一位在意的人說一句謝謝",
        "飯後散步十分鐘",
        "先回覆一封拖著的訊息",
        "整理桌面的一個角落",
        "喝一杯溫水再開始工作",
        "睡前把明天的第一件事寫成一句話",
    )
    dont_pool = (
        "臨時答應一件你其實沒時間的事",
        "在疲倦時做重大決定",
        "把一句話放到群組裡公開比較",
        "為了趕進度略過一餐",
        "一邊走路一邊盯著螢幕",
        "把預算外的大額消費當成小小獎勵",
    )
    do_items = distinct_items(do_pool, date_str, sign_index, 21)
    dont_items = distinct_items(dont_pool, date_str, sign_index, 22)
    icebreaker = choose_text(
        (
            f"你可以這樣開口：今天月亮在{moon}，我突然想到一件想跟你說的小事。",
            f"你可以這樣開口：太陽走到{sun}了，你今天有沒有一件想慢慢做的事？",
        ),
        date_str,
        sign_index,
        23,
    )
    rivals = [item for item in SIGNS if item["element"] == FRICTION[sign["element"]]]
    cautions = []
    caution_lines = (
        "和{name}相處時，先講出各自的期待，節奏不同就先暫停一下。",
        "和{name}說話時，先確認彼此聽懂，再討論誰來做下一步。",
        "和{name}一起決定事情時，給彼此一個晚上再回覆。",
    )
    for offset, rival in enumerate(rivals[:3]):
        cautions.append(
            {
                "with": rival["id"],
                "note": caution_lines[offset].format(name=rival["name"]),
            }
        )

    return {
        "name": sign["name"],
        "dateRange": sign["dateRange"],
        "overall": overall,
        "love": love,
        "career": career,
        "wealth": wealth,
        "health": health,
        "luckyColor": {"name": color["name"], "hex": color["hex"]},
        "luckyNumber": lucky_number,
        "summary": f"{sky_line}。{closing}",
        "loveText": love_text,
        "careerText": career_text,
        "wealthText": wealth_text,
        "healthText": health_text,
        "do": do_items,
        "dont": dont_items,
        "icebreaker": icebreaker,
        "cautions": cautions,
    }


def distinct_items(pool: tuple[str, ...], date_str: str, sign_index: int, salt: int) -> list[str]:
    first = stable_index(date_str, sign_index, salt, len(pool))
    second = stable_index(date_str, sign_index, salt + 1, len(pool) - 1)
    if second >= first:
        second += 1
    return [pool[first], pool[second]]


def collect_text(sign_body: dict) -> str:
    chunks = [
        sign_body["summary"],
        sign_body["loveText"],
        sign_body["careerText"],
        sign_body["wealthText"],
        sign_body["healthText"],
        sign_body["icebreaker"],
        *sign_body["do"],
        *sign_body["dont"],
        *(item["note"] for item in sign_body["cautions"]),
    ]
    return "\n".join(chunks)


def load_local_env() -> None:
    for path in (ROOT / ".env", SCRIPT_DIR / ".env"):
        if not path.is_file():
            continue
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ[key.strip()] = value.strip().strip('"').strip("'")


def redact(message: str) -> str:
    secret = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if secret:
        message = message.replace(secret, "[已隱藏]")
    return message


def simplified_hits(text: str) -> list[str]:
    found = []
    for char in SIMPLIFIED_MARKERS:
        if char in text and char not in found:
            found.append(char)
    return found


def language_problems(signs: dict) -> list[str]:
    problems = []
    for sign_id, body in signs.items():
        text = collect_text(body)
        if body["health"] >= 4:
            hit = [word for word in HEALTH_HIGH_FORBIDDEN if word in text]
            if hit:
                problems.append(f"{sign_id} 健康高分卻出現：{'、'.join(hit)}")
        if body["health"] <= 2:
            hit = [word for word in HEALTH_LOW_FORBIDDEN if word in text]
            if hit:
                problems.append(f"{sign_id} 健康低分卻出現：{'、'.join(hit)}")
        if body["love"] <= 2:
            hit = [word for word in LOVE_LOW_FORBIDDEN if word in text]
            if hit:
                problems.append(f"{sign_id} 愛情低分卻出現：{'、'.join(hit)}")
        simplified = simplified_hits(text)
        if simplified:
            problems.append(f"{sign_id} 出現簡體字：{''.join(simplified)}")
    return problems


def assert_score_language(signs: dict) -> None:
    problems = language_problems(signs)
    if problems:
        raise ValueError("；".join(problems))


def extract_json(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?", "", cleaned, count=1, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型沒有回傳 JSON")
    return json.loads(cleaned[start : end + 1])


def qwen_client():
    load_local_env()
    api_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("找不到 DASHSCOPE_API_KEY。請在執行目錄的 .env 設定，不要把金鑰寫進程式。")
    base_url = os.environ.get("DASHSCOPE_BASE_URL", DEFAULT_BASE_URL).strip() or DEFAULT_BASE_URL
    from openai import OpenAI

    return OpenAI(api_key=api_key, base_url=base_url, timeout=600)


def message_content(completion) -> str:
    message = completion.choices[0].message
    content = getattr(message, "content", None) or ""
    if isinstance(content, list):
        texts = []
        for item in content:
            if isinstance(item, str):
                texts.append(item)
            elif isinstance(item, dict):
                texts.append(str(item.get("text", "")))
            else:
                texts.append(str(getattr(item, "text", "")))
        content = "".join(texts)
    return str(content)


def complete_qwen(client, messages: list[dict], use_json: bool, stream: bool) -> str:
    kwargs = {
        "model": QWEN_MODEL,
        "messages": messages,
        "extra_body": {"enable_thinking": True},
    }
    if use_json:
        kwargs["response_format"] = {"type": "json_object"}
    if not stream:
        return message_content(client.chat.completions.create(**kwargs))
    kwargs["stream"] = True
    parts = []
    for chunk in client.chat.completions.create(**kwargs):
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        piece = getattr(delta, "content", None)
        if piece:
            parts.append(piece)
    return "".join(parts)


def request_qwen(client, messages: list[dict]) -> str:
    last_error = None
    for use_json in (True, False):
        try:
            return complete_qwen(client, messages, use_json, stream=False)
        except Exception as error:
            last_error = error
            status = getattr(error, "status_code", None)
            if status in (401, 403):
                raise RuntimeError("千問拒絕金鑰或權限。請檢查 .env 的 DASHSCOPE_API_KEY 與 DASHSCOPE_BASE_URL。") from None
            message = str(error).lower()
            if "stream" in message:
                try:
                    return complete_qwen(client, messages, use_json, stream=True)
                except Exception as stream_error:
                    last_error = stream_error
                    status = getattr(stream_error, "status_code", None)
                    if status in (401, 403):
                        raise RuntimeError(
                            "千問拒絕金鑰或權限。請檢查 .env 的 DASHSCOPE_API_KEY 與 DASHSCOPE_BASE_URL。"
                        ) from None
                    message = str(stream_error).lower()
            if use_json and (
                "response_format" in message or "json_object" in message or "enable_thinking" in message or status == 400
            ):
                continue
            break
    raise RuntimeError(redact(str(last_error)))


def writing_rules() -> str:
    return (
        "你是星語的運勢作者。請先看每個星座已經定好的分數，再寫文字。"
        "健康大於或等於 4 時，不得出現生病、就醫、醫院、受傷、不適、病痛。"
        "健康小於或等於 2 時，不得寫成狀態極佳、精力充沛、非常健康或身體極好。"
        "愛情小於或等於 2 時，不得寫成感情大豐收、桃花爆棚、愛情大勝或戀愛豐收。"
        "全文使用繁體中文，語氣療癒，不作醫療或理財指示，也不羞辱任何星座。"
        "summary 必須寫出指定的太陽星座、月亮星座與月相名稱。"
        "do 與 dont 各 2 到 3 條。cautionNotes 必須正好 3 條，順序對應給定的相處星座。"
        "只輸出 JSON，不要輸出思考過程。"
    )


def copy_payload(sign_id: str, body: dict, sky: dict) -> dict:
    return {
        "id": sign_id,
        "name": body["name"],
        "overall": body["overall"],
        "love": body["love"],
        "career": body["career"],
        "wealth": body["wealth"],
        "health": body["health"],
        "sunSign": sign_name(sky["sunSign"]),
        "moonSign": sign_name(sky["moonSign"]),
        "moonPhaseName": sky["moonPhaseName"],
        "cautionWith": [sign_name(item["with"]) for item in body["cautions"]],
    }


def apply_copy(body: dict, copy: dict, sky: dict) -> None:
    name = body["name"]
    for key, minimum in (
        ("summary", 8),
        ("loveText", 8),
        ("careerText", 8),
        ("wealthText", 8),
        ("healthText", 8),
        ("icebreaker", 4),
    ):
        value = copy.get(key)
        if not isinstance(value, str) or len(value.strip()) < minimum:
            raise ValueError(f"{name} 的 {key} 太短或不是文字")
        body[key] = value.strip()
    for key in ("do", "dont"):
        items = copy.get(key)
        if not isinstance(items, list) or not 2 <= len(items) <= 3:
            raise ValueError(f"{name} 的 {key} 需要 2 到 3 條")
        cleaned = []
        for item in items:
            if not isinstance(item, str) or len(item.strip()) < 2:
                raise ValueError(f"{name} 的 {key} 有空白項目")
            cleaned.append(item.strip())
        body[key] = cleaned
    notes = copy.get("cautionNotes")
    if not isinstance(notes, list) or len(notes) != len(body["cautions"]):
        raise ValueError(f"{name} 的 cautionNotes 數量不對")
    for caution, note in zip(body["cautions"], notes):
        if not isinstance(note, str) or len(note.strip()) < 4:
            raise ValueError(f"{name} 的相處提示太短")
        caution["note"] = note.strip()
    summary = body["summary"]
    sun = sign_name(sky["sunSign"])
    moon = sign_name(sky["moonSign"])
    phase = sky["moonPhaseName"]
    if sun not in summary or moon not in summary or phase not in summary:
        raise ValueError(f"{name} 的 summary 沒有寫上太陽、月亮或月相")


def batch_messages(signs: dict, sky: dict, problems: list[str] | None = None) -> list[dict]:
    facts = [copy_payload(sign_id, body, sky) for sign_id, body in signs.items()]
    reminder = ""
    if problems:
        reminder = "上次的問題：" + "；".join(problems) + "\n請只輸出修正後的 JSON。\n"
    example = {
        "signs": {
            "aries": {
                "summary": "今天太陽在射手座、月亮在處女座，月相是下弦月。...",
                "loveText": "...",
                "careerText": "...",
                "wealthText": "...",
                "healthText": "...",
                "do": ["...", "..."],
                "dont": ["...", "..."],
                "icebreaker": "...",
                "cautionNotes": ["...", "...", "..."],
            }
        }
    }
    return [
        {"role": "system", "content": writing_rules() + "請輸出包含全部 12 個星座的 JSON。"},
        {
            "role": "user",
            "content": reminder
            + "請依照下列已定分數撰寫 JSON。\n"
            + json.dumps({"facts": facts, "shape": example}, ensure_ascii=False),
        },
    ]


def sign_messages(sign_id: str, body: dict, sky: dict, problems: list[str]) -> list[dict]:
    reminder = ""
    if problems:
        reminder = "上次的問題：" + "；".join(problems) + "。請改寫。"
    return [
        {"role": "system", "content": writing_rules() + "這次只輸出一個星座的 JSON 物件。"},
        {
            "role": "user",
            "content": reminder
            + "\n"
            + json.dumps(copy_payload(sign_id, body, sky), ensure_ascii=False),
        },
    ]


def validate_merged(signs: dict, sky: dict, date_str: str, timezone_name: str, moment) -> list[str]:
    problems = language_problems(signs)
    document = assemble_document(date_str, timezone_name, moment, sky, signs)
    try:
        schema = load_schema()
        jsonschema.validate(document, schema)
    except jsonschema.ValidationError as error:
        problems.append(f"schema：{error.message}")
    return problems


def fill_with_qwen(signs: dict, sky: dict, date_str: str, timezone_name: str, moment) -> None:
    client = qwen_client()
    print(f"正在以 {QWEN_MODEL} Reasoning mode 撰寫 12 星座...")
    pending = list(signs)
    last_problems: list[str] = []
    for attempt in range(MAX_RETRIES + 1):
        if attempt:
            print(f"整份運勢重試第 {attempt} 次")
        try:
            payload = extract_json(
                request_qwen(client, batch_messages(signs, sky, last_problems if attempt else None))
            )
            returned = payload.get("signs", payload)
            if not isinstance(returned, dict):
                raise ValueError("回傳的 signs 不是物件")
            for sign_id in list(pending):
                copy = returned.get(sign_id)
                if not isinstance(copy, dict):
                    continue
                apply_copy(signs[sign_id], copy, sky)
            last_problems = validate_merged(signs, sky, date_str, timezone_name, moment)
            pending = []
            for sign_id in signs:
                if sign_id not in returned or any(item.startswith(sign_id) for item in last_problems):
                    pending.append(sign_id)
            if not pending and not any(item.startswith("schema") for item in last_problems):
                return
            if any(item.startswith("schema") for item in last_problems) and not pending:
                pending = list(signs)
        except (ValueError, json.JSONDecodeError, RuntimeError) as error:
            last_problems = [redact(str(error))]
            pending = list(signs)
    print("整份 JSON 仍不完整，改為逐星座補寫。")
    still_bad = []
    for sign_id in pending:
        solved = False
        sign_problems = [item for item in last_problems if sign_id in item]
        for attempt in range(MAX_RETRIES + 1):
            if attempt:
                print(f"{signs[sign_id]['name']} 重試第 {attempt} 次")
            else:
                print(f"補寫{signs[sign_id]['name']}")
            try:
                copy = extract_json(
                    request_qwen(client, sign_messages(sign_id, signs[sign_id], sky, sign_problems))
                )
                if "signs" in copy and isinstance(copy["signs"], dict):
                    copy = copy["signs"].get(sign_id, copy)
                apply_copy(signs[sign_id], copy, sky)
                sign_problems = [
                    item for item in validate_merged(signs, sky, date_str, timezone_name, moment) if item.startswith(sign_id)
                ]
                if not sign_problems:
                    solved = True
                    break
            except (ValueError, json.JSONDecodeError, RuntimeError) as error:
                sign_problems = [redact(str(error))]
        if not solved:
            still_bad.extend(sign_problems or [f"{sign_id} 未能通過檢查"])
    if still_bad:
        raise ValueError("；".join(still_bad))
    remaining = validate_merged(signs, sky, date_str, timezone_name, moment)
    if remaining:
        raise ValueError("；".join(remaining))


def sky_summary(sky: dict) -> str:
    return (
        f"太陽在{sign_name(sky['sunSign'])}，"
        f"月亮在{sign_name(sky['moonSign'])}，"
        f"月相{sky['moonPhaseName']}。"
    )


def remember_recent(found: dict[str, str], date_str: object, summary: object) -> None:
    if not isinstance(date_str, str) or not isinstance(summary, str):
        return
    if len(date_str) != 10 or len(summary.strip()) < 4:
        return
    found.setdefault(date_str, summary.strip())


def previous_recent() -> dict[str, str]:
    found: dict[str, str] = {}
    daily_path = ROOT / "data" / "daily_horoscope.json"
    if daily_path.is_file():
        try:
            document = json.loads(daily_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            document = None
        if isinstance(document, dict):
            for item in document.get("recent", []):
                if isinstance(item, dict):
                    remember_recent(found, item.get("date"), item.get("summary"))
            sky = document.get("sky")
            if isinstance(sky, dict) and "sunSign" in sky:
                remember_recent(found, document.get("date"), sky_summary(sky))
    history_dir = ROOT / "data" / "history"
    if history_dir.is_dir():
        for path in history_dir.glob("*.json"):
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if not isinstance(document, dict):
                continue
            sky = document.get("sky")
            summary = sky_summary(sky) if isinstance(sky, dict) and "sunSign" in sky else None
            remember_recent(found, document.get("date") or path.stem, summary)
    return found


def build_recent(date_str: str, summary: str) -> list[dict]:
    found = previous_recent()
    found[date_str] = summary
    dates = sorted(found, reverse=True)
    if date_str not in dates[:7]:
        dates = [date_str, *[item for item in dates if item != date_str]]
    return [{"date": item, "summary": found[item]} for item in dates[:7]]


def assemble_document(date_str: str, timezone_name: str, moment, sky: dict, signs: dict) -> dict:
    return {
        "schemaVersion": 1,
        "date": date_str,
        "timezone": timezone_name,
        "generatedAt": moment.isoformat(),
        "sky": sky,
        "signs": signs,
        "recent": build_recent(date_str, sky_summary(sky)),
    }


def build_document(date_str: str, timezone_name: str, dry_run: bool) -> dict:
    moment = local_noon(date_str, timezone_name)
    sky = compute_sky(moment)
    signs = {}
    for index, sign in enumerate(SIGNS):
        signs[sign["id"]] = build_sign(sign, index, date_str, sky)
    if not dry_run:
        fill_with_qwen(signs, sky, date_str, timezone_name, moment)
    assert_score_language(signs)
    return assemble_document(date_str, timezone_name, moment, sky, signs)


def load_schema() -> dict:
    if not SCHEMA_PATH.is_file():
        raise FileNotFoundError(
            "找不到 schema："
            f"{SCHEMA_PATH}。"
            "請把 data/schema/daily_horoscope.schema.json 放在執行目錄 "
            f"{ROOT} 裡面。"
        )
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def write_documents(document: dict) -> None:
    schema = load_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(document, schema)
    payload = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    for path in OUTPUT_PATHS:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(payload, encoding="utf-8")
    history_path = ROOT / "data" / "history" / f"{document['date']}.json"
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(payload, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="產生星語每日運勢 JSON")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只使用 Skyfield 與範例句子，不呼叫千問",
    )
    parser.add_argument("--date", help="日期，格式 YYYY-MM-DD。省略時使用時區內的今天")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    prepare_runtime()
    load_local_env()
    timezone_name = os.environ.get("HOROSCOPE_TZ", "Asia/Hong_Kong")
    if args.date:
        date_str = args.date
    else:
        date_str = datetime.now(ZoneInfo(timezone_name)).date().isoformat()

    try:
        datetime.strptime(date_str, "%Y-%m-%d")
        document = build_document(date_str, timezone_name, dry_run=args.dry_run)
        write_documents(document)
    except (ValueError, jsonschema.ValidationError, OSError, RuntimeError) as error:
        print(f"產生失敗：{redact(str(error))}", file=sys.stderr)
        return 1

    sky = document["sky"]
    print(f"太陽星座：{sign_name(sky['sunSign'])}")
    print(f"月亮星座：{sign_name(sky['moonSign'])}")
    print(f"月相：{sky['moonPhaseName']}")
    print("schema 驗證成功")
    print(f"執行目錄：{ROOT}")
    print(f"近七日：{len(document['recent'])} 筆")
    for path in OUTPUT_PATHS:
        print(path.relative_to(ROOT).as_posix())
    print(f"data/history/{document['date']}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
