#!/usr/bin/env python3
"""칭찬통장 서버 (파이썬 기본 기능만 사용, 따로 설치할 것 없음).

실행 방식 두 가지
  - HA 앱: Supervisor 가 SUPERVISOR_TOKEN 을 넣어 준다. 설정은 /data/options.json.
           접속한 사람은 HA 가 붙여 주는 X-Remote-User-* 헤더로 알아낸다.
  - PC 개발: `python server.py` → http://localhost:8099
           화면 위쪽에서 가족을 골라 바꿔 가며 써 볼 수 있다.
"""
import datetime
import hmac
import ipaddress
import json
import socket
import urllib.request
from urllib.parse import parse_qs, urlsplit
import os
import re
import sys
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ha import HA  # noqa: E402
from messages import MESSAGES  # noqa: E402
from store import CUSTOM_WAIT, HUNT_DEFAULT, MORNING_MIN, HUNT_LONGEST, HUNT_SHORTEST, PRESET_WAIT, RuleError, Store  # noqa: E402

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
TOKEN = os.environ.get("SUPERVISOR_TOKEN")
ADDON = bool(TOKEN)
DATA_DIR = Path(os.environ.get("DATA_DIR") or ("/data" if ADDON else APP_DIR.parent.parent / "dev_data"))
PORT = int(os.environ.get("PORT", "8099"))
# HA 앱일 때는 Supervisor(172.30.32.2)를 거친 접속만 받는다. 환경 변수는 테스트용.
INGRESS_IP = os.environ.get("INGRESS_IP", "172.30.32.2")

DEV_OPTIONS = {
    "point_value": 100,
    "practice_mode": True,
    "allow_minus": False,
    "members": [
        {"id": "dad", "name": "아빠", "role": "parent"},
        {"id": "mom", "name": "엄마", "role": "parent"},
        {"id": "kid1", "name": "첫째", "role": "child"},
        {"id": "kid2", "name": "둘째", "role": "child"},
    ],
}

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


def log(*args):
    print(time.strftime("%H:%M:%S"), *args, flush=True)


def load_options():
    path = DATA_DIR / "options.json"
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    if ADDON:
        log("[설정] /data/options.json 이 없어 기본값으로 시작합니다.")
    return DEV_OPTIONS


# 그 사람 화면의 바탕색으로 고를 수 있는 것 (비워 두면 하늘색)
BACKGROUNDS = ("sky", "yellow", "pink", "mint", "purple")


def load_members(options):
    members, seen = [], set()
    for raw in options.get("members") or []:
        mid = str(raw.get("id", "")).strip()
        role = raw.get("role")
        if not re.fullmatch(r"[a-z0-9_]+", mid) or mid in seen or role not in ("parent", "child"):
            log(f"[설정] members 항목을 건너뜁니다(id 는 영어 소문자·숫자·_ , role 은 parent/child): {raw}")
            continue
        seen.add(mid)
        members.append(
            {
                "id": mid,
                "name": str(raw.get("name") or mid).strip(),
                "role": role,
                "ha_user": str(raw.get("ha_user") or "").strip().lower(),
                "notify": str(raw.get("notify") or "").strip(),
                "character": raw.get("character") if raw.get("character") in ("yellow", "black") else "",
                "character_name": str(raw.get("character_name") or "").strip()[:20],
                "background": raw.get("background") if raw.get("background") in BACKGROUNDS else "",
            }
        )
    return members


# 보물찾기 스티커. tag 는 HA 태그의 아이디(스티커에 써 넣은 것), 나머지는 화면에 보이는 모양.
# 설정의 treasures 로 바꾸거나 더할 수 있다.
DEFAULT_TREASURES = [
    {"tag": "별", "name": "별 보물", "emoji": "⭐"},
    {"tag": "하트", "name": "하트 보물", "emoji": "💖"},
    {"tag": "동그라미", "name": "동그라미 보물", "emoji": "⚪"},
]


def load_treasures(options):
    raw_list = options.get("treasures")
    if not raw_list:
        return [dict(t) for t in DEFAULT_TREASURES]
    treasures, seen = [], set()
    for raw in raw_list:
        tag = str(raw.get("tag") or "").strip()
        if not tag or len(tag) > 64 or tag in seen:
            log(f"[설정] treasures 항목을 건너뜁니다(tag 는 비어 있지 않고 겹치지 않아야 해요): {raw}")
            continue
        seen.add(tag)
        name = " ".join(str(raw.get("name") or tag).split())[:20]
        treasures.append({"tag": tag, "name": name, "emoji": str(raw.get("emoji") or "🎁").strip()[:8]})
    return treasures


def load_version():
    """config.yaml 의 version 을 읽는다. (HA 앱에서는 /app, PC 에서는 한 단계 위에 있다)"""
    for path in (APP_DIR / "config.yaml", APP_DIR.parent / "config.yaml"):
        if path.exists():
            found = re.search(r'^version:\s*"?([^"\s]+)"?', path.read_text(encoding="utf-8"), re.M)
            if found:
                return found.group(1)
    return "?"


