# 칭찬통장

착한 일을 하면 칭찬 점수를 받고, 모은 점수를 돈으로 바꾸는 우리 가족 통장.
지금은 **동작만 하는 밋밋한 뼈대**다. 이름, 색, 그림, 문구, 칭찬 항목은 아이들과 함께 정한다.

## 폴더

```
praise_bank/          ← HA 앱
  config.yaml         앱 정보와 설정 항목 (버전도 여기)
  Dockerfile          HA 가 앱을 만드는 방법
  DOCS.md             설정 설명 (HA 앱 화면의 "문서" 탭)
  app/
    server.py         서버: 주소 처리, 누가 접속했는지, 권한
    store.py          통장: 점수 기록과 규칙
    ha.py             HA 로 보내는 알림·이벤트·센서
    messages.py       알림 문구  ← 아이들과 바꿀 곳
    static/           화면 (index.html, style.css, app.js)  ← 아이들과 바꿀 곳
repository.yaml       HA 앱 저장소 정보
tests/test_flow.py    자동 점검 (65가지)
```

## PC 에서 돌려 보기

파이썬 3.9 이상만 있으면 된다. 따로 설치할 것은 없다.

```
python praise_bank/app/server.py
```

브라우저에서 http://localhost:8099 을 열고 가족을 고른다. 오른쪽 위에서 다른 가족으로 바꿔 볼 수 있다
(이 "가족 바꾸기"는 PC 에서만 나온다). 기록은 `dev_data/` 에 쌓이고, 지우면 처음으로 돌아간다.

고친 뒤 점검:

```
python tests/test_flow.py
```

## HA 에 올리기

이 저장소는 Home Assistant 앱 저장소 형식이다.

1. HA 에서 설정 → 앱 → 앱 설치 → 오른쪽 위 메뉴 "저장소" → 이 저장소 주소를 추가한다.
2. 스토어에 나타난 "칭찬통장"을 설치한다.
3. "구성" 탭에서 members 를 우리 가족에 맞게 고치고(`ha_user` 는 HA 로그인 아이디) 시작한다. "사이드바에 표시"를 켠다.
4. 고친 내용을 올릴 때는 `praise_bank/config.yaml` 의 version 을 올려 커밋한다. HA 에서 "업데이트 확인" → 업데이트.

자세한 설정은 `praise_bank/DOCS.md`.

## 이미 되는 것

- 엄마 아빠: 아이 골라 점수 주기, 요청 승인/거절, 환전 처리, 칭찬 항목 고치기
- 아이: 내 점수와 내역 보기, 점수 요청, 환전 신청, 요청 취소
- 연습 모드: 마음껏 눌러 봐도 진짜 점수와 섞이지 않는다
- HA: 폰 알림, `praise_bank` 이벤트(스피커 방송용), 아이별 점수 센서

## 아이들과 정할 것

- 칭찬 항목과 점수, 점수 깎기를 둘지(`allow_minus`), 환전 규칙
- 앱 이름, 색, 그림, 화면 배치 (`static/`)
- 알림과 스피커 방송 문구 (`messages.py`)
