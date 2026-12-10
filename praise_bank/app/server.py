#!/usr/bin/env python3
"""칭찬통장 서버 (파이썬 기본 기능만 사용, 따로 설치할 것 없음).

실행 방식 두 가지
  - HA 앱: Supervisor 가 SUPERVISOR_TOKEN 을 넣어 준다. 설정은 /data/options.json.
           접속한 사람은 HA 가 붙여 주는 X-Remote-User-* 헤더로 알아낸다.
  - PC 개발: `python server.py` → http://localhost:8099
           화면 위쪽에서 가족을 골라 바꿔 가며 써 볼 수 있다.
"""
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
from store import CUSTOM_WAIT, PRESET_WAIT, RuleError, Store  # noqa: E402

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
POINT_VALUE = int(OPTIONS.get("point_value") or 100)
ALLOW_MINUS = bool(OPTIONS.get("allow_minus"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
STORE = Store(
    str(DATA_DIR / "praise_bank.db"),
    practice=bool(OPTIONS.get("practice_mode")),
    # 기다리는 시간(초). 검사할 때만 환경 변수로 바꾼다.
    preset_wait=int(os.environ.get("REQUEST_WAIT_PRESET", PRESET_WAIT)),
    custom_wait=int(os.environ.get("REQUEST_WAIT_CUSTOM", CUSTOM_WAIT)),
)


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
        "names": {m["id"]: m["name"] for m in MEMBERS},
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

    def _allowed(self):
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

    # -- POST ---------------------------------------------------------------
    def do_POST(self):
        if not self._allowed():
            return
        path = self.path.split("?", 1)[0]
        try:
            data = self._body()
            if path == "/api/dev/login" and not ADDON:
                if data.get("id") not in BY_ID:
                    raise RuleError("없는 가족이에요.")
                return self._json(200, {"ok": True},
                                  {"Set-Cookie": f"dev_user={data['id']}; Path=/; SameSite=Lax"})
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
            func(me, data)
            self._json(200, {"ok": True, "state": build_state(me)})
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


def api_reason_add(me, data):
    STORE.add_reason(data.get("label"), data.get("points"), data.get("emoji"))


def api_reason_update(me, data):
    STORE.update_reason(data.get("id"), data.get("label"), data.get("points"), data.get("emoji"))


def api_reason_move(me, data):
    STORE.move_reason(data.get("id"), data.get("direction"))


def api_reason_delete(me, data):
    STORE.delete_reason(data.get("id"))


def api_practice_clear(me, data):
    STORE.clear_practice()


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


ROUTES = {
    "/api/give": ("parent", api_give),
    "/api/decide": ("parent", api_decide),
    "/api/reasons/add": ("parent", api_reason_add),
    "/api/reasons/update": ("parent", api_reason_update),
    "/api/reasons/move": ("parent", api_reason_move),
    "/api/reasons/delete": ("parent", api_reason_delete),
    "/api/practice/clear": ("parent", api_practice_clear),
    "/api/request": ("child", api_request),
    "/api/cancel": ("child", api_cancel),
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
    server = ThreadingHTTPServer(("0.0.0.0" if ADDON else "127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