VERSION = load_version()
OPTIONS = load_options()
MEMBERS = load_members(OPTIONS)
BY_ID = {m["id"]: m for m in MEMBERS}
TREASURES = load_treasures(OPTIONS)
TREASURE_BY_TAG = {t["tag"]: t for t in TREASURES}
POINT_VALUE = int(OPTIONS.get("point_value") or 100)
GAME_TOKEN = str(OPTIONS.get("game_token") or "").strip()     # 게임 완주 신고 비밀 값 (비우면 입구가 닫힌다)
GAME_POINTS = 1                                                # 게임 신호 한 번에 달라고 하는 점수
GAME_EVENTS = ("clear", "coin1000", "record", "animal")        # 받는 게임 신호: 완주, 코인 1,000개, 완주 신기록, 동물 잡기 라운드
GAME_DAILY_LIMIT = int(OPTIONS.get("game_daily_limit") or 5)  # 게임으로 하루에 받을 수 있는 점수 (한국 날짜, 승인 대기 포함, 거절은 제외)
ALLOW_MINUS = bool(OPTIONS.get("allow_minus"))
# 설정 morning_extra: "2026-12-13 08:00" 처럼 적으면 그 날만 그 시각(한국 시간)까지 아침 미션을 연다. 다른 날에는 아무 일도 없다.
_extra = None
_extra_text = str(OPTIONS.get("morning_extra") or "").strip()
if _extra_text:
    try:
        _extra = datetime.datetime.strptime(_extra_text, "%Y-%m-%d %H:%M").replace(tzinfo=datetime.timezone(datetime.timedelta(hours=9)))
    except ValueError:
        _extra = None
DATA_DIR.mkdir(parents=True, exist_ok=True)
STORE = Store(
    str(DATA_DIR / "praise_bank.db"),
    practice=bool(OPTIONS.get("practice_mode")),
    # 기다리는 시간(초). 검사할 때만 환경 변수로 바꾼다.
    preset_wait=int(os.environ.get("REQUEST_WAIT_PRESET", PRESET_WAIT)),
    custom_wait=int(os.environ.get("REQUEST_WAIT_CUSTOM", CUSTOM_WAIT)),
    morning_wait=int(os.environ.get("MORNING_WAIT", "0")),
    morning_anytime=bool(OPTIONS.get("morning_anytime")),
    morning_extra=_extra,
)
# 설정 reset_real_data 에 새 글자(예: 날짜)를 적으면 진짜 기록을 한 번 지우고 처음부터 시작한다.
# 지우기 전에 저장 파일을 복사해 둔다. 같은 글자가 그대로 있으면 다시 지우지 않는다. (연습 모드에서는 하지 않는다)
_reset = str(OPTIONS.get("reset_real_data") or "").strip()
_marker = DATA_DIR / "reset_done.txt"
if _reset and not STORE.practice:
    _done = _marker.read_text(encoding="utf-8").strip() if _marker.exists() else ""
    if _done != _reset:
        import shutil
        _backup = DATA_DIR / ("praise_bank.before-reset-" + re.sub(r"[^0-9A-Za-z_-]+", "", _reset)[:30] + ".db")
        STORE.db.execute("PRAGMA wal_checkpoint(FULL)")
        shutil.copy2(DATA_DIR / "praise_bank.db", _backup)
        STORE.clear_real()
        _marker.write_text(_reset, encoding="utf-8")
        log(f"[초기화] 진짜 기록을 지우고 처음부터 시작했어요. (백업: {_backup.name})")
# 시험하려고 연 날에는 시작만 하고 못 끝낸 기록을 한 번 지워, 처음부터 다시 할 수 있게 한다. (같은 설정으로는 한 번만)
if _extra is not None and not STORE.practice:
    _emarker = DATA_DIR / "morning_extra_done.txt"
    if (_emarker.read_text(encoding="utf-8").strip() if _emarker.exists() else "") != _extra_text:
        STORE.reopen_morning(_extra.date())
        _emarker.write_text(_extra_text, encoding="utf-8")
        log("[아침 미션] 오늘 시작만 하고 못 끝낸 기록을 지우고 다시 열었어요.")
if not ADDON and os.environ.get("FAKE_NOW"):
    # PC 에서 개발할 때만: 시계를 이 시각(예: 2026-12-14T06:30:00+09:00)부터 흐르게 한다. 아침 미션 시험용.
    _skew = datetime.datetime.fromisoformat(os.environ["FAKE_NOW"]) - datetime.datetime.now(datetime.timezone.utc)
    STORE.clock = lambda: datetime.datetime.now(datetime.timezone.utc) + _skew


def panel_url():
    """HA 안에서 칭찬통장이 열리는 주소(/<앱 이름표>). 알림을 누르면 여기로 간다."""
    slug = ""
    if ADDON:
        try:
            req = urllib.request.Request("http://supervisor/addons/self/info",
                                         headers={"Authorization": f"Bearer {TOKEN}"})
            with urllib.request.urlopen(req, timeout=5) as res:
                slug = json.loads(res.read())["data"]["slug"]
        except Exception as err:
            # 물어보지 못하면 컴퓨터 이름(이름표의 _ 가 - 로 바뀐 것)으로 짐작한다.
            slug = socket.gethostname().replace("-", "_")
            log(f"[알림] 앱 이름표를 물어보지 못해 '{slug}' 로 짐작합니다: {err!r}")
    else:
        slug = "praise_bank"
    return "/" + slug if re.fullmatch(r"[a-z0-9_]+", slug) else ""


HOME = HA(TOKEN, log, panel_url())
log(f"[알림] 알림을 누르면 열리는 주소: {HOME.open_url or '(없음)'}")


def children():
    return [m for m in MEMBERS if m["role"] == "child"]


def parents():
    return [m for m in MEMBERS if m["role"] == "parent"]


# ---------------------------------------------------------------------------
# HA 로 알리기
# ---------------------------------------------------------------------------
def push_sensors():
    if STORE.practice:
        return  # 연습 점수는 대시보드에 올리지 않는다.
    for kid in children():
        HOME.set_sensor(
            kid["id"], kid["name"], STORE.balance(kid["id"]), POINT_VALUE, len(STORE.pending(kid["id"]))
        )


