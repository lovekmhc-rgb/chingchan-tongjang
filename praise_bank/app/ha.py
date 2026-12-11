"""Home Assistant 로 나가는 통로.

HA 앱으로 실행되면 Supervisor 가 넣어 주는 SUPERVISOR_TOKEN 으로 Core API 를 부른다.
PC 에서 개발할 때는 토큰이 없으므로 실제로 보내지 않고 outbox 에 적어만 둔다.

나가는 것 세 가지
  1) 폰 알림      notify.<서비스>            (설정의 members[].notify)
  2) 이벤트       praise_bank                (HA 자동화가 받아 스피커 방송 등에 쓴다)
  3) 센서         sensor.praise_bank_<id>    (대시보드 카드용 점수)
"""
import json
import queue
import threading
import urllib.error
import urllib.request

BASE = "http://supervisor/core/api"
EVENT_TYPE = "praise_bank"


class HA:
    def __init__(self, token=None, log=print, open_url=""):
        self.token = token
        self.open_url = open_url    # 알림을 눌렀을 때 열 화면 (HA 안의 칭찬통장 주소)
        self.log = log
        self.outbox = []            # 개발 모드에서 "보냈다 치고" 적어 두는 곳
        self._queue = queue.Queue()
        threading.Thread(target=self._worker, daemon=True).start()

    @property
    def live(self):
        return bool(self.token)

    # -- 밖에서 쓰는 함수 ----------------------------------------------------
    def notify(self, service, title, message):
        if not service:
            return
        service = service.removeprefix("notify.")
        payload = {"title": title, "message": message}
        if self.open_url:
            # 안드로이드는 clickAction, 아이폰은 url 을 본다.
            payload["data"] = {"clickAction": self.open_url, "url": self.open_url}
        self._send(f"/services/notify/{service}", payload)

    def fire(self, data):
        self._send(f"/events/{EVENT_TYPE}", data)

    def get_json(self, path):
        """HA 에서 읽어 온다 (바로 기다려서). 못 읽으면 None."""
        if not self.live:
            return None
        try:
            req = urllib.request.Request(BASE + path, headers={"Authorization": f"Bearer {self.token}"})
            with urllib.request.urlopen(req, timeout=10) as res:
                return json.loads(res.read())
        except Exception as err:
            self.log(f"[ha] {path} 읽기 실패: {err!r}")
            return None

    def template(self, text):
        """HA 템플릿 한 줄을 계산한 결과 글자. 못 하면 빈 글자."""
        if not self.live:
            return ""
        try:
            req = urllib.request.Request(
                BASE + "/template", data=json.dumps({"template": text}).encode("utf-8"),
                headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
                method="POST")
            with urllib.request.urlopen(req, timeout=10) as res:
                return res.read().decode("utf-8").strip()
        except Exception as err:
            self.log(f"[ha] 템플릿 실패: {err!r}")
            return ""

    def set_sensor(self, member_id, name, balance, point_value, pending):
        self._send(
            f"/states/sensor.praise_bank_{member_id}",
            {
                "state": balance,
                "attributes": {
                    "friendly_name": f"{name} 칭찬 점수",
                    "unit_of_measurement": "점",
                    "icon": "mdi:star-circle",
                    "won": balance * point_value,
                    "pending": pending,
                },
            },
        )

    # -- 내부 ---------------------------------------------------------------
    def _send(self, path, payload):
        if not self.live:
            self.outbox.append({"path": path, "payload": payload})
            del self.outbox[:-200]
            return
        self._queue.put((path, payload))

    def _worker(self):
        # 화면 응답이 HA 호출 때문에 느려지지 않도록 뒤에서 차례로 보낸다.
        while True:
            path, payload = self._queue.get()
            try:
                req = urllib.request.Request(
                    BASE + path,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {self.token}",
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as res:
                    res.read()
            except urllib.error.HTTPError as err:
                self.log(f"[ha] {path} 실패: HTTP {err.code}")
            except Exception as err:  # 네트워크 오류 등. 앱은 계속 돌아야 한다.
                self.log(f"[ha] {path} 실패: {err}")
