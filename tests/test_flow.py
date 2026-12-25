#!/usr/bin/env python3
"""칭찬통장 흐름 테스트. 서버를 임시 폴더에 띄워 실제로 눌러 본다.

실행:  python tests/test_flow.py
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "praise_bank" / "app" / "server.py"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Client:
    def __init__(self, base, user=None):
        self.base, self.user = base, user

    def call(self, path, body=None):
        req = urllib.request.Request(self.base + path)
        if self.user:
            req.add_header("Cookie", f"dev_user={self.user}")
        if body is not None:
            req.data = json.dumps(body).encode()
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=5) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def state(self):
        code, data = self.call("/api/state")
        assert code == 200, (code, data)
        return data


def start(options, data_dir, extra_env=None):
    Path(data_dir, "options.json").write_text(json.dumps(options), encoding="utf-8")
    port = free_port()
    # 기다리는 규칙(1분/30분)은 따로 검사한다. 다른 검사에서는 꺼 둔다.
    env = dict(os.environ, DATA_DIR=str(data_dir), PORT=str(port), REQUEST_WAIT_PRESET="0", REQUEST_WAIT_CUSTOM="0")
    env.pop("SUPERVISOR_TOKEN", None)
    env.update(extra_env or {})
    proc = subprocess.Popen([sys.executable, str(SERVER)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/", timeout=1).read()
            return proc, base
        except urllib.error.HTTPError:
            return proc, base
        except OSError:
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError(proc.stdout.read().decode())


MEMBERS = [
    {"id": "dad", "name": "아빠", "role": "parent", "notify": "notify.mobile_app_dad_phone"},
    {"id": "mom", "name": "엄마", "role": "parent"},
    {"id": "kid1", "name": "첫째", "role": "child", "character": "yellow", "character_name": "나비", "background": "yellow"},
    {"id": "kid2", "name": "둘째", "role": "child", "background": "rainbow"},
]
checks = 0


def ok(cond, what):
    global checks
    assert cond, "실패: " + what
    checks += 1
    print("  통과 —", what)


def bal(state, child):
    return next(c for c in state["children"] if c["id"] == child)


def test_flow(tmp):
    print("[1] 기본 흐름 (실제 모드)")
    proc, base = start({"point_value": 100, "practice_mode": False, "allow_minus": False,
                        "members": MEMBERS}, tmp)
    try:
        dad, mom = Client(base, "dad"), Client(base, "mom")
        kid1, kid2, nobody = Client(base, "kid1"), Client(base, "kid2"), Client(base)

        code, data = nobody.call("/api/state")
        ok(code == 403 and data["error"] == "unregistered", "누구인지 모르면 들어올 수 없다")
        for path in ("/", "/app.js", "/style.css"):
            with urllib.request.urlopen(base + path) as res:
                ok(res.status == 200 and len(res.read()) > 100, f"화면 파일 {path}")

        ok(len(dad.state()["reasons"]) == 3, "처음에는 예시 항목 3개")
        ok(all("예시" not in r["label"] for r in dad.state()["reasons"]), "항목 이름에 (예시) 꼬리표가 없다")
        import re as _re
        want = _re.search(r'^version:\s*"([^"]+)"', (ROOT / "praise_bank" / "config.yaml").read_text(encoding="utf-8"), _re.M).group(1)
        ok(dad.state()["version"] == want, f"화면에 내려 주는 버전이 config.yaml 과 같다 ({want})")
        code, data = dad.call("/api/give", {"child": "kid1", "points": 2, "reason": "  숙제를   다 했어요 "})
        ok(code == 200 and bal(data["state"], "kid1")["balance"] == 2, "아빠가 첫째에게 2점")
        ok(data["state"]["history"][0]["reason"] == "숙제를 다 했어요", "이유의 군더더기 공백 정리")
        mom.call("/api/give", {"child": "kid1", "points": 3, "reason": "설거지 돕기"})
        mom.call("/api/give", {"child": "kid2", "points": 1, "reason": "일찍 일어남"})
        ok(bal(mom.state(), "kid1")["balance"] == 5, "엄마도 줄 수 있고 합계는 5점")

        s = kid1.state()
        ok([c["id"] for c in s["children"]] == ["kid1"], "아이는 자기 점수만 본다")
        ok(all(h["child"] == "kid1" for h in s["history"]) and len(s["history"]) == 2, "아이는 자기 내역만 본다")
        ok(kid2.state()["children"][0]["balance"] == 1, "둘째는 1점")
        k1 = kid1.state()["children"][0]
        ok(k1["character"] == "yellow" and k1["character_name"] == "나비", "아이의 캐릭터 고양이와 이름이 내려온다")
        ok(kid2.state()["children"][0]["character"] == "", "캐릭터를 안 정한 아이는 빈 값")
        ok(kid1.state()["me"]["background"] == "yellow", "아이가 정한 바탕색이 내려온다")
        ok(kid2.state()["me"]["background"] == "", "모르는 바탕색은 빈 값(하늘색)")
        ok(dad.state()["me"]["background"] == "", "바탕색을 안 정한 사람은 빈 값(하늘색)")

        # 엄마 아빠가 아이 화면 보기
        code, v = dad.call("/api/state?as=kid1")
        ok(code == 200 and v["me"]["id"] == "kid1" and v["me"]["role"] == "child" and v["view_only"] is True
           and v["viewer"]["id"] == "dad", "아빠가 첫째 화면을 본다")
        ok(v["me"]["background"] == "yellow" and [c["id"] for c in v["children"]] == ["kid1"]
           and all(h["child"] == "kid1" for h in v["history"]) and "decisions" in v,
           "아이 화면에는 그 아이 것만, 아이가 고른 바탕색으로")
        ok("view_only" not in dad.state() and dad.state()["me"]["id"] == "dad", "그냥 열면 내 화면 그대로")
        ok(dad.call("/api/state?as=mom")[0] == 400 and dad.call("/api/state?as=nobody")[0] == 400,
           "아이가 아닌 사람의 화면은 볼 수 없다")
        ok(kid1.call("/api/state?as=kid2")[0] == 403, "아이는 다른 아이 화면을 볼 수 없다")

        # 권한
        ok(kid1.call("/api/give", {"child": "kid1", "points": 50, "reason": "내가 나에게"})[0] == 403,
           "아이는 점수를 줄 수 없다")
        ok(kid1.call("/api/reasons/add", {"label": "숨쉬기", "points": 100})[0] == 403, "아이는 항목을 못 고친다")
        ok(dad.call("/api/request", {"kind": "points", "points": 1, "reason": "x"})[0] == 403,
           "부모 계정으로는 요청을 못 보낸다")

        # 잘못된 값
        for body, what in [
            ({"child": "kid1", "points": 0, "reason": "x"}, "0점"),
            ({"child": "kid1", "points": 101, "reason": "x"}, "101점"),
            ({"child": "kid1", "points": -1, "reason": "x"}, "깎기(꺼져 있음)"),
            ({"child": "kid1", "points": "2", "reason": "x"}, "글자로 된 점수"),
            ({"child": "kid1", "points": 1.5, "reason": "x"}, "소수 점수"),
            ({"child": "kid1", "points": True, "reason": "x"}, "true 점수"),
            ({"child": "kid1", "points": 1, "reason": "   "}, "빈 이유"),
            ({"child": "kid1", "points": 1, "reason": "가" * 61}, "너무 긴 이유"),
            ({"child": "dad", "points": 1, "reason": "x"}, "아이가 아닌 사람"),
            ({"child": "nobody", "points": 1, "reason": "x"}, "없는 사람"),
        ]:
            ok(dad.call("/api/give", body)[0] == 400, f"거부: {what}")
        ok(bal(dad.state(), "kid1")["balance"] == 5, "거부된 요청은 점수를 바꾸지 않는다")

        # 점수 요청 → 승인 / 거절
        code, data = kid1.call("/api/request", {"kind": "points", "points": 2, "reason": "동생 책 읽어 줌"})
        ok(code == 200 and len(data["state"]["pending"]) == 1, "첫째가 2점 요청")
        kid1.call("/api/request", {"kind": "points", "points": 9, "reason": "그냥"})
        pend = dad.state()["pending"]
        ok(len(pend) == 2 and len(kid2.state()["pending"]) == 0, "부모는 요청 2개를 보고, 동생에겐 안 보인다")
        ok(kid2.call("/api/cancel", {"id": pend[0]["id"]})[0] == 400, "남의 요청은 취소할 수 없다")
        code, data = dad.call("/api/decide", {"id": pend[0]["id"], "approve": True})
        ok(code == 200 and bal(data["state"], "kid1")["balance"] == 7, "승인하면 7점")
        ok(dad.call("/api/decide", {"id": pend[0]["id"], "approve": True})[0] == 400, "같은 요청을 두 번 승인할 수 없다")
        code, data = mom.call("/api/decide", {"id": pend[1]["id"], "approve": False, "note": "이유를 더 자세히"})
        ok(code == 200 and bal(data["state"], "kid1")["balance"] == 7, "거절하면 점수 그대로")
        d = kid1.state()["decisions"]
        ok({x["status"] for x in d} == {"approved", "rejected"} and
           any(x["note"] == "이유를 더 자세히" for x in d), "아이가 승인/거절 결과와 메모를 본다")

        # 승인한 점수 / 직접 준 점수 취소 (기록은 남기고 -점수 줄을 더한다)
        hist = dad.state()["history"]
        appr = next(h for h in hist if h["kind"] == "request" and h["child"] == "kid1" and h["points"] == 2)
        ok(kid1.call("/api/revoke", {"id": appr["id"]})[0] in (401, 403), "아이는 취소할 수 없다")
        code, data = dad.call("/api/revoke", {"id": appr["id"]})
        ok(code == 200 and bal(data["state"], "kid1")["balance"] == 5, "승인한 2점을 취소하면 5점")
        top = data["state"]["history"][0]
        ok(top["kind"] == "revoke" and top["points"] == -2, "취소 줄이 -2점으로 적힌다")
        ok(next(h for h in data["state"]["history"] if h["id"] == appr["id"])["revoked"] == 1, "원래 줄은 취소됨 표시")
        ok(dad.call("/api/revoke", {"id": appr["id"]})[0] == 400, "같은 내역을 두 번 취소할 수 없다")
        ok(dad.call("/api/revoke", {"id": top["id"]})[0] == 400, "취소 줄은 다시 취소할 수 없다")
        code, data = dad.call("/api/decide", {"id": pend[0]["id"], "approve": True})
        ok(code == 400, "취소한 요청을 다시 승인할 수는 없다")
        ok(dad.call("/api/give", {"child": "kid1", "points": 2, "reason": "2점 다시"})[0] == 200
           and bal(dad.state(), "kid1")["balance"] == 7, "점수를 다시 줘서 7점으로 맞춘다")

        # 환전
        ok(kid1.call("/api/request", {"kind": "exchange", "points": 8})[0] == 400, "가진 것보다 많이 환전 신청 불가")
        ok(kid1.call("/api/request", {"kind": "exchange", "points": 0})[0] == 400, "0점 환전 불가")
        code, data = kid1.call("/api/request", {"kind": "exchange", "points": 5})
        me = data["state"]["children"][0]
        ok(code == 200 and me["balance"] == 7 and me["reserved"] == 5, "5점 환전 신청 — 받기 전까진 점수 그대로, 대기 5점")
        ok(kid1.call("/api/request", {"kind": "exchange", "points": 3})[0] == 400, "대기 중인 점수는 또 신청할 수 없다")
        code, data = kid1.call("/api/request", {"kind": "exchange", "points": 2})
        ok(code == 200, "남은 2점은 신청 가능")
        ex = [p for p in dad.state()["pending"] if p["kind"] == "exchange"]
        code, data = dad.call("/api/decide", {"id": ex[0]["id"], "approve": True})
        b = bal(data["state"], "kid1")
        ok(code == 200 and b["balance"] == 2 and b["reserved"] == 2, "돈을 주면 5점이 빠져 2점 (대기 2점)")
        ok(data["state"]["history"][0]["points"] == -5 and data["state"]["history"][0]["kind"] == "exchange",
           "내역에 환전 -5점")
        code, data = kid1.call("/api/cancel", {"id": ex[1]["id"]})
        ok(code == 200 and data["state"]["children"][0]["reserved"] == 0, "아이가 자기 환전 신청을 취소")

        # 항목 고치기
        code, data = dad.call("/api/reasons/add", {"label": "방 정리", "points": 2, "emoji": "🧹"})
        ok(code == 200 and data["state"]["reasons"][-1]["label"] == "방 정리", "항목 더하기")
        rid = data["state"]["reasons"][0]["id"]
        code, data = dad.call("/api/reasons/delete", {"id": rid})
        ok(code == 200 and all(r["id"] != rid for r in data["state"]["reasons"]), "항목 지우기")
        ok(len(kid1.state()["reasons"]) == 3, "아이 화면에도 바뀐 항목이 보인다")

        # 항목 이름·점수 고치기
        rs = dad.state()["reasons"]
        first, second, third = rs[0]["id"], rs[1]["id"], rs[2]["id"]
        code, data = dad.call("/api/reasons/update", {"id": first, "label": " 숙제  다 하기 ", "points": 3, "emoji": "📚"})
        r0 = data["state"]["reasons"][0]
        ok(code == 200 and (r0["id"], r0["label"], r0["points"], r0["emoji"]) == (first, "숙제 다 하기", 3, "📚"),
           "항목 이름과 점수를 고친다 (자리는 그대로)")
        ok(len(data["state"]["reasons"]) == 3, "고쳐도 항목 수는 그대로")
        ok(any(h["reason"] == "숙제를 다 했어요" and h["points"] == 2 for h in dad.state()["history"]),
           "항목을 고쳐도 이미 준 점수 내역은 그대로")
        for body, why in [
            ({"id": first, "label": "  ", "points": 1}, "빈 이름"),
            ({"id": first, "label": "x", "points": 0}, "0점"),
            ({"id": first, "label": "x", "points": 101}, "101점"),
            ({"id": first, "label": "x", "points": "2"}, "글자로 된 점수"),
            ({"id": rid, "label": "x", "points": 1}, "지운 항목"),
            ({"id": 9999, "label": "x", "points": 1}, "없는 항목"),
            ({"id": "1", "label": "x", "points": 1}, "글자로 된 번호"),
        ]:
            ok(dad.call("/api/reasons/update", body)[0] == 400, f"잘못된 고치기 거절: {why}")
        ok(dad.state()["reasons"][0]["label"] == "숙제 다 하기", "거절된 고치기는 아무것도 바꾸지 않는다")
        ok(kid1.call("/api/reasons/update", {"id": first, "label": "숨쉬기", "points": 100})[0] == 403,
           "아이는 항목을 못 고친다 (고치기)")

        # 순서 바꾸기
        order = lambda who: [r["id"] for r in who.state()["reasons"]]
        code, data = dad.call("/api/reasons/move", {"id": third, "direction": "up"})
        ok(code == 200 and [r["id"] for r in data["state"]["reasons"]] == [first, third, second], "항목을 한 칸 위로")
        dad.call("/api/reasons/move", {"id": first, "direction": "down"})
        ok(order(dad) == [third, first, second], "항목을 한 칸 아래로")
        ok(dad.call("/api/reasons/move", {"id": third, "direction": "up"})[0] == 200 and order(dad) == [third, first, second],
           "맨 위에서 위로 누르면 그대로")
        ok(dad.call("/api/reasons/move", {"id": second, "direction": "down"})[0] == 200 and order(dad) == [third, first, second],
           "맨 아래에서 아래로 누르면 그대로")
        ok(order(kid1) == [third, first, second], "아이 화면에도 바뀐 순서로 보인다")
        for body, why in [
            ({"id": first, "direction": "left"}, "이상한 방향"),
            ({"id": first}, "방향 없음"),
            ({"id": rid, "direction": "up"}, "지운 항목"),
            ({"id": 9999, "direction": "up"}, "없는 항목"),
        ]:
            ok(dad.call("/api/reasons/move", body)[0] == 400, f"잘못된 옮기기 거절: {why}")
        ok(kid1.call("/api/reasons/move", {"id": first, "direction": "up"})[0] == 403, "아이는 순서를 못 바꾼다")
        dad.call("/api/reasons/add", {"label": "새 항목", "points": 1})
        ok(dad.state()["reasons"][-1]["label"] == "새 항목" and order(dad)[:3] == [third, first, second],
           "새 항목은 맨 아래에 붙고 순서는 그대로")
        dad.call("/api/reasons/delete", {"id": dad.state()["reasons"][-1]["id"]})
        ok(dad.call("/api/practice/clear", {})[0] == 400, "실제 모드에서는 기록을 지울 수 없다")

        # HA 로 나간 것 (개발 모드에서는 outbox 에 적힌다)
        _, out = dad.call("/api/dev/outbox")
        pushes = [o["payload"] for o in out if o["path"] == "/services/notify/mobile_app_dad_phone"]
        ok(len(pushes) == 4 and pushes[0]["title"] == "첫째: 점수 주세요!" and "동생 책 읽어 줌" in pushes[0]["message"],
           "아이가 보내면 아빠 폰으로 알림이 나간다 (요청 2번, 돈 바꾸기 2번)")
        ok(all(p["data"] == {"clickAction": "/praise_bank", "url": "/praise_bank"} for p in pushes),
           "알림을 누르면 칭찬통장이 열리도록 주소가 붙는다")
        ok(not any(o["path"].startswith("/services/notify/") and "dad_phone" not in o["path"] for o in out),
           "알림 이름을 안 적은 사람에게는 보내지 않는다")
        events = [o["payload"] for o in out if o["path"] == "/events/praise_bank"]
        ok([e["action"] for e in events] == [
            "give", "give", "give", "request", "request", "request_approved", "request_rejected",
            "revoke", "give", "exchange_request", "exchange_request", "exchange_approved"], "HA 이벤트가 순서대로 나간다")
        ok(events[5]["balance"] == 7 and events[9]["won"] == 500 and events[0]["practice"] is False,
           "이벤트에 남은 점수·금액이 들어 있다")
        sensors = [o for o in out if o["path"] == "/states/sensor.praise_bank_kid1"]
        ok(sensors[-1]["payload"]["state"] == 2 and sensors[-1]["payload"]["attributes"]["won"] == 200,
           "첫째 센서가 2점(200원)")
    finally:
        proc.kill()
        proc.wait()

    print("[2] 껐다 켜도 기록이 남는가")
    proc, base = start({"point_value": 100, "practice_mode": False, "members": MEMBERS}, tmp)
    try:
        ok(bal(Client(base, "dad").state(), "kid1")["balance"] == 2, "다시 켜도 첫째는 2점")
    finally:
        proc.kill()
        proc.wait()

    print("[3] 연습 모드는 진짜 점수와 섞이지 않는가")
    opts = {"point_value": 100, "practice_mode": True, "allow_minus": True, "members": MEMBERS}
    proc, base = start(opts, tmp)
    try:
        dad = Client(base, "dad")
        s = dad.state()
        ok(s["practice"] and bal(s, "kid1")["balance"] == 0, "연습 모드는 0점에서 시작")
        ok(len(s["reasons"]) == 3, "칭찬 항목은 두 모드가 함께 쓴다")
        dad.call("/api/give", {"child": "kid1", "points": 30, "reason": "연습"})
        code, data = dad.call("/api/give", {"child": "kid1", "points": -4, "reason": "깎기 연습"})
        ok(code == 200 and bal(data["state"], "kid1")["balance"] == 26, "깎기를 켜면 -4점 가능")
        _, out = dad.call("/api/dev/outbox")
        ok(not any("/states/" in o["path"] for o in out), "연습 점수는 센서로 올리지 않는다")
        ok(out[-1]["payload"]["practice"] is True and out[-1]["payload"]["action"] == "take",
           "연습 이벤트에는 practice 표시")
        code, data = dad.call("/api/practice/clear", {})
        ok(code == 200 and bal(data["state"], "kid1")["balance"] == 0, "연습 기록 지우기")
    finally:
        proc.kill()
        proc.wait()
    proc, base = start({"point_value": 100, "practice_mode": False, "members": MEMBERS}, tmp)
    try:
        ok(bal(Client(base, "dad").state(), "kid1")["balance"] == 2, "연습을 하고 지워도 진짜 점수는 2점 그대로")
    finally:
        proc.kill()
        proc.wait()


def raw_get(base, path, headers=None):
    """한글 헤더를 UTF-8 바이트 그대로 보내기 위해 http.client 를 직접 쓴다."""
    import http.client
    host, port = base.replace("http://", "").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=5)
    conn.putrequest("GET", path)
    for key, value in (headers or {}).items():
        conn.putheader(key, value.encode("utf-8"))
    conn.endheaders()
    res = conn.getresponse()
    body = json.loads(res.read())
    conn.close()
    return res.status, body


def test_addon_mode(tmp):
    print("[4] HA 앱 모드 — 접속 제한과 사용자 구분")
    members = [dict(m) for m in MEMBERS]
    members[0]["ha_user"] = "Myeongho"          # 대소문자는 가리지 않는다
    members[2]["ha_user"] = "kid1_login"
    members[3]["ha_user"] = "0123abcd"          # 사용자 ID 로도 맞출 수 있다
    opts = {"point_value": 100, "practice_mode": True, "members": members}

    proc, base = start(opts, tmp, {"SUPERVISOR_TOKEN": "test-token"})
    try:
        code, data = raw_get(base, "/api/state", {"X-Remote-User-Name": "myeongho"})
        ok(code == 403 and "Home Assistant" in data["error"], "HA 를 거치지 않은 직접 접속은 막힌다")
    finally:
        proc.kill()
        proc.wait()

    proc, base = start(opts, tmp, {"SUPERVISOR_TOKEN": "test-token", "INGRESS_IP": "127.0.0.1"})
    try:
        code, data = raw_get(base, "/api/state", {"X-Remote-User-Name": "myeongho"})
        ok(code == 200 and data["me"]["id"] == "dad" and data["dev"] is False, "로그인 아이디로 아빠를 알아본다")
        code, data = raw_get(base, "/api/state", {"X-Remote-User-Name": "Kid1_Login",
                                                  "X-Remote-User-Display-Name": "첫째"})
        ok(code == 200 and data["me"] == {"id": "kid1", "name": "첫째", "role": "child", "background": "yellow"}, "첫째를 알아본다")
        ok("members" not in data, "앱 모드에서는 '가족 바꾸기'가 없다")
        code, data = raw_get(base, "/api/state", {"X-Remote-User-Id": "0123ABCD", "X-Remote-User-Name": "junny"})
        ok(code == 200 and data["me"]["id"] == "kid2", "사용자 ID 로 둘째를 알아본다")
        code, data = raw_get(base, "/api/state", {"X-Remote-User-Id": "ffff", "X-Remote-User-Name": "mom_login",
                                                  "X-Remote-User-Display-Name": "엄마 계정"})
        ok(code == 403 and data["error"] == "unregistered" and data["ha_user"] == {
            "id": "ffff", "username": "mom_login", "display_name": "엄마 계정"},
           "등록 안 된 사람에겐 로그인 아이디를 알려 준다(한글 이름도 깨지지 않음)")
        code, data = raw_get(base, "/api/state", {"X-Remote-User-Name": "someone",
                                                  "X-Remote-User-Display-Name": "myeongho"})
        ok(code == 403, "표시 이름만 같아서는 들어올 수 없다")
        code, data = raw_get(base, "/api/state", {"Cookie": "dev_user=dad"})
        ok(code == 403, "개발용 '가족 바꾸기' 쿠키는 앱 모드에서 통하지 않는다")
        code, data = raw_get(base, "/api/dev/outbox", {"X-Remote-User-Name": "myeongho"})
        ok(code == 404, "개발용 주소는 앱 모드에서 없다")
        # HA 에 연결할 수 없어도(여기엔 supervisor 가 없다) 점수 처리는 돼야 한다.
        dad = Client(base)
        dad.call = lambda path, body=None, _c=dad: _post_as(base, path, body, "myeongho")
        code, data = dad.call("/api/give", {"child": "kid1", "points": 1, "reason": "HA 없이도"})
        ok(code == 200 and bal(data["state"], "kid1")["balance"] == 1, "HA 호출이 실패해도 점수는 들어간다")
    finally:
        proc.kill()
        proc.wait()


def _post_as(base, path, body, username):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-Remote-User-Name": username})
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def test_label_cleanup(tmp):
    print("[5] 예전 항목 이름의 (예시) 꼬리표 떼기")
    import sqlite3
    sys.path.insert(0, str(ROOT / "praise_bank" / "app"))
    from store import Store
    path = str(Path(tmp) / "old.db")
    Store(path).db.close()
    db = sqlite3.connect(path)
    db.execute("UPDATE reasons SET label = label || ' (예시)'")
    db.execute("INSERT INTO reasons(label, points) VALUES ('방 정리', 2)")
    db.commit(); db.close()
    labels = [r["label"] for r in Store(path).reasons()]
    ok(labels == ["아침에 잘 일어남", "숙제", "엄마 아빠 돕기", "방 정리"], "꼬리표만 떼고 나머지 항목은 그대로 둔다")


def test_wait_rules(tmp):
    print("[7] 보내기 규칙 — 칭찬 단추는 1분에 한 번, 직접 쓰기는 30분에 한 번")
    import datetime
    sys.path.insert(0, str(ROOT / "praise_bank" / "app"))
    from store import RuleError, Store, wait_text
    store = Store(str(Path(tmp) / "rules.db"))
    now = [datetime.datetime(2026, 1, 1, 9, 0, 0, tzinfo=datetime.timezone.utc)]
    store.clock = lambda: now[0]
    later = lambda seconds: now.__setitem__(0, now[0] + datetime.timedelta(seconds=seconds))
    def refused(fn):
        try:
            fn()
        except RuleError as err:
            return str(err)
        return ""
    ids = [r["id"] for r in store.reasons()]
    ok(store.cooldown("kid1") == {"preset": 0, "custom": 0}, "처음에는 바로 보낼 수 있다")
    made = store.create_preset_requests("kid1", ids[:2])
    ok(len(made) == 2 and len(store.pending("kid1")) == 2 and made[0]["reason"] == "아침에 잘 일어남" and made[0]["points"] == 1,
       "단추 2개를 골라 보내면 요청 2건 (이름과 점수는 단추 그대로)")
    ok(store.cooldown("kid1")["preset"] == 60 and store.cooldown("kid2")["preset"] == 0, "보낸 아이만 1분을 기다린다")
    later(20)
    msg = refused(lambda: store.create_preset_requests("kid1", ids[2:]))
    ok("40초" in msg and len(store.pending("kid1")) == 2, "1분 안에 또 보내면 남은 시간을 알려 주고 막는다")
    store.create_request("kid1", "points", 3, "책상 정리")
    ok(store.cooldown("kid1")["custom"] == 1800, "직접 써서 보내는 건 단추와 따로 센다 (30분)")
    later(40)
    ok(len(store.create_preset_requests("kid1", ids[2:])) == 1, "1분이 지나면 단추로 또 보낼 수 있다")
    msg = refused(lambda: store.create_request("kid1", "points", 1, "또 정리"))
    ok("29분 20초" in msg, "30분 안에 또 직접 쓰면 남은 시간을 알려 주고 막는다")
    store.cancel_request(store.pending("kid1")[-1]["id"], "kid1")
    ok(refused(lambda: store.create_request("kid1", "points", 1, "지우고 다시")) != "", "보낸 걸 지워도 기다리는 시간은 그대로")
    ok(refused(lambda: store.create_request("kid1", "exchange", 1)).startswith("지금 돈으로"), "돈으로 바꾸기는 이 규칙과 상관없다")
    later(1760)
    ok(store.create_request("kid1", "points", 1, "30분 뒤")["id"] > 0, "30분이 지나면 다시 직접 쓸 수 있다")
    later(60)
    for bad, why in [([], "빈 목록"), ("1", "목록이 아님"), ([ids[0], ids[0]], "같은 단추 두 번"),
                     ([9999], "없는 단추"), (["1"], "글자로 된 번호")]:
        ok(refused(lambda: store.create_preset_requests("kid2", bad)) != "", f"잘못 고른 것 거절: {why}")
    ok(store.cooldown("kid2")["preset"] == 0 and not store.pending("kid2"), "거절된 보내기는 기다리는 시간을 만들지 않는다")
    for n in range(4, 12):
        store.add_reason(f"일 {n}", 1)
    many = [r["id"] for r in store.reasons()]
    ok("개까지만" in refused(lambda: store.create_preset_requests("kid1", many)) and store.cooldown("kid1")["preset"] == 0,
       "기다리는 게 10개를 넘게 되면 한 건도 보내지 않는다")
    ok(wait_text(45) == "45초" and wait_text(60) == "1분" and wait_text(1760) == "29분 20초", "남은 시간을 읽기 쉽게 적는다")

    # 서버를 거쳐서도 같은 규칙
    proc, base = start({"point_value": 100, "practice_mode": False, "members": MEMBERS}, tmp,
                       {"REQUEST_WAIT_PRESET": "60", "REQUEST_WAIT_CUSTOM": "1800"})
    try:
        dad, kid1, kid2 = Client(base, "dad"), Client(base, "kid1"), Client(base, "kid2")
        rs = [r["id"] for r in kid1.state()["reasons"]]
        code, data = kid1.call("/api/request", {"kind": "points", "reason_ids": rs[:2]})
        ok(code == 200 and len(data["state"]["pending"]) == 2 and 55 <= data["state"]["cooldown"]["preset"] <= 60,
           "서버: 단추 2개 → 요청 2건, 남은 시간이 화면으로 내려온다")
        code, data = kid1.call("/api/request", {"kind": "points", "reason_ids": rs[2:3]})
        ok(code == 400 and "뒤에 또 보낼 수 있어요" in data["error"], "서버: 1분 안에 또 보내면 거절")
        ok(kid1.call("/api/request", {"kind": "points", "points": 2, "reason": "직접"})[0] == 200
           and kid1.call("/api/request", {"kind": "points", "points": 2, "reason": "직접 또"})[0] == 400,
           "서버: 직접 쓰기는 한 번만 되고 두 번째는 거절")
        ok(kid2.call("/api/request", {"kind": "points", "reason_ids": rs[:1]})[0] == 200, "서버: 동생은 따로 센다")
        ok(len(dad.state()["pending"]) == 4 and "cooldown" not in dad.state(), "서버: 부모는 4건을 본다")
        ok(dad.call("/api/request", {"kind": "points", "reason_ids": rs[:1]})[0] == 403, "서버: 부모는 보낼 수 없다")
        _, out = dad.call("/api/dev/outbox")
        ok(len([o for o in out if o["path"].startswith("/services/notify/")]) == 4, "서버: 요청 한 건마다 알림 하나")

        # 칭찬 단추를 여러 개 골라 한 번에 주기
        rs = dad.state()["reasons"]
        before = bal(dad.state(), "kid2")["balance"]
        code, data = dad.call("/api/give", {"child": "kid2", "reason_ids": [rs[0]["id"], rs[2]["id"]]})
        ok(code == 200 and bal(data["state"], "kid2")["balance"] == before + rs[0]["points"] + rs[2]["points"],
           "단추 2개를 골라 주면 두 점수가 모두 들어간다")
        h = [x for x in data["state"]["history"] if x["child"] == "kid2"][:2]
        ok({x["reason"] for x in h} == {rs[0]["label"], rs[2]["label"]}, "고른 단추마다 내역이 한 줄씩 생긴다")
        for bad, why in [([], "빈 목록"), ([rs[0]["id"], rs[0]["id"]], "같은 단추 두 번"), ([9999], "없는 단추")]:
            ok(dad.call("/api/give", {"child": "kid2", "reason_ids": bad})[0] == 400, f"잘못 골라 주기 거절: {why}")
        ok(bal(dad.state(), "kid2")["balance"] == before + rs[0]["points"] + rs[2]["points"], "거절된 주기는 점수를 바꾸지 않는다")
        ok(kid1.call("/api/give", {"child": "kid1", "reason_ids": [rs[0]["id"]]})[0] == 403, "아이는 골라서 줄 수 없다")
    finally:
        proc.kill()


def test_old_database(tmp):
    print("[6] 순서 칸이 없던 예전 저장 파일")
    import sqlite3
    sys.path.insert(0, str(ROOT / "praise_bank" / "app"))
    from store import Store
    path = str(Path(tmp) / "old.db")
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE reasons(id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL, "
               "points INTEGER NOT NULL, emoji TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1)")
    db.executemany("INSERT INTO reasons(label, points, active) VALUES (?,?,?)",
                   [("가", 1, 1), ("나", 2, 0), ("다", 3, 1), ("라", 4, 1)])
    db.execute("CREATE TABLE requests(id INTEGER PRIMARY KEY AUTOINCREMENT, practice INTEGER NOT NULL DEFAULT 0, "
               "child TEXT NOT NULL, kind TEXT NOT NULL, points INTEGER NOT NULL, reason TEXT NOT NULL DEFAULT '', "
               "status TEXT NOT NULL DEFAULT 'pending', note TEXT NOT NULL DEFAULT '', decided_by TEXT, "
               "created_at TEXT NOT NULL, decided_at TEXT)")
    db.execute("INSERT INTO requests(child, kind, points, reason, created_at) VALUES ('kid1','points',1,'옛 요청','2026-01-01T00:00:00+00:00')")
    db.commit(); db.close()
    store = Store(path)
    ok(len(store.pending("kid1")) == 1 and store.create_preset_requests("kid1", [store.reasons()[0]["id"]]),
       "예전 파일의 요청도 그대로 보이고, 새 규칙으로 보낼 수 있다")
    labels = lambda: [r["label"] for r in store.reasons()]
    ok(labels() == ["가", "다", "라"], "예전 항목은 만든 순서 그대로 보인다")
    last = store.reasons()[-1]["id"]
    store.move_reason(last, "up"); store.move_reason(last, "up")
    ok(labels() == ["라", "가", "다"], "예전 파일에서도 순서를 바꿀 수 있다")
    store.add_reason("마", 5)
    store.db.close()
    ok([r["label"] for r in Store(path).reasons()] == ["라", "가", "다", "마"], "다시 켜도 바꾼 순서가 남는다")


def test_treasure_hunt(tmp):
    print("[7] 보물찾기")
    import datetime
    sys.path.insert(0, str(ROOT / "praise_bank" / "app"))
    from store import RuleError, Store
    store = Store(str(Path(tmp) / "hunt.db"), practice=True)
    base = datetime.datetime(2026, 12, 12, 3, 0, 0, tzinfo=datetime.timezone.utc)
    now = [base]
    store.clock = lambda: now[0]
    iso = lambda minutes: (base + datetime.timedelta(minutes=minutes)).isoformat()

    def fails(func, *args):
        try:
            func(*args)
        except RuleError:
            return True
        return False

    ok(store.hunt() is None, "처음에는 하는 보물찾기가 없다")
    ok(store.record_scan("별", "d1", iso(1)) is None, "보물찾기 중이 아니면 스티커를 찍어도 상자가 안 생긴다")
    ok(fails(store.start_hunt, "dad", 1) and fails(store.start_hunt, "dad", 999), "시간은 5분~180분만 정할 수 있다")
    store.start_hunt("dad", 30)
    ok(store.hunt()["left"] == 1800, "남은 시간이 30분이다")
    ok(fails(store.start_hunt, "dad", 30), "하는 중에는 또 시작할 수 없다")
    ok(store.record_scan("별", "d1", iso(-5)) is None, "시작 전에 찍힌 신호는 무시한다 (옛 기록)")
    ok(store.record_scan("별", "d1", iso(31)) is None, "끝난 뒤 찍힌 신호는 무시한다")
    box = store.record_scan("별", "d1", iso(2), owner="kid1")
    ok(box is not None, "시간 안에 찍으면 상자가 생긴다")
    ok(store.record_scan("별", "d1", iso(2), owner="kid1") is None, "같은 신호를 두 번 받아도 상자는 하나다")
    ok(store.record_scan("별", "d1", iso(3), owner="kid1") is None, "같은 아이가 같은 보물을 또 찍어도 상자가 안 생긴다")
    ok(store.record_scan("하트", "d1", iso(4), owner="kid1") is not None, "다른 보물은 상자가 생긴다")
    ok(store.record_scan("별", "d2", iso(5), owner="kid2") is not None, "동생도 같은 보물로 자기 상자를 받는다")
    ok(len(store.boxes("kid1")) == 2 and len(store.boxes("kid2")) == 1, "상자는 찍은 아이에게만 보인다")
    ok(fails(store.open_box, "kid2", box["id"], "x"), "다른 아이의 상자는 열 수 없다")
    for want in (1, 2, 3):
        store.roll = lambda want=want: want
        probe = Store(str(Path(tmp) / f"p{want}.db"), practice=True)
        probe.clock = store.clock; probe.roll = store.roll
        probe.start_hunt("dad", 30)
        found = probe.record_scan("별", "x", iso(1), owner="kid1")
        ok(probe.open_box("kid1", found["id"], "별")["points"] == want and probe.balance("kid1") == 0,
           f"상자에서 {want}점이 나와도 끝내기 확인 전에는 통장에 안 들어간다")
        probe.end_hunt()
        ok(probe.review()["children"][0]["points"] == want, "끝내면 확인할 점수가 보인다")
        probe.settle_hunt("dad", True)
        ok(probe.balance("kid1") == want, f"아빠가 적용하면 통장에 {want}점이 쌓인다")
    from store import TREASURE_MAX, TREASURE_MIN
    store.roll = Store(str(Path(tmp) / "r.db")).roll
    rolls = {store.roll() for _ in range(300)}
    ok(rolls == set(range(TREASURE_MIN, TREASURE_MAX + 1)), "뽑는 점수는 1~3점 안에서 골고루 나온다")
    result = store.open_box("kid1", box["id"], "⭐ 별 보물")
    ok(TREASURE_MIN <= result["points"] <= TREASURE_MAX and store.balance("kid1") == 0, "연 상자의 점수는 아직 통장에 안 쌓인다")
    ok(fails(store.open_box, "kid1", box["id"], "x"), "한 번 연 상자는 다시 열 수 없다")
    ok(store.opened("kid1", store.latest_hunt()["id"]) == ["별"], "이 아이가 연 보물이 기록된다")
    ok(len(store.boxes("kid1")) == 1, "열고 나면 남은 상자는 하나다")
    ok(store.record_scan("별", "d1", iso(6), owner="kid1") is None, "이미 연 보물은 다시 찍어도 상자가 안 생긴다")
    now[0] = base + datetime.timedelta(minutes=31)
    ok(store.hunt() is None, "시간이 지나면 보물찾기가 저절로 끝난다")
    heart = store.boxes("kid1")[0]
    ok(store.open_box("kid1", heart["id"], "하트")["points"] >= 1, "끝난 뒤에도 찾은 상자는 열 수 있다")
    now[0] = base + datetime.timedelta(hours=26)
    ok(store.boxes("kid2") == [], "하루가 지난 상자는 사라진다")
    ok(fails(store.open_box, "kid2", store.finds(store.latest_hunt()["id"])[-1]["id"], "x"), "하루가 지난 상자는 열 수 없다")
    rev = store.review()
    ok(rev is not None and [r["child"] for r in rev["children"]] == ["kid1"] and rev["unopened"] == 1,
       "끝난 판은 아빠 확인을 기다린다 (연 아이, 안 연 상자 수)")
    ok(fails(store.start_hunt, "dad", 10), "점수를 확인하기 전에는 새 보물찾기를 시작할 수 없다")
    expected = rev["children"][0]["points"]
    ok(store.settle_hunt("dad", True)[0]["points"] == expected and store.balance("kid1") == expected,
       "적용하면 연 상자 점수의 합이 통장에 쌓인다")
    ok(store.review() is None and fails(store.settle_hunt, "dad", True), "한 번 적용한 판은 다시 적용할 수 없다")
    ok(len(store.boxes("kid2")) == 0, "적용한 판의 안 연 상자는 사라진다")
    store.start_hunt("dad", 10)
    ok(fails(store.settle_hunt, "dad", True), "하는 중에는 점수를 적용할 수 없다")
    ok(store.end_hunt() and store.hunt() is None, "아빠가 일찍 끝낼 수 있다")
    ok(fails(store.end_hunt), "하는 보물찾기가 없으면 끝낼 수도 없다")
    # 누구 폰인지 모를 때: 처음 상자를 연 아이의 폰으로 기억한다
    now[0] = base + datetime.timedelta(hours=30)
    store.start_hunt("dad", 30)
    t0 = now[0]
    unknown = store.record_scan("동그라미", "phoneX", t0.isoformat())
    ok(unknown is not None and unknown["owner"] is None, "누구 폰인지 몰라도 상자는 생긴다")
    store.roll = lambda: 2
    store.open_box("kid2", unknown["id"], "동그라미")
    ok(store.record_scan("동그라미", "phoneX", (t0 + datetime.timedelta(minutes=1)).isoformat()) is None,
       "그 폰으로 같은 보물을 또 찍어도 상자가 안 생긴다 (둘째 폰으로 기억)")
    ok(store.record_scan("별", "phoneX", (t0 + datetime.timedelta(minutes=2)).isoformat()) is not None
       and len(store.boxes("kid2")) == 1 and store.boxes("kid1") == [], "기억한 폰의 새 상자는 둘째에게만 보인다")
    store.forget_devices()
    ok(store.device_count() == 0, "기억을 지울 수 있다")
    store.clear_practice()
    ok(store.latest_hunt() is None and store.finds(1) == [] and store.balance("kid2") == 0 and store.balance("kid1") == 0, "연습 기록을 지우면 보물찾기도 지워진다")

    print("    서버로 눌러 보기")
    opts = {"members": MEMBERS, "practice_mode": True}
    proc, base_url = start(opts, tmp)
    try:
        dad, mom, kid1, kid2 = (Client(base_url, u) for u in ("dad", "mom", "kid1", "kid2"))
        ok(not dad.state()["hunt"]["active"] and kid1.state()["hunt"]["boxes"] == [], "처음에는 보물찾기가 없다")
        ok(kid1.call("/api/hunt/start", {"minutes": 30})[0] == 403, "아이는 보물찾기를 시작할 수 없다")
        ok(dad.call("/api/hunt/start", {"minutes": 2})[0] == 400, "너무 짧은 시간은 거절한다")
        ok(dad.call("/api/hunt/start", {"minutes": 20})[0] == 200 and kid1.state()["hunt"]["active"], "아빠가 시작하면 아이 화면에서도 켜진다")
        ok(dad.call("/api/hunt/start", {"minutes": 20})[0] == 400, "또 시작하면 거절한다")
        ok(dad.call("/api/dev/scan", {"treasure": "없는보물"})[0] == 400, "없는 보물은 거절한다")
        ok(dad.call("/api/dev/scan", {"treasure": "별", "device": "p1", "owner": "mom"})[1]["find"] is None, "엄마 아빠 폰으로 찍으면 상자가 안 생긴다")
        code, data = dad.call("/api/dev/scan", {"treasure": "별", "device": "p1", "owner": "kid1"})
        find = data["find"]
        ok(code == 200 and find is not None, "첫째 폰으로 찍으면 상자가 생긴다")
        ok(len(kid1.state()["hunt"]["boxes"]) == 1 and kid2.state()["hunt"]["boxes"] == [], "상자는 첫째 화면에만 보인다")
        ok(kid1.state()["hunt"]["boxes"][0]["mine"] is True, "내 폰으로 찍은 게 확실한 상자는 바로 열어도 된다고 표시된다")
        ok(kid2.call("/api/hunt/open", {"find": find["id"]})[0] == 400, "둘째는 첫째 상자를 열 수 없다")
        code, data = kid1.call("/api/hunt/open", {"find": find["id"]})
        pts = data["result"]["points"]
        ok(code == 200 and 1 <= pts <= 3 and bal(data["state"], "kid1")["balance"] == 0, "첫째가 상자를 열면 1~3점이 나오지만 아직 통장에는 안 들어간다")
        ok(data["state"]["hunt"]["pending_points"] == pts, "아이 화면에 모은 점수가 보인다")
        ok(kid1.call("/api/hunt/open", {"find": find["id"]})[0] == 400, "같은 상자는 두 번 못 연다")
        ok(any(f["child"] == "kid1" and f["points"] == pts for f in dad.state()["hunt"]["finds"]), "아빠 화면에 누가 몇 점 받았는지 보인다")
        ok(kid1.state()["hunt"]["misses"] == [], "아직 이미 찾은 보물을 또 찍은 적이 없다")
        dad.call("/api/dev/scan", {"treasure": "별", "device": "p1", "owner": "kid1"})
        miss = kid1.state()["hunt"]["misses"]
        ok(len(miss) == 1 and miss[0]["treasure"] == "별", "이미 연 보물을 또 찍으면 '이미 찾았어요' 알림이 생긴다")
        ok(kid2.state()["hunt"]["misses"] == [], "다른 아이에게는 보이지 않는다")
        ok(not kid1.state()["hunt"]["all_found"], "보물을 다 찾기 전에는 다 찾았다고 하지 않는다")
        total = pts
        for tag in ("하트", "동그라미"):
            f = dad.call("/api/dev/scan", {"treasure": tag, "device": "p1", "owner": "kid1"})[1]["find"]
            res = kid1.call("/api/hunt/open", {"find": f["id"]})[1]
            total += res["result"]["points"]
        ok(res["result"]["all_found"] is True and res["state"]["hunt"]["all_found"], "마지막 보물을 열면 모든 보물을 찾았다고 알려 준다")
        ok(not kid2.state()["hunt"]["all_found"], "둘째는 아직 다 못 찾았다")
        hp = dad.state()["hunt"]
        ok(hp["complete"] == ["첫째"] and not hp["everyone"], "아빠 보물찾기 카드에 다 찾은 아이가 보인다")
        _, out = dad.call("/api/dev/outbox")
        ok("보물 상자를 열었어요" not in json.dumps(out, ensure_ascii=False) and "이미 찾은 보물" not in json.dumps(out, ensure_ascii=False),
           "찾을 때마다 폰 알림은 가지 않는다")
        _, out = dad.call("/api/dev/outbox")
        text = json.dumps(out, ensure_ascii=False)
        ok("다 찾았어요. 끝내기" not in text, "첫째만 다 찾았을 때는 부모님께 아직 안 알린다")
        for tag in ("별", "하트", "동그라미"):
            f = dad.call("/api/dev/scan", {"treasure": tag, "device": "p2", "owner": "kid2"})[1]["find"]
            kid2.call("/api/hunt/open", {"find": f["id"]})
        _, out = dad.call("/api/dev/outbox")
        ok("다 찾았어요. 끝내기" in json.dumps(out, ensure_ascii=False), "아이들이 모두 다 찾으면 부모님께 알린다")
        ok(dad.state()["hunt"]["everyone"] is True, "아빠 카드에 모두 다 찾았다고 보인다")
        ok(kid1.call("/api/hunt/settle", {"apply": True})[0] == 403, "아이는 점수를 적용할 수 없다")
        ok(dad.call("/api/hunt/settle", {"apply": True})[0] == 400, "끝내기 전에는 점수를 적용할 수 없다")
        ok(dad.call("/api/hunt/end", {})[0] == 200 and not kid1.state()["hunt"]["active"], "아빠가 끝내면 아이 화면에서도 꺼진다")
        st = dad.state()["hunt"]
        ok(st["review"] and st["review"]["children"][0]["points"] == total and st["review"]["children"][0]["count"] == 3,
           "끝내면 아빠 화면에 아이별 점수가 확인용으로 보인다")
        ok(kid1.state()["hunt"]["waiting"] and bal(kid1.state(), "kid1")["balance"] == 0, "적용 전에는 통장이 그대로다")
        ok(dad.call("/api/hunt/start", {"minutes": 10})[0] == 400, "확인 전에는 새 보물찾기를 시작할 수 없다")
        code, data = dad.call("/api/hunt/settle", {"apply": True})
        ok(code == 200 and bal(data["state"], "kid1")["balance"] == total, "적용하면 통장에 합계가 쌓인다")
        ok(any(h["reason"].startswith("🗺️ 보물찾기") for h in kid1.state()["history"]), "점수 일기에 보물찾기가 한 줄로 남는다")
        ok(dad.call("/api/hunt/settle", {"apply": True})[0] == 400, "두 번 적용할 수 없다")
        ok(dad.call("/api/hunt/start", {"minutes": 10})[0] == 200 and dad.call("/api/hunt/end", {})[0] == 200, "확인이 끝나면 새로 시작할 수 있다")
        ok(dad.call("/api/hunt/forget", {})[0] == 200, "기억 지우기가 된다")
    finally:
        proc.kill()


def test_game_report(tmp):
    print("[8] 게임 완주 신고")
    opts = {"members": MEMBERS, "practice_mode": True, "game_token": "s3cret"}

    def post(base, body, token=None):
        req = urllib.request.Request(base + "/api/game/report", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **({"X-Game-Token": token} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    proc, base = start(opts, tmp)
    try:
        dad, kid1 = Client(base, "dad"), Client(base, "kid1")
        good = {"event": "clear", "child": "kid1", "game": "탈출 게임", "run": "r1"}
        ok(post(base, good)[0] == 403, "비밀 값이 없으면 거절한다")
        ok(post(base, good, "wrong")[0] == 403, "비밀 값이 틀리면 거절한다")
        ok(post(base, {**good, "child": "dad"}, "s3cret")[0] == 400, "아이가 아닌 사람 이름은 거절한다")
        ok(post(base, {**good, "event": "x"}, "s3cret")[0] == 400, "모르는 신호는 거절한다")
        ok(post(base, {**good, "run": ""}, "s3cret")[0] == 400, "run 이 없으면 거절한다")
        code, data = post(base, good, "s3cret")
        ok(code == 200 and data.get("request"), "맞는 신고는 요청이 만들어진다")
        pend = dad.state()["pending"]
        ok(len(pend) == 1 and pend[0]["points"] == 1 and pend[0]["child"] == "kid1" and "탈출 게임 완주" in pend[0]["reason"],
           "아빠 승인 대기에 1점 요청이 보인다")
        ok(bal(dad.state(), "kid1")["balance"] == 0, "승인 전에는 점수가 안 들어간다")
        ok(post(base, good, "s3cret")[1].get("duplicate") is True and len(dad.state()["pending"]) == 1, "같은 run 은 한 번만 받는다")
        ok(post(base, {**good, "child": "kid2", "run": "r2"}, "s3cret")[0] == 200
           and len([p for p in dad.state()["pending"] if p["child"] == "kid2"]) == 1, "아이마다 따로 요청이 만들어진다")
        ok(dad.call("/api/decide", {"id": pend[0]["id"], "approve": True})[0] == 200
           and bal(dad.state(), "kid1")["balance"] == 1, "아빠가 승인하면 1점이 들어간다")
        _, out = dad.call("/api/dev/outbox")
        ok("탈출 게임 완주" in json.dumps(out, ensure_ascii=False), "아빠 폰 알림이 나간다")
        coin = {"event": "coin1000", "child": "kid1", "game": "탈출 게임", "run": "c1"}
        code, data = post(base, coin, "s3cret")
        cp = [p for p in dad.state()["pending"] if p["child"] == "kid1"]
        ok(code == 200 and len(cp) == 1 and cp[0]["points"] == 1 and "코인 1,000개" in cp[0]["reason"],
           "코인 1,000개 신호도 1점 승인 요청이 된다")
        ok(post(base, coin, "s3cret")[1].get("duplicate") is True, "코인 신호도 같은 run 은 한 번만 받는다")
        rec = {"event": "record", "child": "kid2", "game": "탈출 게임", "run": "rec1"}
        code, data = post(base, rec, "s3cret")
        rp = [p for p in dad.state()["pending"] if p["child"] == "kid2" and "신기록" in p["reason"]]
        ok(code == 200 and len(rp) == 1 and rp[0]["points"] == 1, "신기록 신호도 1점 승인 요청이 된다")
        ani = {"event": "animal", "child": "kid2", "game": "탈출 게임", "run": "ani1"}
        code, data = post(base, ani, "s3cret")
        ap = [p for p in dad.state()["pending"] if p["child"] == "kid2" and "동물 잡기" in p["reason"]]
        ok(code == 200 and len(ap) == 1 and ap[0]["points"] == 1 and "🐾" in ap[0]["reason"],
           "동물 잡기 라운드 신호도 1점 승인 요청이 된다")
        ok(post(base, {**ani, "run": "ani2"}, "s3cret")[0] == 200
           and len([p for p in dad.state()["pending"] if p["child"] == "kid2" and "동물 잡기" in p["reason"]]) == 2,
           "2점 라운드는 신호를 두 번 보내 요청이 두 개 생긴다")
    finally:
        proc.kill()
    capdir = tempfile.mkdtemp()  # 새 저장 파일에서 한도를 센다
    proc, base = start({**opts, "game_daily_limit": 3}, capdir)
    try:
        dad = Client(base, "dad")
        sent = [post(base, {"event": "clear", "child": "kid1", "game": "g", "run": f"cap{i}"}, "s3cret")[1] for i in range(4)]
        ok(all(not x.get("capped") for x in sent[:3]) and sent[3].get("capped") is True,
           "하루 게임 점수가 한도(3점)에 닿으면 더 만들지 않는다")
        ok(len([p for p in dad.state()["pending"] if p["child"] == "kid1"]) == 3, "한도를 넘은 신호는 승인 대기에 안 생긴다")
        ok(not post(base, {"event": "clear", "child": "kid2", "game": "g", "run": "cap-k2"}, "s3cret")[1].get("capped"),
           "한도는 아이마다 따로 센다")
        first = [p for p in dad.state()["pending"] if p["child"] == "kid1"][0]
        dad.call("/api/decide", {"id": first["id"], "approve": False})
        ok(not post(base, {"event": "coin1000", "child": "kid1", "game": "g", "run": "cap9"}, "s3cret")[1].get("capped"),
           "엄마 아빠가 거절한 것은 한도에서 빠진다")
    finally:
        proc.kill()
    proc, base = start({"members": MEMBERS, "practice_mode": True},tmp)
    try:
        ok(post(base, {"event": "clear", "child": "kid1", "game": "g", "run": "z"}, "anything")[0] == 403,
           "비밀 값을 정해 두지 않으면 입구가 닫혀 있다")
    finally:
        proc.kill()


def test_shop(tmp):
    print("[9] 칭찬 가게 — 이용권 사기, 사용하기, 아빠 확인")
    proc, base = start({"members": MEMBERS, "practice_mode": True}, tmp)
    try:
        dad, kid1, kid2 = Client(base, "dad"), Client(base, "kid1"), Client(base, "kid2")
        ok(dad.state()["shop"][0]["key"] == "game30" and dad.state()["shop"][0]["price"] == 5, "가게에 게임 30분권 5점이 있다")
        dad.call("/api/give", {"child": "kid1", "points": 4, "reason": "숙제"})
        ok(kid1.call("/api/shop/buy", {"item": "game30"})[0] == 400 and bal(kid1.state(), "kid1")["balance"] == 4,
           "점수가 모자라면 못 사고 점수는 그대로다")
        ok(kid1.call("/api/shop/buy", {"item": "nope"})[0] == 400, "가게에 없는 물건은 못 산다")
        ok(dad.call("/api/shop/buy", {"item": "game30"})[0] == 403, "부모는 아이 대신 살 수 없다")
        dad.call("/api/give", {"child": "kid1", "points": 2, "reason": "설거지"})
        code, data = kid1.call("/api/shop/buy", {"item": "game30"})
        st = kid1.state()
        ok(code == 200 and bal(st, "kid1")["balance"] == 1, "사면 5점이 줄어든다")
        ok(len(st["tickets"]) == 1 and st["tickets"][0]["state"] == "owned", "이용권이 생긴다")
        ok(any(h["kind"] == "shop" and h["points"] == -5 for h in st["history"]), "점수 일기에 이용권 산 줄이 남는다")
        ok(len(dad.state()["tickets"]) == 1 and not [t for t in dad.state()["tickets"] if t["state"] == "asked"],
           "아빠도 아이가 가진 이용권을 볼 수 있다 (확인할 건 아직 없다)")
        # 돈으로 바꾸는 중인 점수는 쓸 수 없다
        dad.call("/api/give", {"child": "kid1", "points": 5, "reason": "청소"})
        kid1.call("/api/request", {"kind": "exchange", "points": 4})
        ok(kid1.call("/api/shop/buy", {"item": "game30"})[0] == 400, "돈으로 바꾸려고 맡겨 둔 점수로는 못 산다")
        # 사용하기
        tid = kid1.state()["tickets"][0]["id"]
        ok(kid2.call("/api/ticket/use", {"id": tid})[0] == 400, "다른 아이의 이용권은 쓸 수 없다")
        ok(kid1.call("/api/ticket/use", {"id": tid})[0] == 200, "사용하기를 누르면 아빠 확인을 기다린다")
        ok(kid1.call("/api/ticket/use", {"id": tid})[0] == 400, "사용하기를 두 번 누를 수는 없다")
        asked = [t for t in dad.state()["tickets"] if t["state"] == "asked"]
        ok(len(asked) == 1 and asked[0]["child"] == "kid1", "아빠 화면에 확인할 이용권이 뜬다")
        _, out = dad.call("/api/dev/outbox")
        ok("이용권을 쓰고 싶어요" in json.dumps(out, ensure_ascii=False), "아빠 폰 알림이 나간다")
        ok(kid1.call("/api/ticket/undo", {"id": tid})[0] == 200 and kid1.state()["tickets"][0]["state"] == "owned",
           "사용하기를 취소하면 다시 내 이용권이 된다")
        kid1.call("/api/ticket/use", {"id": tid})
        ok(kid1.call("/api/ticket/decide", {"id": tid, "ok": True})[0] == 403, "아이는 스스로 확인할 수 없다")
        before = bal(kid1.state(), "kid1")["balance"]
        ok(dad.call("/api/ticket/decide", {"id": tid, "ok": False})[0] == 200, "아빠가 다음에 하면")
        st = kid1.state()
        ok(st["tickets"][0]["state"] == "owned" and bal(st, "kid1")["balance"] == before, "이용권은 그대로 있고 점수는 다시 안 줄어든다")
        kid1.call("/api/ticket/use", {"id": tid})
        ok(dad.call("/api/ticket/decide", {"id": tid, "ok": True})[0] == 200, "아빠가 해도 좋다고 하면")
        st = kid1.state()
        ok(st["tickets"] == [] and len(st["used_tickets"]) == 1, "이용권은 쓴 것으로 바뀐다")
        ok(dad.call("/api/ticket/decide", {"id": tid, "ok": True})[0] == 400, "한 번 쓴 이용권은 다시 확인할 수 없다")
        # 가질 수 있는 수
        dad.call("/api/give", {"child": "kid2", "points": 30, "reason": "많이 칭찬"})
        for _ in range(5):
            ok(kid2.call("/api/shop/buy", {"item": "game30"})[0] == 200, "이용권을 산다")
        ok(kid2.call("/api/shop/buy", {"item": "game30"})[0] == 400 and bal(kid2.state(), "kid2")["balance"] == 5,
           "5장을 넘게는 가질 수 없고 점수도 안 줄어든다")
        dad.call("/api/practice/clear", {})
        ok(dad.state()["tickets"] == [], "연습 기록을 지우면 이용권도 지워진다")
    finally:
        proc.kill()


def test_shop_manage(tmp):
    print("[9b] 이용권 가게 고치기 — 더하기·고치기·순서·지우기 (부모만)")
    proc, base = start({"members": MEMBERS, "practice_mode": True}, tmp)
    try:
        dad, kid1 = Client(base, "dad"), Client(base, "kid1")
        ok(dad.state()["shop"][0]["name"] == "게임 30분권", "처음에는 기본 이용권 하나가 있다")
        ok(kid1.call("/api/shop/add", {"name": "x", "price": 1})[0] == 403, "아이는 이용권을 더할 수 없다")
        ok(kid1.call("/api/shop/update", {"key": "game30", "name": "x", "price": 1})[0] == 403, "아이는 이용권을 고칠 수 없다")
        ok(dad.call("/api/shop/add", {"name": "영화 보기", "price": 8, "emoji": "🎬"})[0] == 200, "부모가 이용권을 더한다")
        shop = kid1.state()["shop"]
        ok([i["name"] for i in shop] == ["게임 30분권", "영화 보기"] and shop[1]["price"] == 8, "아이 화면에도 순서대로 보인다")
        ok(dad.call("/api/shop/add", {"name": "", "price": 3})[0] == 400, "이름이 없으면 더할 수 없다")
        ok(dad.call("/api/shop/add", {"name": "너무 비쌈", "price": 0})[0] == 400, "0점은 안 된다")
        ok(dad.call("/api/shop/add", {"name": "너무 비쌈", "price": 101})[0] == 400, "100점이 넘으면 안 된다")
        # 이미 산 이용권은 고쳐도 그대로
        dad.call("/api/give", {"child": "kid1", "points": 20, "reason": "칭찬"})
        ok(kid1.call("/api/shop/buy", {"item": "game30"})[0] == 200, "이용권을 산다")
        ok(dad.call("/api/shop/update", {"key": "game30", "name": "게임 1시간권", "price": 9, "emoji": "🕹️"})[0] == 200,
           "이름·그림·점수를 고친다")
        st = kid1.state()
        ok(st["shop"][0]["name"] == "게임 1시간권" and st["shop"][0]["price"] == 9, "가게에는 고친 값이 보인다")
        ok(st["tickets"][0]["name"] == "게임 30분권", "이미 산 이용권은 그대로다")
        before = bal(st, "kid1")["balance"]
        ok(kid1.call("/api/shop/buy", {"item": "game30"})[0] == 200 and bal(kid1.state(), "kid1")["balance"] == before - 9,
           "새 값(9점)으로 산다")
        ok(dad.call("/api/shop/update", {"key": "nope", "name": "x", "price": 1})[0] == 400, "없는 이용권은 고칠 수 없다")
        # 순서와 지우기
        ok(dad.call("/api/shop/move", {"key": "game30", "direction": "down"})[0] == 200, "순서를 바꾼다")
        ok([i["name"] for i in dad.state()["shop"]] == ["영화 보기", "게임 1시간권"], "순서가 바뀐다")
        ok(dad.call("/api/shop/move", {"key": "game30", "direction": "sideways"})[0] == 400, "위나 아래만 된다")
        ok(dad.call("/api/shop/delete", {"key": "game30"})[0] == 200, "이용권을 지운다")
        st = kid1.state()
        ok([i["name"] for i in st["shop"]] == ["영화 보기"], "지운 이용권은 가게에서 사라진다")
        ok(kid1.call("/api/shop/buy", {"item": "game30"})[0] == 400, "지운 이용권은 살 수 없다")
        ok(len(st["tickets"]) == 2, "이미 산 이용권은 남아 있고 쓸 수 있다")
        ok(kid1.call("/api/ticket/use", {"id": st["tickets"][0]["id"]})[0] == 200, "지운 이용권도 가진 것은 쓸 수 있다")
        ok(dad.call("/api/shop/delete", {"key": "game30"})[0] == 400, "이미 지운 것은 다시 못 지운다")
    finally:
        proc.kill()


def test_events(tmp):
    print("[9c] 시간 제한 이벤트 — 만들기, 시작, 시간 안에 다 했어요, 시간 지남, 부모 확인")
    import datetime as dt
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "praise_bank" / "app"))
    from store import RuleError, Store
    # (1) 서버: 권한과 흐름
    proc, base = start({"members": MEMBERS, "practice_mode": True}, tmp)
    try:
        dad, kid1, kid2 = Client(base, "dad"), Client(base, "kid1"), Client(base, "kid2")
        ok(dad.state()["events"] == [] and dad.state()["event_runs"] == [], "처음에는 이벤트가 없다")
        ok(kid1.call("/api/events/add", {"name": "양치하기", "points": 1, "minutes": 5})[0] == 403, "아이는 이벤트를 만들 수 없다")
        ok(dad.call("/api/events/add", {"name": "양치하기", "emoji": "🪥", "points": 2, "minutes": 5})[0] == 200, "부모가 이벤트를 만든다")
        ok(dad.call("/api/events/add", {"name": "옷 정리하기", "points": 1, "minutes": 10})[0] == 200, "하나 더 만든다")
        ok(dad.call("/api/events/add", {"name": "", "points": 1, "minutes": 5})[0] == 400, "이름이 없으면 안 된다")
        ok(dad.call("/api/events/add", {"name": "길다", "points": 1, "minutes": 121})[0] == 400, "121분은 안 된다")
        ok(dad.call("/api/events/add", {"name": "짧다", "points": 1, "minutes": 0})[0] == 400, "0분은 안 된다")
        evs = dad.state()["events"]
        ok([e["name"] for e in evs] == ["양치하기", "옷 정리하기"] and evs[0]["minutes"] == 5, "만든 순서대로 보인다")
        eid = evs[0]["id"]
        ok(kid1.call("/api/events/start", {"id": eid, "children": ["kid1"]})[0] == 403, "아이는 이벤트를 시작시킬 수 없다")
        ok(dad.call("/api/events/start", {"id": eid, "children": ["nobody"]})[0] == 400, "없는 아이에게는 못 시킨다")
        ok(dad.call("/api/events/start", {"id": eid, "children": []})[0] == 400, "아무도 안 고르면 안 된다")
        ok(kid1.state()["event"]["run"] is None, "시작 전에는 아이 화면에 이벤트가 없다")
        ok(dad.call("/api/events/start", {"id": eid, "children": ["kid1"]})[0] == 200, "부모가 첫째에게 시작시킨다")
        run = kid1.state()["event"]["run"]
        ok(run and run["name"] == "양치하기" and 0 < run["left"] <= 300, "첫째 화면에 남은 시간이 뜬다")
        ok(kid2.state()["event"]["run"] is None, "둘째에게는 안 뜬다")
        ok(len(dad.state()["event_runs"]) == 1, "부모 화면에 하는 중인 이벤트가 뜬다")
        ok(dad.call("/api/events/start", {"id": eid, "children": ["kid1", "kid2"]})[0] == 400
           and kid2.state()["event"]["run"] is None, "이미 하는 아이가 있으면 아무에게도 시작하지 않는다")
        _, out = dad.call("/api/dev/outbox")
        ok("이벤트 시작" in json.dumps(out, ensure_ascii=False), "아이 폰 알림이 나간다")
        ok(kid2.call("/api/event/finish", {"id": run["id"]})[0] == 400, "다른 아이의 이벤트는 끝낼 수 없다")
        ok(dad.call("/api/event/finish", {"id": run["id"]})[0] == 403, "부모는 아이 대신 끝낼 수 없다")
        ok(kid1.call("/api/event/finish", {"id": run["id"]})[0] == 200, "시간 안에 다 했어요")
        st = kid1.state()
        ok(st["event"]["run"] is None and st["event"]["recent"]["state"] == "done", "끝난 이벤트는 '확인 기다림'으로 보인다")
        ok(bal(st, "kid1")["balance"] == 0, "부모가 확인하기 전에는 점수가 없다")
        pend = dad.state()["pending"]
        ok(len(pend) == 1 and pend[0]["points"] == 2 and "양치하기" in pend[0]["reason"], "부모 확인 목록에 요청이 온다")
        ok(kid1.call("/api/event/finish", {"id": run["id"]})[0] == 400, "두 번 끝낼 수 없다")
        ok(dad.call("/api/decide", {"id": pend[0]["id"], "approve": True})[0] == 200, "부모가 좋아요를 누르면")
        ok(bal(kid1.state(), "kid1")["balance"] == 2, "점수가 들어간다")
        # 그만두기, 고치기, 순서, 지우기
        dad.call("/api/events/start", {"id": eid, "children": ["kid2"]})
        rid = dad.state()["event_runs"][0]["id"]
        ok(dad.call("/api/events/cancel", {"id": rid})[0] == 200 and dad.state()["event_runs"] == [], "부모가 그만두게 한다")
        ok(kid2.call("/api/event/finish", {"id": rid})[0] == 400, "그만둔 이벤트는 끝낼 수 없다")
        ok(dad.call("/api/events/update", {"id": eid, "name": "이 닦기", "emoji": "🪥", "points": 3, "minutes": 4})[0] == 200
           and dad.state()["events"][0]["name"] == "이 닦기", "이벤트를 고친다")
        ok(dad.call("/api/events/move", {"id": eid, "direction": "down"})[0] == 200
           and dad.state()["events"][1]["name"] == "이 닦기", "순서를 바꾼다")
        ok(dad.call("/api/events/delete", {"id": eid})[0] == 200 and len(dad.state()["events"]) == 1, "이벤트를 지운다")
        ok(dad.call("/api/events/start", {"id": eid, "children": ["kid1"]})[0] == 400, "지운 이벤트는 시작할 수 없다")
    finally:
        proc.kill()
    # (2) 시간이 지나면: 시계를 바꿔 끼운 저장소로 검사
    kst = dt.timezone(dt.timedelta(hours=9))
    now = {"t": dt.datetime(2026, 12, 14, 19, 0, tzinfo=kst)}
    store = Store(str(Path(tmp) / "e.db"), practice=True)
    store.clock = lambda: now["t"].astimezone(dt.timezone.utc)
    store.add_event("양치하기", 2, 5, "🪥")
    eid = store.events()[0]["id"]
    run = store.start_event(eid, ["kid1"])[0]
    now["t"] += dt.timedelta(minutes=4, seconds=59)
    ok(store.event_info("kid1")["run"]["left"] == 1, "4분 59초 뒤에는 1초 남았다")
    now["t"] += dt.timedelta(seconds=3)   # 제한 시간을 2초 넘김: 통신 시간으로 봐 준다
    ok(store.finish_event("kid1", run["id"])["points"] == 2, "제한 시간 직후 몇 초는 봐 준다")
    run = store.start_event(eid, ["kid1"])[0]
    now["t"] += dt.timedelta(minutes=5, seconds=7)
    try:
        store.finish_event("kid1", run["id"]); late = False
    except RuleError:
        late = True
    ok(late, "시간이 지나면 다 했어요를 눌러도 안 된다")
    info = store.event_info("kid1")
    ok(info["run"] is None and info["recent"]["state"] == "expired", "시간이 지난 이벤트는 '시간이 지남'으로 보인다")
    ok(len(store.pending("kid1")) == 1, "시간이 지난 것은 부모 요청이 되지 않는다")
    now["t"] += dt.timedelta(minutes=11)
    ok(store.event_info("kid1")["recent"] is None, "10분이 지나면 아이 화면에서 사라진다")
    ok(len(store.start_event(eid, ["kid1"])) == 1, "시간이 지난 뒤에는 다시 시작시킬 수 있다")


def test_morning(tmp):
    print("[10] 아침 기상 미션 — 토요일만 쉼, 6:00~7:30, 5분, 하루 한 번, 1점")
    import datetime as dt
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "praise_bank" / "app"))
    import morning
    from store import RuleError, Store
    kst = dt.timezone(dt.timedelta(hours=9))
    now = {"t": dt.datetime(2026, 12, 14, 5, 59, tzinfo=kst)}    # 2026-12-14 는 월요일
    store = Store(str(Path(tmp) / "m.db"), practice=True)
    store.clock = lambda: now["t"].astimezone(dt.timezone.utc)
    steps = {"n": 1000}    # 폰의 걸음 수 센서 값 (계속 늘어나는 숫자)
    store.steps_reader = lambda child: steps["n"]

    def at(day, h, m, s=0):
        now["t"] = dt.datetime(2026, 12, day, h, m, s, tzinfo=kst)

    def refused(func, *args):
        try:
            func(*args)
        except RuleError:
            return True
        return False

    day = dt.date(2026, 12, 14)
    good = [q["answer"] for q in morning.mission_for(day)["quiz"]]
    bad = [(a + 1) % 3 for a in good]
    ok(not store.morning_info("kid1")["open"] and refused(store.morning_start, "kid1"), "6시 전에는 시작할 수 없다")
    at(14, 6, 0)
    info = store.morning_info("kid1")
    ok(info["open"] and not info["started"], "월요일 6시부터 카드가 열린다")
    ok("answer" not in json.dumps(info), "아이에게 보내는 내용에는 정답이 없다")
    ok(refused(store.morning_finish, "kid1", good), "시작하기 전에는 끝낼 수 없다")
    store.morning_start("kid1")
    store.morning_start("kid1")    # 두 번 눌러도 괜찮다 (처음 시작한 때가 그대로)
    at(14, 6, 4, 59)
    ok(refused(store.morning_finish, "kid1", good) and store.balance("kid1") == 0, "5분이 안 지나면 끝낼 수 없다")
    ok(0 < store.morning_info("kid1")["wait"] <= 1, "남은 시간이 보인다")
    at(14, 6, 5, 0)
    res = store.morning_finish("kid1", bad)
    ok(res["ok"] is False and res["wrong"] == [0, 1, 2] and store.balance("kid1") == 0, "틀리면 점수가 안 들어가고 틀린 문제를 알려 준다")
    res = store.morning_finish("kid1", [good[0], bad[1], good[2]])
    ok(res["wrong"] == [1], "틀린 문제만 알려 준다")
    ok(store.morning_info("kid1")["steps"] == 0 and store.morning_info("kid1")["steps_needed"] == 50, "시작할 때는 0걸음으로 보인다")
    res = store.morning_finish("kid1", good)
    ok(res["ok"] is False and res.get("short") == 50 and store.balance("kid1") == 0, "퀴즈를 맞혀도 걷지 않으면 성공이 아니다")
    steps["n"] = 1049
    ok(store.morning_info("kid1")["steps"] == 49 and store.morning_finish("kid1", good).get("short") == 1, "49걸음이면 1걸음 남았다고 알려 준다")
    ok(refused(store.morning_ask, "kid1", good), "걸음 수가 읽히면 대신 확인을 부탁할 수 없다")
    steps["n"] = 1050
    ok(store.morning_finish("kid1", bad)["wrong"] == [0, 1, 2], "걸음을 채워도 퀴즈를 틀리면 점수가 없다")
    ok(store.morning_finish("kid1", good)["ok"] and store.balance("kid1") == 2, "퀴즈를 맞히고 50걸음을 걸으면 2점이 들어간다")
    ok(any(h["kind"] == "morning" and h["points"] == 2 for h in store.history("kid1")), "점수 일기에 아침 미션이 남는다")
    ok(refused(store.morning_finish, "kid1", good) and refused(store.morning_start, "kid1") and store.balance("kid1") == 2,
       "같은 날 두 번은 받을 수 없다")
    ok(store.morning_info("kid1")["done"] and store.morning_status()["done"] == {"kid1": True}, "끝낸 것이 보인다")
    ok(store.morning_info("kid2")["started"] is False, "다른 아이는 따로 한다")
    # 걸음 수 센서를 못 읽는 아이: 퀴즈를 맞히면 엄마 아빠에게 확인을 부탁한다
    store.steps_reader = lambda child: None
    store.morning_wait = 0    # 걸음 수만 보려고 기다리는 시간은 없앤다
    store.morning_start("kid2")
    ok(store.morning_info("kid2")["steps_ok"] is False, "센서를 못 읽으면 못 읽는다고 알려 준다")
    ok(store.morning_finish("kid2", good).get("nosensor") is True and store.balance("kid2") == 0, "센서를 못 읽으면 스스로 끝낼 수 없다")
    ok(refused(store.morning_ask, "kid2", bad), "퀴즈를 틀리면 확인을 부탁할 수 없다")
    asked = store.morning_ask("kid2", good)
    ok(asked["points"] == 2 and len(store.pending("kid2")) == 1 and store.balance("kid2") == 0, "엄마 아빠에게 확인 요청이 가고 점수는 아직 없다")
    ok(refused(store.morning_ask, "kid2", good) and refused(store.morning_finish, "kid2", good), "같은 날 또 부탁하거나 끝낼 수 없다")
    store.decide(asked["id"], True, "dad")
    ok(store.balance("kid2") == 2, "엄마 아빠가 '해도 좋아요'를 누르면 1점이 들어간다")
    store.steps_reader = lambda child: steps["n"]
    at(14, 7, 29, 59)
    ok(store.morning_info("kid1")["open"], "7시 29분 59초까지는 보인다")
    at(14, 7, 30)
    ok(not store.morning_info("kid1")["open"], "7시 30분이 되면 카드가 사라진다")
    ok(refused(store.morning_start, "kid2"), "7시 30분 뒤에는 시작할 수 없다")
    at(15, 6, 30)
    ok(not store.morning_info("kid1")["done"] and store.morning_info("kid1")["open"], "다음 날은 다시 할 수 있다")
    at(12, 6, 30)
    ok(not store.morning_info("kid1")["open"], "토요일에는 열리지 않는다")
    at(13, 6, 30)
    ok(store.morning_info("kid1")["open"], "일요일에는 열린다")
    at(13, 7, 30)
    ok(not store.morning_info("kid1")["open"], "일요일도 7시 30분이 지나면 닫힌다")
    at(18, 7, 29)
    ok(store.morning_info("kid1")["open"], "금요일에는 열린다")
    steps["n"] = 2000
    store.morning_start("kid1")
    at(18, 7, 33)
    ok(store.morning_info("kid1")["open"], "7시 30분 전에 시작했으면 몇 분 더 보인다")
    ok(refused(store.morning_start, "kid2"), "7시 30분 뒤에는 새로 시작할 수 없다")
    steps["n"] = 2050
    good18 = [q["answer"] for q in morning.mission_for(dt.date(2026, 12, 18))["quiz"]]
    ok(store.morning_finish("kid1", good18)["ok"], "7시 30분 뒤라도 시작해 둔 아이는 끝낼 수 있다")
    at(18, 7, 36)
    ok(not store.morning_info("kid2")["open"] and not store.morning_info("kid1")["open"], "5분이 지나면 닫힌다")
    store.morning_extra = dt.datetime(2026, 12, 12, 8, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    at(12, 7, 50)
    ok(store.morning_info("kid1")["open"], "그날만 연 설정이면 토요일 7시 50분에도 열린다")
    at(12, 8, 6)
    ok(not store.morning_info("kid1")["open"], "정한 시각이 지나면 닫힌다")
    at(13, 7, 50)
    ok(not store.morning_info("kid1")["open"], "다른 날에는 그대로다")
    store.morning_extra = None
    at(12, 9, 0)
    ok(not store.morning_info("kid1")["open"], "토요일 9시에는 닫혀 있다")
    ok(refused(store.open_morning, 3) and refused(store.open_morning, 500), "열어 두는 시간은 5분~120분이다")
    store.open_morning(30)
    ok(store.morning_info("kid1")["open"] and store.morning_status()["forced_left"] > 1700, "엄마 아빠가 열면 30분 동안 열린다")
    at(12, 9, 29)
    ok(store.morning_info("kid1")["open"], "열어 둔 시간 안에는 계속 열려 있다")
    at(12, 9, 31)
    ok(not store.morning_info("kid1")["open"] and store.morning_status()["forced_left"] == 0, "열어 둔 시간이 지나면 닫힌다")
    at(12, 9, 0)
    store.close_morning()
    ok(not store.morning_info("kid1")["open"], "엄마 아빠가 바로 닫을 수 있다")
    store.open_morning(30)
    at(13, 9, 0)
    ok(not store.morning_info("kid1")["open"], "다음 날에는 열려 있지 않다")
    store.close_morning()
    ok(morning.mission_for(dt.date(2026, 12, 14)) == morning.mission_for(dt.date(2026, 12, 14))
       and morning.mission_for(dt.date(2026, 12, 14))["move"] != morning.mission_for(dt.date(2026, 12, 15))["move"],
       "미션은 날짜마다 바뀌고 하루 동안은 같다")
    ok(all(0 <= q["answer"] < len(q["options"]) for q in morning.QUIZ), "퀴즈 정답 번호가 보기 안에 있다")
    store.clear_practice()
    ok(store.morning_status()["done"] == {}, "연습 기록을 지우면 아침 미션 기록도 지워진다")

    print("   (서버로)")
    env = {"FAKE_NOW": "2026-12-14T06:30:00+09:00", "MORNING_WAIT": "1", "FAKE_STEPS": "5000"}
    os.makedirs(tmp + "/srv1"), os.makedirs(tmp + "/srv2")
    proc, base = start({"members": MEMBERS, "practice_mode": True}, tmp + "/srv1", env)
    try:
        dad, kid1 = Client(base, "dad"), Client(base, "kid1")
        ok(kid1.state()["morning"]["open"] and "answer" not in json.dumps(kid1.state()["morning"]), "서버: 월요일 아침에는 카드가 열리고 정답이 안 보인다")
        ok(dad.call("/api/morning/start", {})[0] == 403, "부모는 대신 시작할 수 없다")
        ok(kid1.call("/api/morning/open", {})[0] == 403, "서버: 아이는 아침 미션을 열 수 없다")
        ok(dad.call("/api/morning/open", {"minutes": 30})[0] == 200 and dad.state()["morning"]["forced_left"] > 1700, "서버: 부모는 아침 미션을 열 수 있다")
        ok(dad.call("/api/morning/open", {"minutes": 1})[0] == 400, "서버: 너무 짧게는 열 수 없다")
        ok(dad.call("/api/morning/close", {})[0] == 200 and dad.state()["morning"]["forced_left"] == 0, "서버: 부모가 닫는다")
        ok(kid1.call("/api/morning/finish", {"answers": good})[0] == 400, "시작 전에는 끝낼 수 없다")
        ok(kid1.call("/api/morning/start", {})[0] == 200, "시작한다")
        ok(kid1.call("/api/morning/finish", {"answers": good})[0] == 400 and bal(kid1.state(), "kid1")["balance"] == 0, "서버: 시간이 안 지나면 끝낼 수 없다")
        time.sleep(1.5)
        code, data = kid1.call("/api/morning/finish", {"answers": bad})
        ok(code == 200 and data["result"]["ok"] is False and bal(kid1.state(), "kid1")["balance"] == 0, "서버: 틀리면 점수가 없다")
        code, data = kid1.call("/api/morning/finish", {"answers": good})
        ok(code == 200 and data["result"].get("short") == 50 and bal(kid1.state(), "kid1")["balance"] == 0, "서버: 퀴즈를 맞혀도 걸음이 모자라면 점수가 없다")
        ok(kid1.state()["morning"]["steps"] == 0 and kid1.state()["morning"]["steps_ok"], "서버: 걸음 수가 화면 정보에 있다")
        ok(kid1.call("/api/morning/ask", {"answers": good})[0] == 400, "서버: 걸음 수가 읽히면 대신 확인을 부탁할 수 없다")
    finally:
        proc.kill()
    os.makedirs(tmp + "/srv3")
    proc, base = start({"members": MEMBERS, "practice_mode": True}, tmp + "/srv3", {"FAKE_NOW": "2026-12-14T06:30:00+09:00"})
    try:
        dad, kid1 = Client(base, "dad"), Client(base, "kid1")
        kid1.call("/api/morning/start", {})
        code, data = kid1.call("/api/morning/finish", {"answers": good})
        ok(code == 200 and data["result"].get("nosensor") is True, "서버: 센서가 없으면 스스로 끝낼 수 없다")
        ok(kid1.state()["morning"]["steps_ok"] is False, "서버: 센서가 없다는 것이 화면 정보에 있다")
        code, data = kid1.call("/api/morning/ask", {"answers": good})
        ok(code == 200 and data["result"]["asked"] and any(r["kind"] == "points" for r in dad.state()["pending"]), "서버: 대신 확인 부탁이 엄마 아빠 화면에 온다")
        ok(Client(base, "kid2").call("/api/morning/ask", {"answers": good})[0] == 400, "서버: 시작하지 않은 아이는 부탁할 수 없다")
    finally:
        proc.kill()
    proc, base = start({"members": MEMBERS, "practice_mode": True}, tmp + "/srv2", {"FAKE_NOW": "2026-12-12T06:30:00+09:00"})
    try:
        ok(Client(base, "kid1").state()["morning"]["open"] is False, "서버: 토요일에는 카드가 닫혀 있다")
    finally:
        proc.kill()


def test_morning_tag(tmp):
    print("[10b] 아침 미션 — NFC 스티커 찍기 + 걸음 (설정 morning_tag)")
    import datetime as dt
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "praise_bank" / "app"))
    import morning
    from store import RuleError, Store
    kst = dt.timezone(dt.timedelta(hours=9))
    now = {"t": dt.datetime(2026, 12, 14, 6, 0, tzinfo=kst)}
    store = Store(str(Path(tmp) / "t.db"), practice=True)
    store.clock = lambda: now["t"].astimezone(dt.timezone.utc)
    store.morning_wait = 0
    store.morning_tag, store.morning_tag_place = True, "화장실"
    steps, scan = {"n": 1000}, {"v": False}
    store.steps_reader = lambda child: steps["n"]
    store.tag_reader = lambda child: scan["v"]

    def refused(func, *args):
        try:
            func(*args)
        except RuleError:
            return True
        return False

    good = [q["answer"] for q in morning.mission_for(dt.date(2026, 12, 14))["quiz"]]
    store.morning_start("kid1")
    info = store.morning_info("kid1")
    ok(info["tag_required"] and info["tag_place"] == "화장실" and info["tag_scanned"] is False and info["tag_ok"], "스티커 정보가 화면에 간다")
    steps["n"] = 1050
    res = store.morning_finish("kid1", good)
    ok(res.get("notag") is True and store.balance("kid1") == 0, "걸음을 채워도 스티커를 안 찍으면 점수가 없다")
    ok(refused(store.morning_ask, "kid1", good), "스티커와 걸음이 읽히면 대신 확인을 부탁할 수 없다")
    # 시작하기 전에 찍은 것은 세지 않는다
    scan["v"] = dt.datetime(2026, 12, 14, 5, 59, tzinfo=kst)
    ok(store.morning_finish("kid1", good).get("notag") is True and store.morning_info("kid1")["tag_scanned"] is False,
       "시작하기 전에 찍은 스티커는 세지 않는다")
    scan["v"] = dt.datetime(2026, 12, 14, 6, 0, 30, tzinfo=kst)
    steps["n"] = 1049
    ok(store.morning_finish("kid1", good).get("short") == 1, "스티커를 찍어도 걸음이 모자라면 점수가 없다")
    steps["n"] = 1050
    ok(store.morning_finish("kid1", good)["ok"] and store.balance("kid1") == 2, "스티커를 찍고 50걸음을 걸으면 2점이 들어간다")
    # 스티커를 못 읽으면 엄마 아빠에게 확인을 부탁할 수 있다
    store.tag_reader = lambda child: None
    store.morning_start("kid2")
    ok(store.morning_info("kid2")["tag_ok"] is False, "스티커를 못 읽으면 못 읽는다고 알려 준다")
    ok(store.morning_finish("kid2", good).get("nosensor") is True, "스티커를 못 읽으면 스스로 끝낼 수 없다")
    asked = store.morning_ask("kid2", good)
    ok(asked["points"] == 2 and len(store.pending("kid2")) == 1, "확인 요청이 엄마 아빠에게 간다")
    # 설정이 없으면 예전처럼 걸음만 본다
    store.morning_tag = False
    now["t"] = dt.datetime(2026, 12, 15, 6, 0, tzinfo=kst)
    store.tag_reader = lambda child: False
    store.morning_start("kid1")
    steps["n"] = 3000
    store.morning_start("kid2")
    steps["n"] = 3050
    good15 = [q["answer"] for q in morning.mission_for(dt.date(2026, 12, 15))["quiz"]]
    ok("tag_required" in store.morning_info("kid1") and store.morning_info("kid1")["tag_required"] is False, "스티커 설정이 없으면 필요 없다고 나온다")
    ok(store.morning_finish("kid2", good15)["ok"], "스티커 설정이 없으면 걸음만으로 끝난다")


def test_reset(tmp):
    print("[11] 진짜 기록 처음부터 다시 시작 (reset_real_data)")
    os.makedirs(tmp + "/r")
    opts = {"members": MEMBERS, "practice_mode": False, "reset_real_data": "t1"}

    def run(options, extra=None):
        proc, base = start(options, tmp + "/r", extra)
        return proc, Client(base, "dad")

    proc, dad = run({"members": MEMBERS, "practice_mode": False})
    try:
        dad.call("/api/give", {"child": "kid1", "points": 2, "reason": "시험"})
        ok(bal(dad.state(), "kid1")["balance"] == 2, "지우기 전에는 2점")
    finally:
        proc.kill()
    proc, dad = run(opts)
    try:
        ok(bal(dad.state(), "kid1")["balance"] == 0, "설정에 글자를 적고 시작하면 0점으로 돌아간다")
        ok(any(f.startswith("praise_bank.before-reset-t1") for f in os.listdir(tmp + "/r")), "지우기 전 저장 파일이 복사돼 있다")
        dad.call("/api/give", {"child": "kid1", "points": 1, "reason": "다시"})
    finally:
        proc.kill()
    proc, dad = run(opts)
    try:
        ok(bal(dad.state(), "kid1")["balance"] == 1, "같은 글자로 다시 시작해도 또 지우지 않는다")
    finally:
        proc.kill()
    opts["reset_real_data"] = "t2"
    proc, dad = run(opts)
    try:
        ok(bal(dad.state(), "kid1")["balance"] == 0, "다른 글자를 적으면 다시 한 번 지운다")
    finally:
        proc.kill()
    os.makedirs(tmp + "/r2")
    Path(tmp, "r2", "options.json").write_text("{}", encoding="utf-8")
    proc, base = start({"members": MEMBERS, "practice_mode": True, "reset_real_data": "p"}, tmp + "/r2")
    try:
        ok(not any("before-reset" in f for f in os.listdir(tmp + "/r2")), "연습 모드에서는 지우지 않는다")
    finally:
        proc.kill()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test_flow(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_addon_mode(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_label_cleanup(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_old_database(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_wait_rules(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_treasure_hunt(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_game_report(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_shop(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_shop_manage(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_events(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_morning(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_morning_tag(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_reset(tmp)
    print(f"\n모두 통과 ({checks}개)")