def announce(key, child, actor, points, reason="", note="", balance=None):
    """폰 알림 + HA 이벤트 + 센서 갱신. 여기서 난 오류가 점수 처리를 막으면 안 된다."""
    try:
        if balance is None:
            balance = STORE.balance(child["id"])
        ctx = {
            "child": child["name"],
            "actor": actor["name"],
            "points": points,
            "won": f"{abs(points) * POINT_VALUE:,}",
            "reason": reason,
            "note": note,
            "balance": balance,
        }
        tpl = MESSAGES[key]
        try:
            title, body = tpl["title"].format(**ctx), tpl["body"].format(**ctx).strip()
        except (KeyError, IndexError, ValueError) as err:
            log(f"[문구] messages.py 의 '{key}' 를 확인해 주세요: {err!r}")
            title, body = "칭찬통장", f"{child['name']} {points}점 {reason}".strip()
        if STORE.practice:
            title = "[연습] " + title
        for target in [child] if tpl.get("to") == "child" else parents():
            HOME.notify(target["notify"], title, body)
        HOME.fire(
            {
                "action": key,
                "child_id": child["id"],
                "child": child["name"],
                "actor": actor["name"],
                "points": points,
                "won": abs(points) * POINT_VALUE,
                "reason": reason,
                "note": note,
                "balance": balance,
                "practice": bool(STORE.practice),
                "title": title,
                "message": body,
            }
        )
        push_sensors()
    except Exception as err:
        log(f"[알림] 실패: {err!r}")


def broadcast(key, actor, **extra):
    """아이들 모두에게 폰 알림 + HA 이벤트 (보물찾기 시작/끝)."""
    try:
        tpl = MESSAGES[key]
        title, body = tpl["title"].format(**extra), tpl["body"].format(**extra).strip()
        if STORE.practice:
            title = "[연습] " + title
        for kid in children():
            HOME.notify(kid["notify"], title, body)
        HOME.fire({"action": key, "actor": actor["name"], "practice": bool(STORE.practice),
                   "title": title, "message": body, **extra})
    except Exception as err:
        log(f"[알림] 실패: {err!r}")


# ---------------------------------------------------------------------------
# 보물찾기: 스티커를 찍으면 HA 의 tag 항목(tag.<이름>)의 상태가 "마지막으로 찍은 시각"으로 바뀐다.
# 보물찾기 중에는 그 값을 2초마다 읽어서 새로 찍힌 것을 상자로 만든다.
# ---------------------------------------------------------------------------
HUNT_POLL = 2          # 몇 초마다 확인할지
TAG_REFRESH = 30       # tag 항목 이름표를 몇 초마다 다시 찾을지
_owner_cache = {}      # 폰 아이디 → (아이 id 또는 "", 알아낸 시각)


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")


def device_member(device):
    """스티커를 찍은 폰이 우리 가족 중 누구 것인지. 알림 서비스 이름(notify)과 폰 이름이 같으면 그 사람이다."""
    if not device or not re.fullmatch(r"[0-9a-f]{8,64}", device):
        return None
    hit = _owner_cache.get(device)
    if hit and time.time() - hit[1] < (3600 if hit[0] else 60):
        return BY_ID.get(hit[0])
    found = ""
    # 그 폰에 딸린 HA 항목 이름들 (예: device_tracker.harupon, sensor.harupon_battery_level).
    # 설정의 notify 이름(mobile_app_harupon)의 끝부분과 맞으면 그 사람의 폰이다.
    names = HOME.template("{{ device_entities('%s') | join(',') }}" % device)
    objects = [n.split(".", 1)[-1] for n in names.split(",") if n]
    for member in MEMBERS:
        service = _slug(member["notify"].removeprefix("notify.").removeprefix("mobile_app_"))
        if service and any(_slug(o) == service or _slug(o).startswith(service + "_") for o in objects):
            found = member["id"]
    _owner_cache[device] = (found, time.time())
    return BY_ID.get(found)


MISSES = []            # 이미 찾은 보물을 또 찍은 기록 [{id, child, treasure}] (메모리에만, 최근 20개)
_miss_id = [0]


def note_miss(who, treasure):
    _miss_id[0] += 1
    MISSES.append({"id": _miss_id[0], "child": who["id"], "treasure": treasure["tag"]})
    del MISSES[:-20]
    # 폰 알림은 보내지 않는다. 앱이 열려 있으면 화면에 나온다.


def handle_scan(tag, scanned_at, device):
    """찍힌 신호 하나를 처리한다. 상자가 새로 생기면 그 아이에게 알린다."""
    who = device_member(device)
    if who and who["role"] == "parent":
        log(f"[보물] {who['name']} 폰으로 찍어서 상자를 만들지 않았어요: {tag}")
        return None
    if who and STORE.already(tag, device, scanned_at, owner=who["id"]):
        # 방금 찍은 것만 알려 준다. (앱을 다시 켰을 때 옛 신호로 놀리지 않게)
        try:
            fresh = (STORE.clock() - datetime.datetime.fromisoformat(scanned_at)).total_seconds() < 30
        except ValueError:
            fresh = False
        if fresh:
            log(f"[보물] {who['name']}: 이미 찾은 보물이에요 ({tag})")
            note_miss(who, TREASURE_BY_TAG[tag])
        return None
    find = STORE.record_scan(tag, device, scanned_at, owner=who["id"] if who else None)
    if find is None:
        return None
    treasure = TREASURE_BY_TAG[tag]
    log(f"[보물] {treasure['name']} 상자가 생겼어요 (찍은 사람: {who['name'] if who else '아직 몰라요'})")
    try:
        # 찾을 때마다 폰 알림을 보내지 않는다. (모든 보물을 찾았을 때만 알려 준다)
        if not who:
            log("[보물] 누구 폰인지 몰라요. 설정의 notify 가 폰 이름과 맞는지 확인해 주세요.")
        HOME.fire({"action": "treasure_found", "treasure": treasure["name"], "child_id": who["id"] if who else "",
                   "practice": bool(STORE.practice)})
    except Exception as err:
        log(f"[알림] 실패: {err!r}")
    return find


