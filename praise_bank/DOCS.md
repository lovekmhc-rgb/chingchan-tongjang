# 칭찬통장

착한 일을 하면 칭찬 점수를 받고, 모은 점수를 돈으로 바꾸는 우리 가족 통장입니다.

## 설정

| 항목 | 뜻 |
|---|---|
| `point_value` | 1점이 몇 원인지 (기본 100) |
| `practice_mode` | `true` 면 연습 모드. 누른 것이 연습 기록으로만 남고 진짜 점수와 섞이지 않습니다. |
| `allow_minus` | `true` 면 엄마 아빠가 점수를 깎을 수 있습니다. |
| `members` | 가족 목록 (아래 참고) |

### members

| 칸 | 뜻 |
|---|---|
| `id` | 영어 소문자·숫자·`_` 로 된 이름표. 한번 정하면 바꾸지 않습니다(점수 기록이 이 이름표에 쌓입니다). |
| `name` | 화면에 보이는 이름 |
| `role` | `parent`(엄마 아빠) 또는 `child`(아이) |
| `ha_user` | 그 사람의 HA **로그인 아이디**. 비워 두면 들어올 수 없습니다. |
| `notify` | 폰 알림 서비스 이름. 예: `mobile_app_kid1_phone` (비워 두면 알림을 보내지 않습니다) |
| `character` | 아이의 캐릭터 고양이. `yellow`(노란 고양이) 또는 `black`(검은 고양이). 비워 두면 그림이 없습니다. |
| `character_name` | 캐릭터 이름. 적어 둘 수 있지만 지금은 화면에 보이지 않습니다. |
| `background` | 그 사람 화면의 바탕색. `sky`(하늘색), `yellow`(연한 노란색), `pink`(연한 분홍색), `mint`(연한 초록색), `purple`(연한 보라색). 비워 두면 하늘색입니다. |

`ha_user` 를 모르면 그 사람 폰에서 칭찬통장을 한 번 열어 보세요.
"아직 등록되지 않은 사용자" 화면에 로그인 아이디가 나옵니다. 그 값을 적고 앱을 다시 시작하면 됩니다.

`notify` 는 HA 의 **개발자 도구 → 동작**에서 `notify.mobile_app_` 을 검색하면 나오는 이름입니다.

설정을 바꾼 뒤에는 앱을 **다시 시작**해야 적용됩니다.

## HA 와 주고받는 것

**이벤트** `praise_bank` — 점수에 무슨 일이 생길 때마다 발생합니다. 자동화의 트리거로 쓰세요(스피커 방송 등).

| 데이터 | 뜻 |
|---|---|
| `action` | `give` `take` `request` `request_approved` `request_rejected` `exchange_request` `exchange_approved` `exchange_rejected` |
| `child` / `child_id` | 아이 이름 / 이름표 |
| `actor` | 처리한 사람 이름 |
| `points`, `won`, `balance` | 점수, 금액, 처리 뒤 남은 점수 |
| `reason`, `note` | 이유, 거절 메모 |
| `title`, `message` | 폰 알림에 쓴 문구 그대로 |
| `practice` | 연습 모드였는지 |

**센서** `sensor.praise_bank_<id>` — 아이별 점수. 속성: `won`(금액), `pending`(기다리는 요청 수).
연습 모드에서는 올리지 않습니다.

## 자료 보관

점수 기록은 앱의 `/data/praise_bank.db` 에 있고 HA 백업에 함께 들어갑니다.
잔액을 직접 고치지 않고 거래를 한 줄씩 쌓아 합산하는 통장 방식입니다.
