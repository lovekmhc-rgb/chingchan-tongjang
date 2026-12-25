"""칭찬통장 저장소.

통장 방식: 잔액을 직접 고치지 않고 ledger(거래 내역)에 한 줄씩 쌓은 뒤 합산한다.
연습 모드의 기록은 practice=1 로 따로 쌓여 진짜 점수와 섞이지 않는다.
칭찬 항목(reasons)은 규칙이므로 두 모드가 함께 쓴다.
"""
import datetime
import secrets
import sqlite3
import threading

import morning

SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  practice   INTEGER NOT NULL DEFAULT 0,
  child      TEXT    NOT NULL,
  points     INTEGER NOT NULL,          -- +받음 / -씀
  kind       TEXT    NOT NULL,          -- give | request | revoke(취소) | exchange | shop(이용권 사기) | morning(아침 미션)
  reason     TEXT    NOT NULL,
  actor      TEXT    NOT NULL,          -- 처리한 사람(member id)
  ref_id     INTEGER,                   -- requests.id (있을 때)
  created_at TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS ledger_child ON ledger(practice, child, id);

CREATE TABLE IF NOT EXISTS revocations(   -- 이미 준 점수를 취소한 기록 (원래 ledger 줄 하나당 한 번)
  ledger_id  INTEGER PRIMARY KEY,
  revoke_id  INTEGER NOT NULL,          -- 취소로 새로 적힌 ledger 줄
  actor      TEXT    NOT NULL,
  created_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS requests(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  practice   INTEGER NOT NULL DEFAULT 0,
  child      TEXT    NOT NULL,
  kind       TEXT    NOT NULL,          -- points(점수 요청) | exchange(환전 신청)
  points     INTEGER NOT NULL,
  reason     TEXT    NOT NULL DEFAULT '',
  status     TEXT    NOT NULL DEFAULT 'pending',  -- pending | approved | rejected | cancelled | revoked(승인했다가 취소)
  note       TEXT    NOT NULL DEFAULT '',
  decided_by TEXT,
  created_at TEXT    NOT NULL,
  decided_at TEXT,
  source     TEXT    NOT NULL DEFAULT ''   -- preset(칭찬 단추로 보냄) | custom(직접 써서 보냄)
);
CREATE INDEX IF NOT EXISTS requests_status ON requests(practice, status, id);

CREATE TABLE IF NOT EXISTS reasons(
  id     INTEGER PRIMARY KEY AUTOINCREMENT,
  label  TEXT    NOT NULL,
  points INTEGER NOT NULL,
  emoji  TEXT    NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  sort   INTEGER NOT NULL DEFAULT 0     -- 화면에 보이는 순서 (작을수록 위)
);

-- 칭찬 가게 물건: 부모가 화면에서 이름·그림·점수를 고친다. key 는 바뀌지 않는 이름표.
CREATE TABLE IF NOT EXISTS shop_items(
  id     INTEGER PRIMARY KEY AUTOINCREMENT,
  key    TEXT    NOT NULL DEFAULT '',
  name   TEXT    NOT NULL,
  emoji  TEXT    NOT NULL DEFAULT '',
  price  INTEGER NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  sort   INTEGER NOT NULL DEFAULT 0
);

-- 시간 제한 이벤트: 부모가 만들어 두는 틀(events)과, 아이에게 시작시킨 한 번(event_runs).
CREATE TABLE IF NOT EXISTS events(
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  name    TEXT    NOT NULL,
  emoji   TEXT    NOT NULL DEFAULT '',
  points  INTEGER NOT NULL,
  minutes INTEGER NOT NULL,
  active  INTEGER NOT NULL DEFAULT 1,
  sort    INTEGER NOT NULL DEFAULT 0
);
-- state: running(하는 중) | done(시간 안에 "다 했어요", 부모 확인 요청이 감) | expired(시간이 지남) | cancelled(부모가 그만둠)
CREATE TABLE IF NOT EXISTS event_runs(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  practice   INTEGER NOT NULL DEFAULT 0,
  child      TEXT    NOT NULL,
  name       TEXT    NOT NULL,
  emoji      TEXT    NOT NULL DEFAULT '',
  points     INTEGER NOT NULL,
  minutes    INTEGER NOT NULL,
  started_at TEXT    NOT NULL,
  ends_at    TEXT    NOT NULL,
  state      TEXT    NOT NULL DEFAULT 'running',
  closed_at  TEXT,
  request_id INTEGER
);
CREATE INDEX IF NOT EXISTS event_runs_child ON event_runs(practice, child, state, id);

-- 보물찾기: 아빠가 "시작"을 누르면 한 판(hunt)이 열리고, 그동안 스티커를 찍으면 상자(find)가 하나 생긴다.
CREATE TABLE IF NOT EXISTS hunts(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  practice   INTEGER NOT NULL DEFAULT 0,
  started_by TEXT    NOT NULL,
  started_at TEXT    NOT NULL,
  ends_at    TEXT    NOT NULL,
  ended_at   TEXT,                      -- 아빠가 일찍 끝냈을 때
  settled_at TEXT,                      -- 아빠가 점수를 확인해 적용(또는 안 함)한 때
  settled    TEXT                       -- applied | discarded
);
CREATE TABLE IF NOT EXISTS finds(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  practice   INTEGER NOT NULL DEFAULT 0,
  hunt_id    INTEGER NOT NULL,
  treasure   TEXT    NOT NULL,          -- 스티커(태그) 아이디
  device     TEXT    NOT NULL DEFAULT '',  -- 스티커를 찍은 폰
  owner      TEXT,                      -- 그 폰의 주인(알 때만). 모르면 NULL
  scanned_at TEXT    NOT NULL,
  child      TEXT,                      -- 상자를 연 아이. 아직 안 열었으면 NULL
  points     INTEGER,
  opened_at  TEXT,
  ledger_id  INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS finds_scan ON finds(hunt_id, treasure, device, scanned_at);
-- 처음 상자를 연 아이를 그 폰의 주인으로 기억해 둔다. (누구 폰인지 HA 에서 못 알아낼 때)
-- 게임(로블록스 등)에서 온 완주 신고. 같은 run 은 한 번만 받는다.
CREATE TABLE IF NOT EXISTS game_runs(
  run        TEXT PRIMARY KEY,
  created_at TEXT NOT NULL
);
-- 아침 기상 미션: 토요일만 빼고 매일 아침, 하루에 한 번. 퀴즈를 맞히고 시작한 뒤 40걸음(폰 걸음 수 센서)을 걸으면 2점이 들어간다. (걸음 수를 못 읽으면 엄마 아빠가 대신 확인)
CREATE TABLE IF NOT EXISTS morning(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  practice   INTEGER NOT NULL DEFAULT 0,
  child      TEXT    NOT NULL,
  day        TEXT    NOT NULL,          -- 한국 날짜 YYYY-MM-DD
  started_at TEXT    NOT NULL,
  done_at    TEXT,
  ledger_id  INTEGER,
  start_steps INTEGER                   -- 시작할 때 폰의 걸음 수 센서 값 (못 읽었으면 비어 있음)
);
CREATE UNIQUE INDEX IF NOT EXISTS morning_day ON morning(practice, child, day);
-- 칭찬 가게: 점수로 이용권을 산다. owned(가지고 있음) → asked("사용하기" 누름) → used(아빠가 확인함).
-- 아빠가 "다음에"를 누르면 다시 owned 로 돌아간다.
CREATE TABLE IF NOT EXISTS tickets(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  practice   INTEGER NOT NULL DEFAULT 0,
  child      TEXT    NOT NULL,
  item       TEXT    NOT NULL,          -- 가게 물건 아이디
  name       TEXT    NOT NULL,
  emoji      TEXT    NOT NULL DEFAULT '',
  price      INTEGER NOT NULL,
  state      TEXT    NOT NULL DEFAULT 'owned',   -- owned | asked | used
  bought_at  TEXT    NOT NULL,
  asked_at   TEXT,
  used_at    TEXT,
  decided_by TEXT,
  ledger_id  INTEGER
);
CREATE INDEX IF NOT EXISTS tickets_child ON tickets(practice, child, state, id);
CREATE TABLE IF NOT EXISTS morning_open(
  practice INTEGER PRIMARY KEY,
  until    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devices(
  device TEXT PRIMARY KEY,
  child  TEXT NOT NULL
);
"""

# 처음 한 번만 들어가는 예시. 진짜 항목은 가족회의에서 정해 화면에서 바꾼다.
SEED_REASONS = [
    ("아침에 잘 일어남", 1, ""),
    ("숙제", 1, ""),
    ("엄마 아빠 돕기", 1, ""),
]

# 처음 한 번만 들어가는 가게 물건. 진짜 물건과 값은 화면에서 고친다.
SEED_SHOP = [
    ("game30", "게임 30분권", "🎮", 5),
]

MAX_EVENT_MINUTES = 120   # 이벤트 제한 시간 (분)
EVENT_GRACE = 5           # "다 했어요"를 누르는 데 걸리는 통신 시간으로 봐 주는 초
EVENT_RECENT = 600        # 끝난 이벤트를 아이 화면에 보여 주는 시간(초)

MAX_POINTS = 100      # 한 번에 주거나 요청할 수 있는 최대 점수
MAX_REASON = 60       # 이유 글자 수
PRESET_WAIT = 60      # 칭찬 단추로 보내기: 한 번 보내면 이만큼(초) 기다린다
CUSTOM_WAIT = 30 * 60 # 직접 써서 보내기: 한 번 보내면 이만큼(초) 기다린다
MAX_PENDING = 10      # 아이 한 명이 쌓아 둘 수 있는 대기 요청 수
TREASURE_MIN = 1      # 보물 상자에서 나오는 점수 (이 사이에서 뽑는다)
TREASURE_MAX = 3
HUNT_DEFAULT = 30     # 보물찾기 시간(분): 기본 / 가장 짧게 / 가장 길게
HUNT_SHORTEST = 5
HUNT_LONGEST = 180
MORNING_OFF_WEEKDAY = 5    # 쉬는 요일 (월=0 … 토=5, 일=6)
MORNING_STEPS = 50         # 끝내려면 걸어야 하는 걸음 수 (시작한 뒤부터 센다)
MORNING_START = (6, 0)    # 아침 미션이 보이는 때 (한국 시간, 토요일은 쉼)
MORNING_END = (7, 30)     # 이 시각이 지나면 카드가 사라진다
MORNING_GRACE = 5 * 60     # 7시 30분 전에 시작했으면 이만큼(초) 더 끝낼 수 있다 (센서가 늦게 올라와서)
MORNING_MIN = 5 * 60      # 시작한 뒤 이만큼(초)은 지나야 끝낼 수 있다
MORNING_POINTS = 2
KST = datetime.timezone(datetime.timedelta(hours=9))
MAX_TICKETS = 5       # 아이 한 명이 가지고 있을 수 있는 이용권 수 (쓰기 전 것)
BOX_KEEP = 24 * 3600  # 스티커를 찍은 뒤 상자를 열 수 있는 시간(초)


class RuleError(Exception):
    """규칙에 어긋난 요청. 메시지는 화면에 그대로 보여 준다."""


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def wait_text(seconds):
    """남은 시간을 아이가 읽기 쉬운 말로. 예: 45초, 12분 30초"""
    seconds = max(1, int(seconds))
    minutes, rest = divmod(seconds, 60)
    if not minutes:
        return f"{rest}초"
    return f"{minutes}분" + (f" {rest}초" if rest else "")


def _parse(iso):
    """시각 글자를 시각으로. 시간대가 없으면 UTC 로 본다."""
    when = datetime.datetime.fromisoformat(iso)
    return when if when.tzinfo else when.replace(tzinfo=datetime.timezone.utc)


def _int(value, what="점수"):
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuleError(f"{what}는 숫자여야 해요.")
    return value


def _text(value, what, required=True):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise RuleError(f"{what}를 글자로 적어 주세요.")
    value = " ".join(value.split())
    if required and not value:
        raise RuleError(f"{what}를 적어 주세요.")
    if len(value) > MAX_REASON:
        raise RuleError(f"{what}는 {MAX_REASON}자까지 쓸 수 있어요.")
    return value


class Store:
    def __init__(self, path, practice=False, preset_wait=PRESET_WAIT, custom_wait=CUSTOM_WAIT, morning_wait=MORNING_MIN, morning_anytime=False, morning_extra=None):
        self.practice = 1 if practice else 0
        self.waits = {"preset": max(0, int(preset_wait)), "custom": max(0, int(custom_wait))}
        self.morning_tag = False    # True 면 아침 미션을 끝내려면 NFC 스티커를 찍어야 한다 (설정 morning_tag)
        self.morning_tag_place = "" # 스티커가 붙은 곳 (화면에 보여 주는 말)
        self.tag_reader = None      # 아이 id 를 받아 그 아이 폰이 스티커를 마지막으로 찍은 때(datetime), 안 찍었으면 False, 못 읽으면 None
        self.steps_reader = None    # 아이 id 를 받아 폰의 걸음 수 센서 값(정수)을 돌려주는 함수. 못 읽으면 None
        self.morning_extra = morning_extra    # 그날만: 이 시각(한국 시간, datetime)까지 아침 미션을 연다
        self.morning_anytime = bool(morning_anytime)    # 시험용: 요일·시간 상관없이 아침 미션을 연다
        self.morning_wait = max(0, int(morning_wait))    # 아침 미션을 시작한 뒤 끝낼 수 있을 때까지(초)
        self.clock = lambda: datetime.datetime.now(datetime.timezone.utc)   # 검사에서 시계를 바꿔 끼울 수 있게
        # 보물 상자 점수 뽑기. 검사에서 정해진 값으로 바꿔 끼울 수 있게 따로 둔다.
        self.roll = lambda: TREASURE_MIN + secrets.randbelow(TREASURE_MAX - TREASURE_MIN + 1)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        # 예전 버전의 표에는 순서 칸이 없다. 있던 항목은 만든 순서 그대로 둔다.
        columns = [r["name"] for r in self.db.execute("PRAGMA table_info(reasons)")]
        if "source" not in [r["name"] for r in self.db.execute("PRAGMA table_info(requests)")]:
            self.db.execute("ALTER TABLE requests ADD COLUMN source TEXT NOT NULL DEFAULT ''")
        if "start_steps" not in [r["name"] for r in self.db.execute("PRAGMA table_info(morning)")]:
            self.db.execute("ALTER TABLE morning ADD COLUMN start_steps INTEGER")
        if "settled_at" not in [r["name"] for r in self.db.execute("PRAGMA table_info(hunts)")]:
            self.db.execute("ALTER TABLE hunts ADD COLUMN settled_at TEXT")
            self.db.execute("ALTER TABLE hunts ADD COLUMN settled TEXT")
            # 점수가 바로 쌓이던 예전 판은 이미 끝난 것으로 본다.
            self.db.execute("UPDATE hunts SET settled_at=COALESCE(ended_at, ends_at), settled='applied'")
        if "sort" not in columns:
            self.db.execute("ALTER TABLE reasons ADD COLUMN sort INTEGER NOT NULL DEFAULT 0")
        with self._tx():
            # 예전 버전이 넣어 둔 항목 이름 끝의 "(예시)" 꼬리표를 뗀다.
            self.db.execute(
                "UPDATE reasons SET label = TRIM(REPLACE(label, '(예시)', '')) WHERE label LIKE '%(예시)%'"
            )
            # 예전에는 돈으로 바꾼 줄에 "환전"이라고 적었다. 쉬운 말로 맞춘다.
            self.db.execute("UPDATE ledger SET reason='돈으로 바꿈' WHERE kind='exchange' AND reason='환전'")
            if self.db.execute("SELECT COUNT(*) FROM reasons").fetchone()[0] == 0:
                self.db.executemany(
                    "INSERT INTO reasons(label, points, emoji) VALUES (?,?,?)", SEED_REASONS
                )
            self.db.execute("UPDATE reasons SET sort = id WHERE sort = 0")
            if self.db.execute("SELECT COUNT(*) FROM shop_items").fetchone()[0] == 0:
                for n, (key, name, emoji, price) in enumerate(SEED_SHOP, 1):
                    self.db.execute(
                        "INSERT INTO shop_items(key, name, emoji, price, sort) VALUES (?,?,?,?,?)",
                        (key, name, emoji, price, n))

    # -- 내부 도구 ---------------------------------------------------------
    def _tx(self):
        store = self

        class _Tx:
            def __enter__(self):
                store.lock.acquire()
                store.db.execute("BEGIN IMMEDIATE")

            def __exit__(self, exc_type, exc, tb):
                try:
                    store.db.execute("ROLLBACK" if exc_type else "COMMIT")
                finally:
                    store.lock.release()
                return False

        return _Tx()

    def _rows(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _one(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchone()[0]

    # -- 조회 ---------------------------------------------------------------
    def balance(self, child):
        return self._one(
            "SELECT COALESCE(SUM(points),0) FROM ledger WHERE practice=? AND child=?",
            (self.practice, child),
        )

    def reserved(self, child):
        """환전 신청해 두고 아직 받지 않은 점수."""
        return self._one(
            "SELECT COALESCE(SUM(points),0) FROM requests "
            "WHERE practice=? AND child=? AND kind='exchange' AND status='pending'",
            (self.practice, child),
        )

    def history(self, child=None, limit=50):
        sql = ("SELECT l.id, l.child, l.points, l.kind, l.reason, l.actor, l.created_at, "
               "(r.ledger_id IS NOT NULL) AS revoked FROM ledger l "
               "LEFT JOIN revocations r ON r.ledger_id = l.id WHERE l.practice=?")
        args = [self.practice]
        if child:
            sql += " AND l.child=?"
            args.append(child)
        return self._rows(sql + " ORDER BY l.id DESC LIMIT ?", args + [limit])

    def pending(self, child=None):
        sql = (
            "SELECT id, child, kind, points, reason, created_at FROM requests "
            "WHERE practice=? AND status='pending'"
        )
        args = [self.practice]
        if child:
            sql += " AND child=?"
            args.append(child)
        return self._rows(sql + " ORDER BY id", args)

    def recent_decisions(self, child, limit=5):
        """아이 화면용: 최근에 승인/거절된 내 요청."""
        return self._rows(
            "SELECT id, kind, points, reason, status, note, decided_at FROM requests "
            "WHERE practice=? AND child=? AND status IN ('approved','rejected') "
            "ORDER BY decided_at DESC, id DESC LIMIT ?",
            (self.practice, child, limit),
        )

    def reasons(self):
        return self._rows("SELECT id, label, points, emoji FROM reasons WHERE active=1 ORDER BY sort, id")

    # -- 점수 주기 (부모) ----------------------------------------------------
    def give(self, child, points, reason, actor, allow_minus=False):
        points = _int(points)
        reason = _text(reason, "이유")
        if points == 0 or abs(points) > MAX_POINTS:
            raise RuleError(f"점수는 1점부터 {MAX_POINTS}점까지 줄 수 있어요.")
        if points < 0 and not allow_minus:
            raise RuleError("점수를 깎는 기능은 꺼져 있어요.")
        with self._tx():
            self.db.execute(
                "INSERT INTO ledger(practice, child, points, kind, reason, actor, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (self.practice, child, points, "give", reason, actor, _now()),
            )
            return self.balance(child)

    def give_presets(self, child, reason_ids, actor):
        """칭찬 단추를 골라서 주기. 고른 단추 하나마다 내역 한 줄이 된다. 준 것들을 돌려준다."""
        if not isinstance(reason_ids, list) or not reason_ids:
            raise RuleError("칭찬 단추를 하나 이상 골라 주세요.")
        ids = [_int(i, "번호") for i in reason_ids]
        if len(set(ids)) != len(ids):
            raise RuleError("같은 단추는 한 번만 고를 수 있어요.")
        with self._tx():
            known = {r["id"]: r for r in self.reasons()}
            if any(i not in known for i in ids):
                raise RuleError("없어진 단추가 있어요. 다시 골라 주세요.")
            given, now = [], _now()
            for i in ids:
                r = known[i]
                self.db.execute(
                    "INSERT INTO ledger(practice, child, points, kind, reason, actor, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (self.practice, child, r["points"], "give", r["label"], actor, now),
                )
                given.append({"points": r["points"], "reason": r["label"], "balance": self.balance(child)})
            return given

    # -- 요청 (아이) ---------------------------------------------------------
    def cooldown(self, child):
        """다시 보낼 수 있을 때까지 남은 시간(초). 지운(안 보낼래요) 것도 보낸 것으로 센다."""
        left = {}
        for source, wait in self.waits.items():
            last = self.db.execute(
                "SELECT MAX(created_at) FROM requests WHERE practice=? AND child=? AND kind='points' AND source=?",
                (self.practice, child, source),
            ).fetchone()[0]
            remain = 0
            if last and wait:
                passed = (self.clock() - datetime.datetime.fromisoformat(last)).total_seconds()
                remain = max(0, int(wait - passed + 0.999))
            left[source] = remain
        return left

    def _stamp(self):
        return self.clock().isoformat(timespec="seconds")

    def create_preset_requests(self, child, reason_ids):
        """칭찬 단추를 골라서 보내기. 고른 단추 하나마다 요청 한 건이 된다."""
        if not isinstance(reason_ids, list) or not reason_ids:
            raise RuleError("칭찬 단추를 하나 이상 골라 주세요.")
        ids = [_int(i, "번호") for i in reason_ids]
        if len(set(ids)) != len(ids):
            raise RuleError("같은 단추는 한 번만 고를 수 있어요.")
        with self._tx():
            known = {r["id"]: r for r in self.reasons()}
            if any(i not in known for i in ids):
                raise RuleError("없어진 단추가 있어요. 다시 골라 주세요.")
            remain = self.cooldown(child)["preset"]
            if remain:
                raise RuleError(f"방금 보냈어요. {wait_text(remain)} 뒤에 또 보낼 수 있어요.")
            room = MAX_PENDING - len(self.pending(child))
            if room <= 0:
                raise RuleError("보낸 게 너무 많아요. 엄마 아빠 답을 먼저 기다려요.")
            if len(ids) > room:
                raise RuleError(f"지금은 {room}개까지만 보낼 수 있어요. 엄마 아빠 답을 먼저 기다려요.")
            made, now = [], self._stamp()
            for i in ids:
                r = known[i]
                cur = self.db.execute(
                    "INSERT INTO requests(practice, child, kind, points, reason, created_at, source) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (self.practice, child, "points", r["points"], r["label"], now, "preset"),
                )
                made.append({"id": cur.lastrowid, "child": child, "kind": "points",
                             "points": r["points"], "reason": r["label"]})
            return made

    def create_request(self, child, kind, points, reason=""):
        points = _int(points)
        if kind not in ("points", "exchange"):
            raise RuleError("무슨 말인지 모르겠어요.")
        with self._tx():
            if len(self.pending(child)) >= MAX_PENDING:
                raise RuleError("보낸 게 너무 많아요. 엄마 아빠 답을 먼저 기다려요.")
            if kind == "points":
                reason = _text(reason, "이유")
                if not 1 <= points <= MAX_POINTS:
                    raise RuleError(f"점수는 1점부터 {MAX_POINTS}점까지 달라고 할 수 있어요.")
                remain = self.cooldown(child)["custom"]
                if remain:
                    raise RuleError(f"직접 쓰는 건 30분에 한 번이에요. {wait_text(remain)} 뒤에 또 보낼 수 있어요."
                                    if self.waits["custom"] == CUSTOM_WAIT else
                                    f"방금 보냈어요. {wait_text(remain)} 뒤에 또 보낼 수 있어요.")
            else:
                reason = ""
                available = self.balance(child) - self.reserved(child)
                if points < 1:
                    raise RuleError("1점부터 돈으로 바꿀 수 있어요.")
                if points > available:
                    raise RuleError(f"지금 돈으로 바꿀 수 있는 점수는 {max(available, 0)}점이에요.")
            cur = self.db.execute(
                "INSERT INTO requests(practice, child, kind, points, reason, created_at, source) "
                "VALUES (?,?,?,?,?,?,?)",
                (self.practice, child, kind, points, reason, self._stamp(), "custom" if kind == "points" else ""),
            )
            return {"id": cur.lastrowid, "child": child, "kind": kind, "points": points, "reason": reason}

    def game_points_today(self, child):
        """오늘(한국 날짜) 게임으로 받았거나 기다리는 점수 합. 엄마 아빠가 거절했거나 지운 것은 세지 않는다."""
        today = self.clock().astimezone(KST).date()
        total = 0
        for row in self.db.execute(
            "SELECT points, created_at FROM requests WHERE practice=? AND child=? AND source='game' "
            "AND status IN ('pending','approved')", (self.practice, child)):
            try:
                day = datetime.datetime.fromisoformat(row[1]).astimezone(KST).date()
            except ValueError:
                continue
            if day == today:
                total += row[0]
        return total

    def report_game(self, child, game, run, points=1, event="clear", daily_limit=None):
        """게임 신호(완주, 코인 1,000개, 신기록, 동물 잡기 라운드)를 아빠 승인 대기 요청으로 만든다. 같은 run 이면 None (이미 받음).
        daily_limit 이 있으면 하루(한국 날짜)에 게임으로 받는 점수를 그만큼까지만 만든다. 넘으면 {"capped": True}."""
        game = _text(game, "게임 이름")
        run = str(run or "").strip()
        if not run or len(run) > 80:
            raise RuleError("run 값이 없거나 너무 길어요.")
        with self._tx():
            if self.db.execute("SELECT 1 FROM game_runs WHERE run=?", (run,)).fetchone():
                return None
            if daily_limit is not None and self.game_points_today(child) + points > daily_limit:
                return {"capped": True, "child": child, "points": 0, "limit": daily_limit}
            if len(self.pending(child)) >= MAX_PENDING:
                raise RuleError("보낸 게 너무 많아요. 엄마 아빠 답을 먼저 기다려요.")
            reason = {
                "coin1000": f"🪙 {game} 코인 1,000개 모음",
                "record": f"⏱️ {game} 신기록",
                "animal": f"🐾 {game} 동물 잡기 라운드",
            }.get(event, f"🎮 {game} 완주")
            self.db.execute("INSERT INTO game_runs(run, created_at) VALUES (?,?)", (run, _now()))
            cur = self.db.execute(
                "INSERT INTO requests(practice, child, kind, points, reason, created_at, source) "
                "VALUES (?,?,?,?,?,?,?)",
                (self.practice, child, "points", points, reason, self._stamp(), "game"))
            return {"id": cur.lastrowid, "child": child, "kind": "points", "points": points, "reason": reason}

    def cancel_request(self, req_id, child):
        with self._tx():
            cur = self.db.execute(
                "UPDATE requests SET status='cancelled', decided_at=? "
                "WHERE id=? AND practice=? AND child=? AND status='pending'",
                (_now(), _int(req_id, "번호"), self.practice, child),
            )
            if cur.rowcount == 0:
                raise RuleError("지울 수 있는 게 없어요.")

    # -- 승인/거절 (부모) ----------------------------------------------------
    def decide(self, req_id, approve, actor, note=""):
        note = _text(note, "메모", required=False)
        with self._tx():
            row = self.db.execute(
                "SELECT * FROM requests WHERE id=? AND practice=? AND status='pending'",
                (_int(req_id, "번호"), self.practice),
            ).fetchone()
            if row is None:
                raise RuleError("벌써 답했거나 없는 거예요.")
            req = dict(row)
            if approve:
                if req["kind"] == "points":
                    delta, kind, reason = req["points"], "request", req["reason"]
                else:
                    if self.balance(req["child"]) < req["points"]:
                        raise RuleError("점수가 모자라서 돈으로 바꿀 수 없어요.")
                    delta, kind, reason = -req["points"], "exchange", "돈으로 바꿈"
                self.db.execute(
                    "INSERT INTO ledger(practice, child, points, kind, reason, actor, ref_id, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (self.practice, req["child"], delta, kind, reason, actor, req["id"], _now()),
                )
            self.db.execute(
                "UPDATE requests SET status=?, note=?, decided_by=?, decided_at=? WHERE id=?",
                ("approved" if approve else "rejected", note, actor, _now(), req["id"]),
            )
            req["approved"] = bool(approve)
            req["note"] = note
            req["balance"] = self.balance(req["child"])
            return req

    def revoke(self, ledger_id, actor):
        """이미 받은 점수(승인한 요청, 직접 준 점수)를 취소한다. 지우지 않고 '-점수' 줄을 새로 적어 기록을 남긴다.
        이미 써서 점수가 모자라도 취소할 수 있다(잔액이 0보다 작아질 수 있음)."""
        with self._tx():
            row = self.db.execute(
                "SELECT * FROM ledger WHERE id=? AND practice=?",
                (_int(ledger_id, "번호"), self.practice),
            ).fetchone()
            if row is None or row["kind"] not in ("request", "give") or row["points"] <= 0:
                raise RuleError("취소할 수 있는 내역이 아니에요.")
            if self.db.execute("SELECT 1 FROM revocations WHERE ledger_id=?", (row["id"],)).fetchone():
                raise RuleError("벌써 취소했어요.")
            reason = "취소: " + row["reason"]
            cur = self.db.execute(
                "INSERT INTO ledger(practice, child, points, kind, reason, actor, ref_id, created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (self.practice, row["child"], -row["points"], "revoke", reason, actor, row["ref_id"], _now()),
            )
            self.db.execute(
                "INSERT INTO revocations(ledger_id, revoke_id, actor, created_at) VALUES (?,?,?,?)",
                (row["id"], cur.lastrowid, actor, _now()),
            )
            if row["kind"] == "request" and row["ref_id"]:
                self.db.execute(
                    "UPDATE requests SET status='revoked' WHERE id=? AND practice=? AND status='approved'",
                    (row["ref_id"], self.practice),
                )
            return {"child": row["child"], "points": -row["points"], "reason": row["reason"],
                    "balance": self.balance(row["child"])}

    # -- 칭찬 항목 (부모) ----------------------------------------------------
    def _reason_fields(self, label, points, emoji):
        label = _text(label, "단추 이름")
        points = _int(points)
        emoji = _text(emoji, "그림", required=False)[:8]
        if not 1 <= points <= MAX_POINTS:
            raise RuleError(f"점수는 1점부터 {MAX_POINTS}점까지 정할 수 있어요.")
        return label, points, emoji

    def add_reason(self, label, points, emoji=""):
        label, points, emoji = self._reason_fields(label, points, emoji)
        with self._tx():
            last = self.db.execute("SELECT COALESCE(MAX(sort),0) FROM reasons").fetchone()[0]
            self.db.execute(
                "INSERT INTO reasons(label, points, emoji, sort) VALUES (?,?,?,?)",
                (label, points, emoji, last + 1),
            )

    def update_reason(self, reason_id, label, points, emoji=""):
        """항목의 이름·점수·그림을 고친다. 이미 준 점수의 내역은 바뀌지 않는다."""
        reason_id = _int(reason_id, "번호")
        label, points, emoji = self._reason_fields(label, points, emoji)
        with self._tx():
            cur = self.db.execute(
                "UPDATE reasons SET label=?, points=?, emoji=? WHERE id=? AND active=1",
                (label, points, emoji, reason_id),
            )
            if cur.rowcount == 0:
                raise RuleError("그 단추를 찾지 못했어요.")

    def move_reason(self, reason_id, direction):
        """항목을 한 칸 위(up)나 아래(down)로 옮긴다. 맨 끝에서는 그대로 둔다."""
        reason_id = _int(reason_id, "번호")
        if direction not in ("up", "down"):
            raise RuleError("위나 아래로만 옮길 수 있어요.")
        with self._tx():
            ids = [r["id"] for r in self.db.execute(
                "SELECT id FROM reasons WHERE active=1 ORDER BY sort, id")]
            if reason_id not in ids:
                raise RuleError("그 단추를 찾지 못했어요.")
            here = ids.index(reason_id)
            there = here - 1 if direction == "up" else here + 1
            if 0 <= there < len(ids):
                ids[here], ids[there] = ids[there], ids[here]
            self.db.executemany(
                "UPDATE reasons SET sort=? WHERE id=?", [(n, rid) for n, rid in enumerate(ids, 1)]
            )

    def delete_reason(self, reason_id):
        with self._tx():
            self.db.execute("UPDATE reasons SET active=0 WHERE id=?", (_int(reason_id, "번호"),))

    # -- 칭찬 가게 물건 (부모) -------------------------------------------------
    def shop(self):
        """가게에 있는 물건 목록 (화면 순서대로)."""
        return self._rows("SELECT key, name, emoji, price FROM shop_items WHERE active=1 ORDER BY sort, id")

    def shop_item(self, key):
        """이름표(key)로 가게 물건 하나를 찾는다. 없으면 None."""
        if not isinstance(key, str):
            return None
        rows = self._rows("SELECT key, name, emoji, price FROM shop_items WHERE active=1 AND key=?", (key,))
        return rows[0] if rows else None

    def _shop_fields(self, name, price, emoji):
        name = _text(name, "이용권 이름")
        price = _int(price, "점수")
        emoji = _text(emoji, "그림", required=False)[:8]
        if not 1 <= price <= MAX_POINTS:
            raise RuleError(f"점수는 1점부터 {MAX_POINTS}점까지 정할 수 있어요.")
        return name, price, emoji

    def add_shop_item(self, name, price, emoji=""):
        name, price, emoji = self._shop_fields(name, price, emoji)
        with self._tx():
            last = self.db.execute("SELECT COALESCE(MAX(sort),0) FROM shop_items").fetchone()[0]
            cur = self.db.execute(
                "INSERT INTO shop_items(name, emoji, price, sort) VALUES (?,?,?,?)", (name, emoji, price, last + 1))
            self.db.execute("UPDATE shop_items SET key=? WHERE id=?", (f"item{cur.lastrowid}", cur.lastrowid))

    def update_shop_item(self, key, name, price, emoji=""):
        """물건의 이름·점수·그림을 고친다. 이미 산 이용권과 점수 일기는 바뀌지 않는다."""
        name, price, emoji = self._shop_fields(name, price, emoji)
        with self._tx():
            cur = self.db.execute(
                "UPDATE shop_items SET name=?, price=?, emoji=? WHERE key=? AND active=1", (name, price, emoji, key))
            if cur.rowcount == 0:
                raise RuleError("그 이용권을 찾지 못했어요.")

    def move_shop_item(self, key, direction):
        """물건을 한 칸 위(up)나 아래(down)로 옮긴다. 맨 끝에서는 그대로 둔다."""
        if direction not in ("up", "down"):
            raise RuleError("위나 아래로만 옮길 수 있어요.")
        with self._tx():
            ids = [r["id"] for r in self.db.execute("SELECT id FROM shop_items WHERE active=1 ORDER BY sort, id")]
            row = self.db.execute("SELECT id FROM shop_items WHERE active=1 AND key=?", (key,)).fetchone()
            if row is None:
                raise RuleError("그 이용권을 찾지 못했어요.")
            here = ids.index(row["id"])
            there = here - 1 if direction == "up" else here + 1
            if 0 <= there < len(ids):
                ids[here], ids[there] = ids[there], ids[here]
            self.db.executemany("UPDATE shop_items SET sort=? WHERE id=?", [(n, i) for n, i in enumerate(ids, 1)])

    def delete_shop_item(self, key):
        """가게에서 물건을 내린다. 아이가 이미 산 이용권은 그대로 쓸 수 있다."""
        with self._tx():
            cur = self.db.execute("UPDATE shop_items SET active=0 WHERE key=? AND active=1", (key,))
            if cur.rowcount == 0:
                raise RuleError("그 이용권을 찾지 못했어요.")

    # -- 시간 제한 이벤트 -------------------------------------------------------
    def events(self):
        """부모가 만들어 둔 이벤트 틀 (화면 순서대로)."""
        return self._rows("SELECT id, name, emoji, points, minutes FROM events WHERE active=1 ORDER BY sort, id")

    def _event_fields(self, name, points, minutes, emoji):
        name = _text(name, "이벤트 이름")
        points = _int(points)
        minutes = _int(minutes, "시간")
        emoji = _text(emoji, "그림", required=False)[:8]
        if not 1 <= points <= MAX_POINTS:
            raise RuleError(f"점수는 1점부터 {MAX_POINTS}점까지 정할 수 있어요.")
        if not 1 <= minutes <= MAX_EVENT_MINUTES:
            raise RuleError(f"제한 시간은 1분부터 {MAX_EVENT_MINUTES}분까지 정할 수 있어요.")
        return name, points, minutes, emoji

    def add_event(self, name, points, minutes, emoji=""):
        name, points, minutes, emoji = self._event_fields(name, points, minutes, emoji)
        with self._tx():
            last = self.db.execute("SELECT COALESCE(MAX(sort),0) FROM events").fetchone()[0]
            self.db.execute("INSERT INTO events(name, emoji, points, minutes, sort) VALUES (?,?,?,?,?)",
                            (name, emoji, points, minutes, last + 1))

    def update_event(self, event_id, name, points, minutes, emoji=""):
        """이벤트 틀을 고친다. 이미 시작한 것과 점수 내역은 바뀌지 않는다."""
        event_id = _int(event_id, "번호")
        name, points, minutes, emoji = self._event_fields(name, points, minutes, emoji)
        with self._tx():
            cur = self.db.execute("UPDATE events SET name=?, emoji=?, points=?, minutes=? WHERE id=? AND active=1",
                                  (name, emoji, points, minutes, event_id))
            if cur.rowcount == 0:
                raise RuleError("그 이벤트를 찾지 못했어요.")

    def move_event(self, event_id, direction):
        event_id = _int(event_id, "번호")
        if direction not in ("up", "down"):
            raise RuleError("위나 아래로만 옮길 수 있어요.")
        with self._tx():
            ids = [r["id"] for r in self.db.execute("SELECT id FROM events WHERE active=1 ORDER BY sort, id")]
            if event_id not in ids:
                raise RuleError("그 이벤트를 찾지 못했어요.")
            here = ids.index(event_id)
            there = here - 1 if direction == "up" else here + 1
            if 0 <= there < len(ids):
                ids[here], ids[there] = ids[there], ids[here]
            self.db.executemany("UPDATE events SET sort=? WHERE id=?", [(n, i) for n, i in enumerate(ids, 1)])

    def delete_event(self, event_id):
        with self._tx():
            cur = self.db.execute("UPDATE events SET active=0 WHERE id=? AND active=1", (_int(event_id, "번호"),))
            if cur.rowcount == 0:
                raise RuleError("그 이벤트를 찾지 못했어요.")

    def _expire_runs(self):
        """제한 시간이 지난 이벤트를 "시간이 지남"으로 바꾼다."""
        limit = (self.clock() - datetime.timedelta(seconds=EVENT_GRACE)).isoformat(timespec="seconds")
        self.db.execute(
            "UPDATE event_runs SET state='expired', closed_at=ends_at WHERE practice=? AND state='running' AND ends_at<?",
            (self.practice, limit))

    def start_event(self, event_id, child_ids):
        """부모가 고른 아이들에게 이벤트를 시작시킨다. 이미 하는 중인 아이가 있으면 아무도 시작하지 않는다."""
        event_id = _int(event_id, "번호")
        if not isinstance(child_ids, list) or not child_ids:
            raise RuleError("누구에게 시킬지 골라 주세요.")
        with self._tx():
            self._expire_runs()
            ev = self.db.execute("SELECT * FROM events WHERE id=? AND active=1", (event_id,)).fetchone()
            if ev is None:
                raise RuleError("그 이벤트를 찾지 못했어요.")
            for child in child_ids:
                if self.db.execute("SELECT 1 FROM event_runs WHERE practice=? AND child=? AND state='running'",
                                   (self.practice, child)).fetchone():
                    raise RuleError("이미 이벤트를 하고 있는 아이가 있어요. 끝나거나 그만둔 뒤에 시작해요.")
            now = self.clock()
            ends = (now + datetime.timedelta(minutes=ev["minutes"])).isoformat(timespec="seconds")
            made = []
            for child in child_ids:
                cur = self.db.execute(
                    "INSERT INTO event_runs(practice, child, name, emoji, points, minutes, started_at, ends_at) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (self.practice, child, ev["name"], ev["emoji"], ev["points"], ev["minutes"],
                     now.isoformat(timespec="seconds"), ends))
                made.append({"id": cur.lastrowid, "child": child, "name": ev["name"], "emoji": ev["emoji"],
                             "points": ev["points"], "minutes": ev["minutes"]})
            return made

    def finish_event(self, child, run_id):
        """아이가 "다 했어요"를 누른다. 시간 안이면 부모에게 확인 요청이 간다."""
        run_id = _int(run_id, "번호")
        with self._tx():
            self._expire_runs()
            row = self.db.execute(
                "SELECT * FROM event_runs WHERE id=? AND practice=? AND child=?",
                (run_id, self.practice, child)).fetchone()
            if row is None:
                raise RuleError("그 이벤트를 찾지 못했어요.")
            if row["state"] == "expired":
                raise RuleError("시간이 지났어요. 다음에 또 해 봐요!")
            if row["state"] != "running":
                raise RuleError("벌써 끝난 이벤트예요.")
            if len(self.pending(child)) >= MAX_PENDING:
                raise RuleError("보낸 게 너무 많아요. 엄마 아빠 답을 먼저 기다려요.")
            reason = f"{row['emoji']} {row['name']}".strip() + " (시간 안에 했어요)"
            cur = self.db.execute(
                "INSERT INTO requests(practice, child, kind, points, reason, created_at, source) "
                "VALUES (?,?,?,?,?,?,?)",
                (self.practice, child, "points", row["points"], reason, self._stamp(), "event"))
            self.db.execute("UPDATE event_runs SET state='done', closed_at=?, request_id=? WHERE id=?",
                            (self._stamp(), cur.lastrowid, run_id))
            return {"id": cur.lastrowid, "child": child, "points": row["points"], "reason": reason}

    def cancel_event(self, run_id):
        """부모가 하는 중인 이벤트를 그만두게 한다."""
        with self._tx():
            self._expire_runs()
            cur = self.db.execute(
                "UPDATE event_runs SET state='cancelled', closed_at=? WHERE id=? AND practice=? AND state='running'",
                (self._stamp(), _int(run_id, "번호"), self.practice))
            if cur.rowcount == 0:
                raise RuleError("하는 중인 이벤트가 아니에요.")

    def _run_view(self, row):
        left = max(0, int((datetime.datetime.fromisoformat(row["ends_at"]) - self.clock()).total_seconds()))
        return {"id": row["id"], "child": row["child"], "name": row["name"], "emoji": row["emoji"],
                "points": row["points"], "minutes": row["minutes"], "state": row["state"],
                "left": left if row["state"] == "running" else 0}

    def event_runs(self):
        """부모 화면용: 지금 아이들이 하고 있는 이벤트."""
        with self.lock:
            self._expire_runs()
            rows = self.db.execute(
                "SELECT * FROM event_runs WHERE practice=? AND state='running' ORDER BY id", (self.practice,)).fetchall()
            return [self._run_view(r) for r in rows]

    def event_info(self, child):
        """아이 화면용: 하는 중인 이벤트(run)와, 방금 끝난 이벤트(recent: 시간 안에 했거나 시간이 지난 것)."""
        with self.lock:
            self._expire_runs()
            run = self.db.execute(
                "SELECT * FROM event_runs WHERE practice=? AND child=? AND state='running' ORDER BY id DESC LIMIT 1",
                (self.practice, child)).fetchone()
            since = (self.clock() - datetime.timedelta(seconds=EVENT_RECENT)).isoformat(timespec="seconds")
            last = self.db.execute(
                "SELECT * FROM event_runs WHERE practice=? AND child=? AND state IN ('done','expired') AND closed_at>=? "
                "ORDER BY id DESC LIMIT 1", (self.practice, child, since)).fetchone()
            return {"run": self._run_view(run) if run else None, "recent": self._run_view(last) if last else None}

    # -- 보물찾기 -----------------------------------------------------------
    def hunt(self):
        """지금 열려 있는 보물찾기 (없거나 시간이 다 됐으면 None). left 는 남은 초."""
        rows = self._rows(
            "SELECT * FROM hunts WHERE practice=? AND ended_at IS NULL ORDER BY id DESC LIMIT 1", (self.practice,))
        if not rows:
            return None
        left = (_parse(rows[0]["ends_at"]) - self.clock()).total_seconds()
        if left <= 0:
            return None
        rows[0]["left"] = int(left + 0.999)
        return rows[0]

    def latest_hunt(self):
        rows = self._rows("SELECT * FROM hunts WHERE practice=? ORDER BY id DESC LIMIT 1", (self.practice,))
        return rows[0] if rows else None

    def start_hunt(self, actor, minutes=HUNT_DEFAULT):
        minutes = _int(minutes, "시간")
        if not HUNT_SHORTEST <= minutes <= HUNT_LONGEST:
            raise RuleError(f"보물찾기는 {HUNT_SHORTEST}분부터 {HUNT_LONGEST}분까지 정할 수 있어요.")
        with self._tx():
            if self.hunt():
                raise RuleError("지금 보물찾기를 하고 있어요.")
            if self.review():
                raise RuleError("지난 보물찾기 점수를 먼저 확인해 주세요.")
            now = self.clock()
            # 시간이 다 돼서 저절로 끝난 판은 끝난 것으로 적어 둔다.
            self.db.execute("UPDATE hunts SET ended_at=ends_at WHERE practice=? AND ended_at IS NULL", (self.practice,))
            # 점수가 없는 판은 확인할 것이 없으니 끝난 것으로 적어 둔다.
            self.db.execute("UPDATE hunts SET settled_at=?, settled='discarded' WHERE practice=? AND settled_at IS NULL",
                            (self._stamp(), self.practice))
            ends = now + datetime.timedelta(minutes=minutes)
            cur = self.db.execute(
                "INSERT INTO hunts(practice, started_by, started_at, ends_at) VALUES (?,?,?,?)",
                (self.practice, actor, now.isoformat(timespec="seconds"), ends.isoformat(timespec="seconds")))
            return {"id": cur.lastrowid, "minutes": minutes}

    def end_hunt(self):
        with self._tx():
            hunt = self.hunt()
            if hunt is None:
                raise RuleError("지금 하는 보물찾기가 없어요.")
            self.db.execute("UPDATE hunts SET ended_at=? WHERE id=?", (self._stamp(), hunt["id"]))
            return hunt

    def _device_child(self, device):
        if not device:
            return None
        row = self.db.execute("SELECT child FROM devices WHERE device=?", (device,)).fetchone()
        return row[0] if row else None

    def record_scan(self, treasure, device, scanned_at, owner=None):
        """스티커를 찍었다는 신호를 받았다. 보물찾기 시간 안이면 열어 볼 상자가 하나 생긴다.

        owner: 그 폰이 누구 것인지 알 때 그 아이. 모르면 None (처음 연 아이의 폰으로 기억한다).
        생긴 상자를 돌려주고, 시간 밖이거나 이미 찾은 보물이면 None 을 돌려준다.
        """
        with self._tx():
            hunt = self.hunt()
            if hunt is None:
                return None
            try:
                when = _parse(scanned_at)
            except (TypeError, ValueError):
                return None
            if not _parse(hunt["started_at"]) <= when <= _parse(hunt["ends_at"]):
                return None
            device = str(device or "")
            owner = owner or self._device_child(device)
            if owner:
                seen = self.db.execute(
                    "SELECT 1 FROM finds WHERE hunt_id=? AND treasure=? AND (owner=? OR child=?)",
                    (hunt["id"], treasure, owner, owner)).fetchone()
            elif device:
                seen = self.db.execute(
                    "SELECT 1 FROM finds WHERE hunt_id=? AND treasure=? AND device=?",
                    (hunt["id"], treasure, device)).fetchone()
            else:
                seen = None
            if seen:
                return None
            try:
                cur = self.db.execute(
                    "INSERT INTO finds(practice, hunt_id, treasure, device, owner, scanned_at) VALUES (?,?,?,?,?,?)",
                    (self.practice, hunt["id"], treasure, device, owner, scanned_at))
            except sqlite3.IntegrityError:
                return None      # 같은 신호를 두 번 받았다
            return {"id": cur.lastrowid, "hunt_id": hunt["id"], "treasure": treasure, "device": device, "owner": owner}

    def already(self, treasure, device, scanned_at, owner=None):
        """이 신호가 "이미 찾은 보물을 또 찍은 것"인지. (보물찾기 시간 안이고, 이 아이가 이미 상자를 받았을 때)"""
        hunt = self.hunt()
        if hunt is None:
            return False
        try:
            when = _parse(scanned_at)
        except (TypeError, ValueError):
            return False
        if not _parse(hunt["started_at"]) <= when <= _parse(hunt["ends_at"]):
            return False
        owner = owner or self._device_child(device)
        if not owner:
            return False
        return self.db.execute(
            "SELECT 1 FROM finds WHERE hunt_id=? AND treasure=? AND (owner=? OR child=?)",
            (hunt["id"], treasure, owner, owner)).fetchone() is not None

    def boxes(self, child):
        """이 아이가 지금 열어 볼 수 있는 상자."""
        floor = self.clock() - datetime.timedelta(seconds=BOX_KEEP)
        rows = self._rows(
            "SELECT f.id, f.hunt_id, f.treasure, f.scanned_at, f.owner, f.device FROM finds f "
            "WHERE f.practice=? AND f.child IS NULL "
            "AND f.hunt_id IN (SELECT id FROM hunts WHERE settled_at IS NULL) "
            "AND NOT EXISTS (SELECT 1 FROM finds g WHERE g.hunt_id=f.hunt_id AND g.treasure=f.treasure AND g.child=?) "
            "ORDER BY f.id", (self.practice, child))
        mine = []
        for r in rows:
            if _parse(r["scanned_at"]) < floor:
                continue
            other = r["owner"] or self._device_child(r["device"])
            if other and other != child:
                continue
            # mine: 이 아이 폰으로 찍은 게 확실한 상자 (앱이 알아서 열어 줘도 되는 것)
            mine.append({"id": r["id"], "treasure": r["treasure"], "scanned_at": r["scanned_at"], "mine": bool(other)})
        return mine

    def opened(self, child, hunt_id):
        """이 판에서 이 아이가 상자를 연 보물(스티커 아이디)들."""
        return [r["treasure"] for r in self._rows(
            "SELECT treasure FROM finds WHERE hunt_id=? AND child=? ORDER BY id", (hunt_id, child))]

    def finds(self, hunt_id):
        """한 판에서 찍힌 스티커 기록 (엄마 아빠용)."""
        return self._rows(
            "SELECT id, treasure, owner, child, points, scanned_at, opened_at FROM finds WHERE hunt_id=? ORDER BY id",
            (hunt_id,))

    def open_box(self, child, find_id, reason):
        """상자를 열어 1~3점을 받는다. 점수는 여기서 뽑는다 (폰에서 고칠 수 없게)."""
        find_id = _int(find_id, "번호")
        with self._tx():
            row = self.db.execute("SELECT * FROM finds WHERE id=? AND practice=?", (find_id, self.practice)).fetchone()
            if row is None:
                raise RuleError("그 상자를 찾을 수 없어요.")
            find = dict(row)
            if find["child"]:
                raise RuleError("이미 연 상자예요.")
            if (self.clock() - _parse(find["scanned_at"])).total_seconds() > BOX_KEEP:
                raise RuleError("상자를 열 수 있는 시간이 지났어요.")
            other = find["owner"] or self._device_child(find["device"])
            if other and other != child:
                raise RuleError("다른 사람이 찍은 상자예요.")
            if self.db.execute("SELECT 1 FROM finds WHERE hunt_id=? AND treasure=? AND child=?",
                               (find["hunt_id"], find["treasure"], child)).fetchone():
                raise RuleError("이 보물은 벌써 열었어요.")
            if find["device"] and not other:
                self.db.execute("INSERT OR REPLACE INTO devices(device, child) VALUES (?,?)", (find["device"], child))
            hunt = self.db.execute("SELECT settled_at FROM hunts WHERE id=?", (find["hunt_id"],)).fetchone()
            if hunt is None or hunt["settled_at"]:
                raise RuleError("이 보물찾기는 점수 확인이 끝났어요.")
            points = self.roll()
            # 점수는 여기서 통장에 넣지 않는다. 아빠가 끝내기 뒤에 확인하고 적용할 때 쌓인다.
            self.db.execute("UPDATE finds SET child=?, points=?, opened_at=? WHERE id=?",
                            (child, points, _now(), find_id))
            return {"points": points, "reason": reason, "treasure": find["treasure"], "hunt_id": find["hunt_id"]}

    def tally(self, hunt_id):
        """한 판에서 아이마다 연 상자 수와 점수 합."""
        return self._rows(
            "SELECT child, COUNT(*) AS count, SUM(points) AS points FROM finds "
            "WHERE hunt_id=? AND child IS NOT NULL GROUP BY child ORDER BY child", (hunt_id,))

    def review(self):
        """끝났는데 아빠가 아직 확인하지 않은 판. 연 상자가 하나도 없으면 확인할 것이 없으니 None."""
        if self.hunt():
            return None
        hunt = self.latest_hunt()
        if hunt is None or hunt["settled_at"]:
            return None
        sums = self.tally(hunt["id"])
        unopened = self._one("SELECT COUNT(*) FROM finds WHERE hunt_id=? AND child IS NULL", (hunt["id"],))
        if not sums and not unopened:
            return None
        return {"hunt_id": hunt["id"], "children": sums, "unopened": unopened}

    def settle_hunt(self, actor, apply):
        """아빠가 끝낸 판의 점수를 확인한 뒤 통장에 적용(apply=True)하거나 적용하지 않는다."""
        with self._tx():
            if self.hunt():
                raise RuleError("보물찾기가 아직 끝나지 않았어요. 먼저 끝내기를 눌러 주세요.")
            hunt = self.latest_hunt()
            if hunt is None or hunt["settled_at"]:
                raise RuleError("확인할 보물찾기 점수가 없어요.")
            given = []
            if apply:
                for row in self.tally(hunt["id"]):
                    if row["points"]:
                        reason = f"🗺️ 보물찾기 (보물 {row['count']}개)"
                        cur = self.db.execute(
                            "INSERT INTO ledger(practice, child, points, kind, reason, actor, created_at) VALUES (?,?,?,?,?,?,?)",
                            (self.practice, row["child"], row["points"], "give", reason, actor, _now()))
                        self.db.execute("UPDATE finds SET ledger_id=? WHERE hunt_id=? AND child=?",
                                        (cur.lastrowid, hunt["id"], row["child"]))
                        given.append({"child": row["child"], "points": row["points"], "reason": reason,
                                      "balance": self.balance(row["child"])})
            self.db.execute("UPDATE hunts SET settled_at=?, settled=? WHERE id=?",
                            (self._stamp(), "applied" if apply else "discarded", hunt["id"]))
            return given

    def device_count(self):
        return self._one("SELECT COUNT(*) FROM devices")

    def forget_devices(self):
        """기억해 둔 '누구 폰인지'를 모두 지운다. (잘못 기억했을 때)"""
        with self._tx():
            self.db.execute("DELETE FROM devices")

    # -- 칭찬 가게 (이용권) ---------------------------------------------------
    def tickets(self, child=None, states=("owned", "asked")):
        marks = ",".join("?" * len(states))
        sql = ("SELECT id, child, item, name, emoji, price, state, bought_at, asked_at, used_at "
               f"FROM tickets WHERE practice=? AND state IN ({marks})")
        args = [self.practice, *states]
        if child:
            sql += " AND child=?"
            args.append(child)
        return self._rows(sql + " ORDER BY id", args)

    def recent_used(self, child, limit=5):
        return self._rows(
            "SELECT id, name, emoji, used_at FROM tickets WHERE practice=? AND child=? AND state='used' "
            "ORDER BY used_at DESC, id DESC LIMIT ?", (self.practice, child, limit))

    def asked_tickets(self):
        """아빠 엄마가 확인해 줄 이용권 (사용하기를 누른 것)."""
        return self.tickets(None, ("asked",))

    def buy_ticket(self, child, item):
        """점수로 이용권을 산다. item 은 서버가 가게 목록에서 골라 준 것 {key, name, emoji, price}."""
        price = _int(item["price"], "값")
        if price < 1:
            raise RuleError("이용권 값이 이상해요.")
        with self._tx():
            if len(self.tickets(child)) >= MAX_TICKETS:
                raise RuleError(f"이용권은 {MAX_TICKETS}장까지 가질 수 있어요. 먼저 사용해 봐요!")
            available = self.balance(child) - self.reserved(child)
            if price > available:
                raise RuleError(f"점수가 모자라요. 지금 쓸 수 있는 점수는 {max(available, 0)}점이에요.")
            label = f"🎟️ {item['name']} 샀어요"
            cur = self.db.execute(
                "INSERT INTO ledger(practice, child, points, kind, reason, actor, created_at) "
                "VALUES (?,?,?,?,?,?,?)", (self.practice, child, -price, "shop", label, child, _now()))
            ledger_id = cur.lastrowid
            cur = self.db.execute(
                "INSERT INTO tickets(practice, child, item, name, emoji, price, bought_at, ledger_id) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (self.practice, child, item["key"], item["name"], item.get("emoji", ""), price, _now(), ledger_id))
            return {"id": cur.lastrowid, "child": child, "name": item["name"], "emoji": item.get("emoji", ""),
                    "price": price, "balance": self.balance(child)}

    def use_ticket(self, child, ticket_id):
        """아이가 "사용하기"를 누른다. 아빠가 확인할 때까지 기다린다."""
        with self._tx():
            row = self.db.execute(
                "SELECT * FROM tickets WHERE id=? AND practice=? AND child=?",
                (_int(ticket_id, "번호"), self.practice, child)).fetchone()
            if row is None or row["state"] == "used":
                raise RuleError("쓸 수 있는 이용권이 아니에요.")
            if row["state"] == "asked":
                raise RuleError("벌써 사용하기를 눌렀어요. 아빠 확인을 기다려요!")
            self.db.execute("UPDATE tickets SET state='asked', asked_at=? WHERE id=?", (_now(), row["id"]))
            return {"id": row["id"], "child": child, "name": row["name"], "emoji": row["emoji"]}

    def cancel_ticket_use(self, child, ticket_id):
        """사용하기를 눌렀다가 마음이 바뀌면 되돌린다."""
        with self._tx():
            cur = self.db.execute(
                "UPDATE tickets SET state='owned', asked_at=NULL WHERE id=? AND practice=? AND child=? AND state='asked'",
                (_int(ticket_id, "번호"), self.practice, child))
            if cur.rowcount == 0:
                raise RuleError("되돌릴 수 있는 게 없어요.")

    def decide_ticket(self, ticket_id, ok, actor):
        """부모 확인. ok 면 사용 끝(used), 아니면 "다음에" 하고 아이가 다시 가진다."""
        with self._tx():
            row = self.db.execute(
                "SELECT * FROM tickets WHERE id=? AND practice=? AND state='asked'",
                (_int(ticket_id, "번호"), self.practice)).fetchone()
            if row is None:
                raise RuleError("벌써 답했거나 없는 거예요.")
            if ok:
                self.db.execute("UPDATE tickets SET state='used', used_at=?, decided_by=? WHERE id=?",
                                (_now(), actor, row["id"]))
            else:
                self.db.execute("UPDATE tickets SET state='owned', asked_at=NULL WHERE id=?", (row["id"],))
            return {"id": row["id"], "child": row["child"], "name": row["name"], "emoji": row["emoji"], "ok": bool(ok)}

    # -- 아침 기상 미션 -------------------------------------------------------
    def morning_window(self):
        """지금이 아침 미션 시간인지. 한국 시간 기준, 일~금(토요일 제외) 06:00~07:30."""
        now = self.clock().astimezone(KST)
        start = now.replace(hour=MORNING_START[0], minute=MORNING_START[1], second=0, microsecond=0)
        end = now.replace(hour=MORNING_END[0], minute=MORNING_END[1], second=0, microsecond=0)
        if self.morning_anytime:
            return {"open": True, "grace": False, "day": now.date(), "left": 3600}
        extra = self._extra_until(now)
        if extra and now < extra:
            return {"open": True, "grace": False, "day": now.date(), "left": max(0, int((extra - now).total_seconds()))}
        if extra:
            end = max(end, extra)
        on_day = now.weekday() != MORNING_OFF_WEEKDAY or (extra is not None and now.date() == extra.date())
        is_open = on_day and start <= now < end
        grace = on_day and not is_open and end <= now < end + datetime.timedelta(seconds=MORNING_GRACE)
        return {"open": is_open, "grace": grace, "day": now.date(), "left": max(0, int((end - now).total_seconds())) if is_open else 0}

    def _extra_until(self, now):
        """오늘만 따로 열어 둔 시각(한국 시간). 설정으로 정한 것과 엄마 아빠가 화면에서 연 것 중 늦은 쪽. 없으면 None"""
        found = []
        if self.morning_extra and now.date() == self.morning_extra.date():
            found.append(self.morning_extra)
        rows = self._rows("SELECT until FROM morning_open WHERE practice=?", (self.practice,))
        if rows:
            until = _parse(rows[0]["until"]).astimezone(KST)
            if until.date() == now.date():
                found.append(until)
        return max(found) if found else None

    def open_morning(self, minutes=30):
        """엄마 아빠가 아침 미션을 잠깐 열어 준다. 요일·시간과 상관없이 지금부터 이만큼(분) 열려 있다."""
        try:
            minutes = int(minutes)
        except (TypeError, ValueError):
            raise RuleError("몇 분 열지 숫자로 알려 주세요.")
        if not 5 <= minutes <= 120:
            raise RuleError("5분에서 120분 사이로 열 수 있어요.")
        until = self.clock() + datetime.timedelta(minutes=minutes)
        with self._tx():
            self.db.execute("INSERT INTO morning_open(practice, until) VALUES (?,?) "
                            "ON CONFLICT(practice) DO UPDATE SET until=excluded.until",
                            (self.practice, until.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")))
        return {"minutes": minutes}

    def close_morning(self):
        """엄마 아빠가 열어 둔 것을 바로 닫는다. (시작해 둔 아이는 몇 분 더 끝낼 수 있다)"""
        with self._tx():
            self.db.execute("DELETE FROM morning_open WHERE practice=?", (self.practice,))

    def _morning_active(self, win, child, starting=False):
        """아침 미션을 할 수 있는지. 시간이 지났어도 그 전에 시작해 아직 못 끝낸 아이는 몇 분 더 끝낼 수 있다."""
        if win["open"]:
            return True
        if win.get("grace") and not starting:
            row = self.morning_row(child, win["day"])
            return bool(row and not row["done_at"])
        return False

    def reopen_morning(self, day):
        """그날 시작만 하고 못 끝낸 진짜 기록을 지워 처음부터 다시 할 수 있게 한다."""
        with self._tx():
            self.db.execute("DELETE FROM morning WHERE practice=? AND day=? AND done_at IS NULL", (self.practice, str(day)))

    def morning_row(self, child, day):
        rows = self._rows("SELECT * FROM morning WHERE practice=? AND child=? AND day=?",
                          (self.practice, child, str(day)))
        return rows[0] if rows else None

    def _read_steps(self, child):
        if self.steps_reader is None:
            return None
        try:
            value = self.steps_reader(child)
            return None if value is None else int(value)
        except (TypeError, ValueError):
            return None

    def _steps_progress(self, row, child):
        """시작한 뒤 몇 걸음 걸었는지. 센서를 못 읽으면 ok 가 False 다.
        폰을 다시 켜면 센서 값이 0 으로 돌아가므로, 값이 줄었으면 그때부터 다시 센다."""
        now = self._read_steps(child)
        if now is None:
            return {"ok": False, "steps": 0}
        start = row["start_steps"]
        if start is None or now < start:
            self.db.execute("UPDATE morning SET start_steps=? WHERE id=?", (now, row["id"]))
            start = now
        return {"ok": True, "steps": now - start}

    def _tag_progress(self, row, child):
        """미션을 시작한 뒤에 그 아이 폰으로 스티커를 찍었는지. 스티커가 필요 없는 설정이면 항상 통과다.
        못 읽으면(ok False) 걸음 센서처럼 엄마 아빠 확인을 부탁할 수 있다."""
        if not self.morning_tag:
            return {"required": False, "ok": True, "scanned": True}
        if self.tag_reader is None:
            return {"required": True, "ok": False, "scanned": False}
        try:
            seen = self.tag_reader(child)
        except Exception:
            seen = None
        if seen is None:
            return {"required": True, "ok": False, "scanned": False}
        return {"required": True, "ok": True, "scanned": bool(seen) and seen >= _parse(row["started_at"])}

    def morning_info(self, child):
        """아이 화면용 아침 미션 상태. 시간이 아니면 open 이 False 다."""
        win = self.morning_window()
        info = {"open": win["open"], "left": win["left"], "done": False, "started": False, "wait": 0}
        if not self._morning_active(win, child):
            return info
        info["open"] = True
        info["left"] = max(win["left"], 60)
        row = self.morning_row(child, win["day"])
        info["mission"] = morning.public_mission(win["day"])
        info["points"] = MORNING_POINTS
        info["min_minutes"] = max(1, self.morning_wait // 60)
        info["tag_enabled"] = bool(self.morning_tag)    # 스티커를 찍어야 하는 설정인지 (시작 전 안내용)
        info["tag_place"] = self.morning_tag_place
        if row:
            info["started"] = True
            info["done"] = bool(row["done_at"])
            info["wait"] = max(0, self.morning_wait - int((self.clock() - _parse(row["started_at"])).total_seconds()))
            info["steps_needed"] = MORNING_STEPS
            if not info["done"]:
                prog = self._steps_progress(row, child)
                info["steps_ok"] = prog["ok"]
                info["steps"] = min(prog["steps"], MORNING_STEPS * 20)
                tag = self._tag_progress(row, child)
                info["tag_required"] = tag["required"]
                if tag["required"]:
                    info["tag_ok"] = tag["ok"]
                    info["tag_scanned"] = tag["scanned"]
                    info["tag_place"] = self.morning_tag_place
        return info

    def morning_status(self):
        """엄마 아빠 화면용: 오늘 누가 끝냈는지. (아침 시간이거나 오늘 끝낸 아이가 있을 때만 보인다)"""
        win = self.morning_window()
        today = str(self.clock().astimezone(KST).date())
        rows = self._rows("SELECT child, done_at FROM morning WHERE practice=? AND day=?", (self.practice, today))
        done = {r["child"]: bool(r["done_at"]) for r in rows}
        extra = self._extra_until(self.clock().astimezone(KST))
        forced = int((extra - self.clock().astimezone(KST)).total_seconds()) if extra and self.clock().astimezone(KST) < extra else 0
        return {"open": win["open"], "day": today, "done": done, "started": [r["child"] for r in rows],
                "forced_left": max(0, forced)}

    def morning_start(self, child):
        win = self.morning_window()
        if not win["open"]:
            raise RuleError("아침 미션은 토요일만 빼고 아침 6시부터 7시 30분까지예요.")
        base = self._read_steps(child)    # 시작할 때의 걸음 수 (HA 에서 읽는 동안 잠그지 않도록 먼저 읽는다)
        with self._tx():
            row = self.morning_row(child, win["day"])
            if row:
                if row["done_at"]:
                    raise RuleError("오늘 아침 미션은 벌써 끝냈어요!")
                return
            self.db.execute("INSERT INTO morning(practice, child, day, started_at, start_steps) VALUES (?,?,?,?,?)",
                            (self.practice, child, str(win["day"]), self._stamp(), base))

    def morning_finish(self, child, answers):
        """퀴즈 답을 확인하고, 5분이 지났으면 1점을 준다. 돌려주는 값: {"ok": bool, "wrong": [번호...]}"""
        win = self.morning_window()
        if not self._morning_active(win, child):
            raise RuleError("아침 미션 시간이 지났어요.")
        with self._tx():
            row = self.morning_row(child, win["day"])
            if row is None:
                raise RuleError("먼저 아침 미션을 시작해요!")
            if row["done_at"]:
                raise RuleError("오늘 아침 미션은 벌써 끝냈어요!")
            wait = self.morning_wait - int((self.clock() - _parse(row["started_at"])).total_seconds())
            if wait > 0:
                raise RuleError(f"아직이에요! 몸을 더 움직여 봐요. {wait_text(wait)} 뒤에 끝낼 수 있어요.")
            wrong = morning.check_answers(win["day"], answers)
            prog = self._steps_progress(row, child)
            tag = self._tag_progress(row, child)
            if wrong:
                return {"ok": False, "wrong": wrong}
            if not prog["ok"] or not tag["ok"]:
                return {"ok": False, "wrong": [], "nosensor": True}
            if prog["steps"] < MORNING_STEPS:
                return {"ok": False, "wrong": [], "short": MORNING_STEPS - prog["steps"]}
            if not tag["scanned"]:
                return {"ok": False, "wrong": [], "notag": True}
            cur = self.db.execute(
                "INSERT INTO ledger(practice, child, points, kind, reason, actor, created_at) VALUES (?,?,?,?,?,?,?)",
                (self.practice, child, MORNING_POINTS, "morning", "☀️ 아침 미션", "morning", _now()))
            self.db.execute("UPDATE morning SET done_at=?, ledger_id=? WHERE id=?", (self._stamp(), cur.lastrowid, row["id"]))
            return {"ok": True, "wrong": [], "points": MORNING_POINTS, "balance": self.balance(child)}

    def morning_ask(self, child, answers):
        """걸음 수를 읽을 수 없을 때: 퀴즈를 맞히면 엄마 아빠에게 대신 확인해 달라는 요청을 만든다."""
        win = self.morning_window()
        if not self._morning_active(win, child):
            raise RuleError("아침 미션 시간이 지났어요.")
        with self._tx():
            row = self.morning_row(child, win["day"])
            if row is None:
                raise RuleError("먼저 아침 미션을 시작해요!")
            if row["done_at"]:
                raise RuleError("오늘 아침 미션은 벌써 끝냈어요!")
            if self._steps_progress(row, child)["ok"] and self._tag_progress(row, child)["ok"]:
                raise RuleError(f"걸음 수가 읽히고 있어요. {MORNING_STEPS}걸음을 걸어 봐요!"
                                + (" 스티커도 찍어요!" if self.morning_tag else ""))
            if morning.check_answers(win["day"], answers):
                raise RuleError("퀴즈를 먼저 모두 맞혀요!")
            if len(self.pending(child)) >= MAX_PENDING:
                raise RuleError("보낸 게 너무 많아요. 엄마 아빠 답을 먼저 기다려요.")
            reason = "☀️ 아침 미션 (걸음 수·스티커를 못 읽어서 확인 부탁)"
            cur = self.db.execute(
                "INSERT INTO requests(practice, child, kind, points, reason, created_at, source) VALUES (?,?,?,?,?,?,?)",
                (self.practice, child, "points", MORNING_POINTS, reason, self._stamp(), "morning"))
            self.db.execute("UPDATE morning SET done_at=? WHERE id=?", (self._stamp(), row["id"]))
            return {"id": cur.lastrowid, "child": child, "points": MORNING_POINTS, "reason": reason}

    # -- 진짜 기록 처음부터 다시 시작 (설정 reset_real_data 로 한 번만) -------------
    def clear_real(self):
        if self.practice:
            raise RuleError("진짜 모드에서만 쓸 수 있어요.")
        with self._tx():
            for table in ("ledger", "requests", "finds", "hunts", "tickets", "morning", "event_runs"):
                self.db.execute(f"DELETE FROM {table} WHERE practice=0")

    # -- 연습 기록 지우기 ----------------------------------------------------
    def clear_practice(self):
        if not self.practice:
            raise RuleError("연습 모드에서만 지울 수 있어요.")
        with self._tx():
            self.db.execute("DELETE FROM ledger WHERE practice=1")
            self.db.execute("DELETE FROM requests WHERE practice=1")
            self.db.execute("DELETE FROM finds WHERE practice=1")
            self.db.execute("DELETE FROM hunts WHERE practice=1")
            self.db.execute("DELETE FROM tickets WHERE practice=1")
            self.db.execute("DELETE FROM morning WHERE practice=1")
            self.db.execute("DELETE FROM event_runs WHERE practice=1")