def hunt_loop():
    entities, refreshed = {}, 0.0      # 스티커 아이디 → HA 항목 이름(tag.xxx)
    handled = set()                    # 이미 처리한 신호 (같은 신호를 2초마다 다시 처리하지 않게)
    while True:
        try:
            if STORE.hunt():
                if time.time() - refreshed > TAG_REFRESH or any(t["tag"] not in entities for t in TREASURES):
                    states = HOME.get_json("/states") or []
                    entities = {s["attributes"].get("tag_id"): s["entity_id"]
                                for s in states if s["entity_id"].startswith("tag.")}
                    refreshed = time.time()
                for treasure in TREASURES:
                    entity = entities.get(treasure["tag"])
                    state = HOME.get_json(f"/states/{entity}") if entity else None
                    if state and state.get("state") not in (None, "", "unknown", "unavailable"):
                        device = str((state.get("attributes") or {}).get("last_scanned_by_device_id") or "")
                        key = (treasure["tag"], state["state"], device)
                        if key not in handled:
                            handled.add(key)
                            handle_scan(treasure["tag"], state["state"], device)
        except Exception as err:
            log(f"[보물] 확인 실패: {err!r}")
        time.sleep(HUNT_POLL)


def sensor_loop():
    # HA 가 재시작하면 API 로 만든 센서가 사라지므로 주기적으로 다시 올린다.
    while True:
        try:
            push_sensors()
        except Exception as err:
            log(f"[센서] 실패: {err!r}")
        time.sleep(300)


# ---------------------------------------------------------------------------
# 화면에 내려 줄 상태
# ---------------------------------------------------------------------------
def hunt_state(me):
    """보물찾기 화면에 필요한 것. 엄마 아빠는 시작/끝 단추와 점수 확인, 아이는 열어 볼 상자."""
    active = STORE.hunt()
    latest = active or STORE.latest_hunt()
    info = {
        "active": bool(active),
        "left": active["left"] if active else 0,       # 남은 초
        "default_minutes": HUNT_DEFAULT,
        "shortest": HUNT_SHORTEST,
        "longest": HUNT_LONGEST,
        "treasures": TREASURES,
    }
    review = STORE.review()
    # 아직 통장에 들어가기 전인 판 (진행 중이거나 아빠 확인을 기다리는 중)
    open_hunt = latest if latest and not latest["settled_at"] else None
    if me["role"] == "parent":
        info["finds"] = STORE.finds(latest["id"]) if latest else []
        info["devices"] = STORE.device_count()
        info["review"] = review
        info["tally"] = STORE.tally(open_hunt["id"]) if open_hunt else []
        info["total"] = len(TREASURES)
        done = {k["id"]: len(STORE.opened(k["id"], open_hunt["id"])) >= len(TREASURES) for k in children()} if open_hunt else {}
        info["complete"] = [k["name"] for k in children() if done.get(k["id"])]      # 모든 보물을 찾은 아이
        info["everyone"] = bool(done) and all(done.values())
    else:
        info["boxes"] = STORE.boxes(me["id"])
        opened = STORE.opened(me["id"], latest["id"]) if latest else []
        info["opened"] = opened if open_hunt else []
        info["misses"] = [m for m in MISSES if m["child"] == me["id"]][-3:]   # 이미 찾은 걸 또 찍음
        mine = next((r for r in STORE.tally(open_hunt["id"]) if r["child"] == me["id"]), None) if open_hunt else None
        info["pending_points"] = mine["points"] if mine else 0       # 아빠가 확인하면 통장에 들어갈 점수
        info["all_found"] = bool(open_hunt) and len(info["opened"]) >= len(TREASURES)
        info["waiting"] = bool(review)                                # 끝났고 아빠 확인을 기다리는 중
    return info


def build_state(me):
    is_parent = me["role"] == "parent"
    scope = None if is_parent else me["id"]
    kids = children() if is_parent else [me]
    state = {
        "me": {"id": me["id"], "name": me["name"], "role": me["role"], "background": me["background"]},
        "version": VERSION,
        "practice": bool(STORE.practice),
        "dev": not ADDON,
        "point_value": POINT_VALUE,
        "allow_minus": ALLOW_MINUS,
        "names": {**{m["id"]: m["name"] for m in MEMBERS}, "treasure": "보물 상자", "morning": "아침 미션"},
        "hunt": hunt_state(me),
        "shop": STORE.shop(),
        "children": [
            {
                "id": k["id"],
                "name": k["name"],
                "balance": STORE.balance(k["id"]),
                "reserved": STORE.reserved(k["id"]),
                "character": k["character"],
                "character_name": k["character_name"],
            }
            for k in kids
        ],
        "reasons": STORE.reasons(),
        "pending": STORE.pending(scope),
        "history": STORE.history(scope),
    }
    if not is_parent:
        state["decisions"] = STORE.recent_decisions(me["id"])
        state["cooldown"] = STORE.cooldown(me["id"])   # 다시 보낼 수 있을 때까지 남은 초
        state["tickets"] = STORE.tickets(me["id"])
        state["used_tickets"] = STORE.recent_used(me["id"])
        state["morning"] = STORE.morning_info(me["id"])
        state["event"] = STORE.event_info(me["id"])
    else:
        state["morning"] = STORE.morning_status()
        state["events"] = STORE.events()                  # 만들어 둔 이벤트 틀
        state["event_runs"] = STORE.event_runs()          # 지금 아이들이 하고 있는 이벤트
        state["tickets"] = STORE.tickets()                # 아이들이 가진 이용권 (확인할 것은 state="asked")
    if not ADDON:
        state["members"] = [{"id": m["id"], "name": m["name"], "role": m["role"]} for m in MEMBERS]
    return state


def _header_text(value):
    """http.server 는 헤더를 latin-1 로 읽으므로 한글 이름을 되살린다."""
    if not value:
        return ""
    try:
        return value.encode("latin-1").decode("utf-8").strip()
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value.strip()


class Handler(BaseHTTPRequestHandler):
    server_version = "PraiseBank"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if "/api/state" not in (args[0] if args else ""):
            log(self.address_string(), fmt % args)

    # -- 응답 도구 -----------------------------------------------------------
    def _send(self, code, body, ctype, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj, headers=None):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", headers)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 10_000:
            raise RuleError("내용이 너무 길어요.")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            raise RuleError("보낸 내용을 읽을 수 없어요.")
        if not isinstance(data, dict):
            raise RuleError("보낸 내용을 읽을 수 없어요.")
        return data

    # -- 누구인지 알아내기 ---------------------------------------------------
    def _ha_user(self):
        return {
            "id": _header_text(self.headers.get("X-Remote-User-Id")),
            "username": _header_text(self.headers.get("X-Remote-User-Name")),
            "display_name": _header_text(self.headers.get("X-Remote-User-Display-Name")),
        }

    def _me(self):
        if ADDON:
            user = self._ha_user()
            # 표시 이름은 바뀔 수 있어 쓰지 않는다. 로그인 아이디나 사용자 ID 로만 맞춘다.
            keys = {user["id"].lower(), user["username"].lower()} - {""}
            for member in MEMBERS:
                if member["ha_user"] and member["ha_user"] in keys:
                    return member
            return None
        cookie = SimpleCookie(self.headers.get("Cookie") or "")
        return BY_ID.get(cookie["dev_user"].value) if "dev_user" in cookie else None

    def _in_supervisor_net(self):
        try:
            return ipaddress.ip_address(self.client_address[0]) in ipaddress.ip_network("172.30.32.0/23")
        except ValueError:
            return False

    def _allowed(self):
        # 게임 완주 신고는 HA 자동화(HA 안쪽 네트워크)에서도 부를 수 있다. 비밀 값이 맞아야만 받는다.
        if ADDON and self.path.split("?", 1)[0] == "/api/game/report" and self._in_supervisor_net():
            return True
        if ADDON and self.client_address[0] != INGRESS_IP:
            self._json(403, {"error": "Home Assistant 안에서만 열 수 있어요."})
            return False
        return True

    def _unregistered(self):
        info = {"error": "unregistered", "dev": not ADDON}
        if ADDON:
            info["ha_user"] = self._ha_user()
        else:
            info["members"] = [{"id": m["id"], "name": m["name"], "role": m["role"]} for m in MEMBERS]
        self._json(403, info)

    # -- GET ----------------------------------------------------------------
    def do_GET(self):
        if not self._allowed():
            return
        path = self.path.split("?", 1)[0]
        if path in STATIC_FILES:
            name, ctype = STATIC_FILES[path]
            return self._send(200, (STATIC_DIR / name).read_bytes(), ctype)
        if path == "/api/state":
            me = self._me()
            if me is None:
                return self._unregistered()
            # 엄마 아빠는 ?as=<아이 id> 로 그 아이의 화면을 그대로 볼 수 있다 (보기만).
            view_as = parse_qs(urlsplit(self.path).query).get("as", [""])[0]
            if view_as:
                child = BY_ID.get(view_as)
                if me["role"] != "parent":
                    return self._json(403, {"error": "엄마 아빠만 볼 수 있어요."})
                if child is None or child["role"] != "child":
                    return self._json(400, {"error": "그런 아이가 없어요."})
                state = build_state(child)
                state["view_only"] = True
                state["viewer"] = {"id": me["id"], "name": me["name"]}
                return self._json(200, state)
            return self._json(200, build_state(me))
        if path == "/api/dev/outbox" and not ADDON:
            return self._json(200, HOME.outbox)
        self._json(404, {"error": "없는 주소예요."})

    def _game_report(self, data):
        """게임이 알려 오는 입구. {"event":"clear"|"coin1000"|"record"|"animal","child":id,"game":이름,"run":고유값}
        clear = 완주, coin1000 = 게임 코인 1,000개 모음, record = 완주 신기록, animal = 동물 잡기 라운드(신호 1번 = 1점).
        모두 1점 승인 요청이 된다."""
        given = self.headers.get("X-Game-Token", "")
        if not GAME_TOKEN or not hmac.compare_digest(given.encode(), GAME_TOKEN.encode()):
            log("[게임] 비밀 값이 맞지 않아 거절했어요.")
            return self._json(403, {"error": "허락되지 않았어요."})
        event = data.get("event")
        if event not in GAME_EVENTS:
            raise RuleError("지원하지 않는 신호예요.")
        kid = BY_ID.get(data.get("child"))
        if kid is None or kid["role"] != "child":
            raise RuleError("누구의 점수인지 알 수 없어요.")
        req = STORE.report_game(kid["id"], data.get("game"), data.get("run"), GAME_POINTS, event, GAME_DAILY_LIMIT)
        if req is None:
            log(f"[게임] 이미 받은 신고예요 ({kid['name']})")
            return self._json(200, {"ok": True, "duplicate": True})
        if req.get("capped"):
            log(f"[게임] {kid['name']}: 오늘 게임 점수 {GAME_DAILY_LIMIT}점을 다 채워서 요청을 만들지 않았어요 ({event})")
            return self._json(200, {"ok": True, "capped": True, "limit": GAME_DAILY_LIMIT})
        log(f"[게임] {kid['name']}: {req['reason']} {req['points']}점 요청이 생겼어요")
        announce("request", kid, kid, req["points"], req["reason"])
        self._json(200, {"ok": True, "request": req["id"]})

    # -- POST ---------------------------------------------------------------
    def do_POST(self):
        if not self._allowed():
            return
        path = self.path.split("?", 1)[0]
        try:
            data = self._body()
            if path == "/api/game/report":
                return self._game_report(data)
            if path == "/api/dev/login" and not ADDON:
                if data.get("id") not in BY_ID:
                    raise RuleError("없는 가족이에요.")
                return self._json(200, {"ok": True},
                                  {"Set-Cookie": f"dev_user={data['id']}; Path=/; SameSite=Lax"})
            if path == "/api/dev/scan" and not ADDON:
                # PC 에서 개발할 때 "스티커를 찍었다"고 흉내 낸다. {"treasure": 아이디, "device": 폰, "owner": 가족 id}
                tag = str(data.get("treasure") or "")
                if tag not in TREASURE_BY_TAG:
                    raise RuleError("없는 보물이에요.")
                owner = BY_ID.get(data.get("owner"))
                when = STORE.clock().isoformat()
                if owner and owner["role"] != "parent" and STORE.already(tag, data.get("device") or "", when, owner["id"]):
                    note_miss(owner, TREASURE_BY_TAG[tag])
                find = None if (owner and owner["role"] == "parent") else STORE.record_scan(
                    tag, data.get("device") or "", when, owner["id"] if owner else None)
                return self._json(200, {"ok": True, "find": find})
            me = self._me()
            if me is None:
                return self._unregistered()
            handler = ROUTES.get(path)
            if handler is None:
                return self._json(404, {"error": "없는 주소예요."})
            role, func = handler
            if me["role"] != role:
                who = "엄마 아빠" if role == "parent" else "아이들"
                return self._json(403, {"error": f"{who}만 할 수 있어요."})
            result = func(me, data)
            reply = {"ok": True, "state": build_state(me)}
            if isinstance(result, dict):
                reply["result"] = result     # 상자에서 나온 점수처럼 화면에 바로 보여 줄 것
            self._json(200, reply)
        except RuleError as err:
            self._json(400, {"error": str(err)})
        except Exception as err:
            log(f"[오류] {path}: {err!r}")
            self._json(500, {"error": "서버에서 문제가 생겼어요."})


# ---------------------------------------------------------------------------
# 기능 (엄마 아빠)
# ---------------------------------------------------------------------------
def _child(data):
    child = BY_ID.get(data.get("child"))
    if child is None or child["role"] != "child":
        raise RuleError("누구에게 줄지 골라 주세요.")
    return child


def api_give(me, data):
    child = _child(data)
    if "reason_ids" in data:   # 칭찬 단추를 골라서 주기 (고른 만큼 여러 줄)
        for g in STORE.give_presets(child["id"], data.get("reason_ids"), me["id"]):
            announce("give", child, me, g["points"], g["reason"], balance=g["balance"])
        return
    balance = STORE.give(child["id"], data.get("points"), data.get("reason"), me["id"], ALLOW_MINUS)
    points = data["points"]
    announce("give" if points > 0 else "take", child, me, points,
             " ".join(str(data["reason"]).split()), balance=balance)


def api_decide(me, data):
    req = STORE.decide(data.get("id"), bool(data.get("approve")), me["id"], data.get("note"))
    key = ("request" if req["kind"] == "points" else "exchange") + (
        "_approved" if req["approved"] else "_rejected")
    announce(key, BY_ID.get(req["child"], {"id": req["child"], "name": req["child"], "notify": ""}),
             me, req["points"], req["reason"], req["note"], req["balance"])


def api_revoke(me, data):
    r = STORE.revoke(data.get("id"), me["id"])
    announce("revoke", BY_ID.get(r["child"], {"id": r["child"], "name": r["child"], "notify": ""}),
             me, r["points"], r["reason"], balance=r["balance"])


def api_reason_add(me, data):
    STORE.add_reason(data.get("label"), data.get("points"), data.get("emoji"))


def api_reason_update(me, data):
    STORE.update_reason(data.get("id"), data.get("label"), data.get("points"), data.get("emoji"))


def api_reason_move(me, data):
    STORE.move_reason(data.get("id"), data.get("direction"))


def api_reason_delete(me, data):
    STORE.delete_reason(data.get("id"))


def api_shop_add(me, data):
    STORE.add_shop_item(data.get("name"), data.get("price"), data.get("emoji"))


def api_shop_update(me, data):
    STORE.update_shop_item(data.get("key"), data.get("name"), data.get("price"), data.get("emoji"))


def api_shop_move(me, data):
    STORE.move_shop_item(data.get("key"), data.get("direction"))


def api_shop_delete(me, data):
    STORE.delete_shop_item(data.get("key"))


def api_event_add(me, data):
    STORE.add_event(data.get("name"), data.get("points"), data.get("minutes"), data.get("emoji"))


def api_event_update(me, data):
    STORE.update_event(data.get("id"), data.get("name"), data.get("points"), data.get("minutes"), data.get("emoji"))


def api_event_move(me, data):
    STORE.move_event(data.get("id"), data.get("direction"))


def api_event_delete(me, data):
    STORE.delete_event(data.get("id"))


def api_event_start(me, data):
    ids = data.get("children")
    kids = {k["id"]: k for k in children()}
    if not isinstance(ids, list) or not ids or any(i not in kids for i in ids):
        raise RuleError("누구에게 시킬지 골라 주세요.")
    for run in STORE.start_event(data.get("id"), ids):
        announce("event_start", kids[run["child"]], me, run["points"], f"{run['emoji']} {run['name']} ({run['minutes']}분)".strip())


def api_event_cancel(me, data):
    STORE.cancel_event(data.get("id"))


def api_event_finish(me, data):
    req = STORE.finish_event(me["id"], data.get("id"))
    announce("request", me, me, req["points"], req["reason"])


def api_practice_clear(me, data):
    STORE.clear_practice()


def api_hunt_start(me, data):
    minutes = data.get("minutes", HUNT_DEFAULT)
    hunt = STORE.start_hunt(me["id"], minutes)
    broadcast("hunt_start", me, minutes=hunt["minutes"])


def api_hunt_end(me, data):
    STORE.end_hunt()
    broadcast("hunt_end", me)


def api_hunt_forget(me, data):
    STORE.forget_devices()


# ---------------------------------------------------------------------------
# 기능 (아이들)
# ---------------------------------------------------------------------------
def api_request(me, data):
    if "reason_ids" in data:   # 칭찬 단추를 골라서 보내기 (고른 만큼 여러 건)
        for req in STORE.create_preset_requests(me["id"], data.get("reason_ids")):
            announce("request", me, me, req["points"], req["reason"])
        return
    req = STORE.create_request(me["id"], data.get("kind"), data.get("points"), data.get("reason"))
    announce("request" if req["kind"] == "points" else "exchange_request",
             me, me, req["points"], req["reason"])


def api_cancel(me, data):
    STORE.cancel_request(data.get("id"), me["id"])
    push_sensors()


def _ticket_note(ticket):
    return f"{ticket['emoji']} {ticket['name']}".strip()


def api_shop_buy(me, data):
    item = STORE.shop_item(data.get("item"))
    if item is None:
        raise RuleError("가게에 없는 물건이에요.")
    ticket = STORE.buy_ticket(me["id"], item)
    announce("shop_buy", me, me, -ticket["price"], _ticket_note(ticket), balance=ticket["balance"])
    return {"ticket": ticket}


def api_ticket_use(me, data):
    ticket = STORE.use_ticket(me["id"], data.get("id"))
    announce("ticket_use", me, me, 0, _ticket_note(ticket))


def api_ticket_undo(me, data):
    STORE.cancel_ticket_use(me["id"], data.get("id"))
    push_sensors()


def api_ticket_decide(me, data):
    ok = bool(data.get("ok"))
    ticket = STORE.decide_ticket(data.get("id"), ok, me["id"])
    kid = BY_ID.get(ticket["child"], {"id": ticket["child"], "name": ticket["child"], "notify": ""})
    announce("ticket_ok" if ok else "ticket_later", kid, me, 0, _ticket_note(ticket))


MORNING_ACTOR = {"id": "morning", "name": "아침 미션", "notify": ""}


def read_steps(child_id):
    """아이 폰의 걸음 수 센서(sensor.<폰이름>_steps_sensor)의 값. 폰 이름은 설정의 notify 에서 따온다. 못 읽으면 None."""
    if os.environ.get("FAKE_STEPS") and not ADDON:
        return int(os.environ["FAKE_STEPS"])
    kid = BY_ID.get(child_id)
    service = _slug(kid["notify"].removeprefix("notify.").removeprefix("mobile_app_")) if kid else ""
    if not service:
        return None
    data = HOME.get_json(f"/states/sensor.{service}_steps_sensor")
    try:
        return int(float(data["state"]))
    except (TypeError, KeyError, ValueError):
        return None


STORE.steps_reader = read_steps


# 설정 morning_tag: 아침 미션에 쓸 NFC 스티커의 태그 아이디(HA 설정 → 태그에서 스티커에 써 넣은 것). 비우면 걸음 수만 본다.
# 설정 morning_tag_place: 스티커가 붙은 곳 (아이 화면에 "화장실 스티커에 폰을 대요" 처럼 보인다).
MORNING_TAG = str(OPTIONS.get("morning_tag") or "").strip()[:64]
MORNING_TAG_PLACE = " ".join(str(OPTIONS.get("morning_tag_place") or "").split())[:20]
STORE.morning_tag = bool(MORNING_TAG)
STORE.morning_tag_place = MORNING_TAG_PLACE
_tag_entity = {"id": "", "at": 0.0}      # 태그 아이디 → HA 항목 이름(tag.xxx), 30초마다 다시 찾는다


def read_tag_scan(child_id):
    """아침 스티커를 그 아이 폰이 마지막으로 찍은 때(datetime). 안 찍었거나 다른 사람이 찍었으면 False, 읽을 수 없으면 None.
    누구 폰인지 모르는 폰이 찍었으면 None (엄마 아빠에게 확인을 부탁할 수 있게)."""
    if os.environ.get("FAKE_TAG_SCAN") and not ADDON:
        return datetime.datetime.fromisoformat(os.environ["FAKE_TAG_SCAN"])
    if not MORNING_TAG:
        return None
    if not _tag_entity["id"] or time.time() - _tag_entity["at"] > TAG_REFRESH:
        states = HOME.get_json("/states")
        if states is None:
            return None
        _tag_entity["id"] = next((x["entity_id"] for x in states if x["entity_id"].startswith("tag.")
                                  and (x.get("attributes") or {}).get("tag_id") == MORNING_TAG), "")
        _tag_entity["at"] = time.time()
    if not _tag_entity["id"]:
        return None          # HA 에 그 태그가 없다
    state = HOME.get_json(f"/states/{_tag_entity['id']}")
    if not state:
        return None
    if state.get("state") in (None, "", "unknown", "unavailable"):
        return False         # 아직 한 번도 안 찍었다
    who = device_member(str((state.get("attributes") or {}).get("last_scanned_by_device_id") or ""))
    if who is None:
        return None
    if who["id"] != child_id:
        return False
    try:
        return datetime.datetime.fromisoformat(state["state"])
    except ValueError:
        return None


STORE.tag_reader = read_tag_scan


def api_morning_ask(me, data):
    req = STORE.morning_ask(me["id"], data.get("answers"))
    announce("request", me, me, req["points"], req["reason"])
    return {"ok": True, "asked": True}


def api_morning_start(me, data):
    STORE.morning_start(me["id"])


def api_morning_open(me, data):
    """엄마 아빠: 아침 미션을 잠깐 열어 준다. (아이들이 조금 늦었을 때)"""
    result = STORE.open_morning(data.get("minutes", 30))
    log(f"[아침 미션] {me['name']}님이 {result['minutes']}분 동안 열었어요.")


def api_morning_close(me, data):
    STORE.close_morning()
    log(f"[아침 미션] {me['name']}님이 열어 둔 것을 닫았어요.")


def api_morning_finish(me, data):
    result = STORE.morning_finish(me["id"], data.get("answers"))
    if result["ok"]:
        announce("morning_done", me, MORNING_ACTOR, result["points"], "☀️ 아침 미션", balance=result["balance"])
    return result


def api_hunt_open(me, data):
    """보물 상자 열기. 몇 점이 나올지는 서버가 뽑는다."""
    box = next((b for b in STORE.boxes(me["id"]) if b["id"] == data.get("find")), None)
    if box is None:
        raise RuleError("열 수 있는 상자가 아니에요.")
    treasure = TREASURE_BY_TAG.get(box["treasure"], {"name": box["treasure"], "emoji": "🎁"})
    reason = f"{treasure['emoji']} {treasure['name']}"
    result = STORE.open_box(me["id"], box["id"], reason)
    HOME.fire({"action": "treasure", "child_id": me["id"], "child": me["name"], "points": result["points"],
               "reason": reason, "practice": bool(STORE.practice)})   # 알림 없이 이벤트만 (자동화용)
    # 모든 보물을 찾았는지: 그 아이가 다 찾았을 때, 그리고 아이들 모두가 다 찾았을 때 알려 준다.
    result["all_found"] = len(STORE.opened(me["id"], result["hunt_id"])) >= len(TREASURES)
    if result["all_found"]:
        text = MESSAGES["treasure_all_child"]
        HOME.notify(me["notify"], ("[연습] " if STORE.practice else "") + text["title"], text["body"])
        everyone = all(len(STORE.opened(k["id"], result["hunt_id"])) >= len(TREASURES) for k in children())
        if everyone:
            names = " · ".join(k["name"] for k in children())
            text = MESSAGES["treasure_all_done"]
            for parent in parents():
                HOME.notify(parent["notify"], ("[연습] " if STORE.practice else "") + text["title"],
                            text["body"].format(names=names))
            HOME.fire({"action": "treasure_all_done", "practice": bool(STORE.practice), "children": names})
    return result


def api_hunt_settle(me, data):
    """끝난 보물찾기의 점수를 확인한 뒤 통장에 적용한다 (apply=false 면 적용하지 않고 닫는다)."""
    apply = data.get("apply") is True
    given = STORE.settle_hunt(me["id"], apply)
    for row in given:
        kid = BY_ID.get(row["child"])
        if kid:
            announce("give", kid, me, row["points"], row["reason"], balance=row["balance"])
    return {"given": given}


ROUTES = {
    "/api/give": ("parent", api_give),
    "/api/decide": ("parent", api_decide),
    "/api/revoke": ("parent", api_revoke),
    "/api/reasons/add": ("parent", api_reason_add),
    "/api/reasons/update": ("parent", api_reason_update),
    "/api/reasons/move": ("parent", api_reason_move),
    "/api/reasons/delete": ("parent", api_reason_delete),
    "/api/events/add": ("parent", api_event_add),
    "/api/events/update": ("parent", api_event_update),
    "/api/events/move": ("parent", api_event_move),
    "/api/events/delete": ("parent", api_event_delete),
    "/api/events/start": ("parent", api_event_start),
    "/api/events/cancel": ("parent", api_event_cancel),
    "/api/event/finish": ("child", api_event_finish),
    "/api/shop/add": ("parent", api_shop_add),
    "/api/shop/update": ("parent", api_shop_update),
    "/api/shop/move": ("parent", api_shop_move),
    "/api/shop/delete": ("parent", api_shop_delete),
    "/api/practice/clear": ("parent", api_practice_clear),
    "/api/hunt/start": ("parent", api_hunt_start),
    "/api/hunt/end": ("parent", api_hunt_end),
    "/api/hunt/settle": ("parent", api_hunt_settle),
    "/api/hunt/forget": ("parent", api_hunt_forget),
    "/api/ticket/decide": ("parent", api_ticket_decide),
    "/api/morning/open": ("parent", api_morning_open),
    "/api/morning/close": ("parent", api_morning_close),
    "/api/morning/start": ("child", api_morning_start),
    "/api/morning/finish": ("child", api_morning_finish),
    "/api/morning/ask": ("child", api_morning_ask),
    "/api/shop/buy": ("child", api_shop_buy),
    "/api/ticket/use": ("child", api_ticket_use),
    "/api/ticket/undo": ("child", api_ticket_undo),
    "/api/request": ("child", api_request),
    "/api/cancel": ("child", api_cancel),
    "/api/hunt/open": ("child", api_hunt_open),
}


def main():
    mode = "HA 앱" if ADDON else "PC 개발"
    log(f"칭찬통장 {VERSION} 시작 — {mode} 모드, 포트 {PORT}, "
        f"{'연습 모드' if STORE.practice else '실제 모드'}, 가족 {len(MEMBERS)}명")
    if ADDON:
        missing = [m["name"] for m in MEMBERS if not m["ha_user"]]
        if missing:
            log(f"[설정] ha_user 가 비어 있는 가족: {', '.join(missing)} — 이 사람들은 아직 들어올 수 없습니다.")
        threading.Thread(target=sensor_loop, daemon=True).start()
        threading.Thread(target=hunt_loop, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0" if ADDON else "127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
