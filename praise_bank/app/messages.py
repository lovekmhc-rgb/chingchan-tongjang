"""알림 문구 모음.

폰 알림에 뜨는 제목(title)과 내용(body)이다. 아이들과 함께 마음대로 바꿔 보자.
중괄호 안의 낱말은 그때그때 실제 값으로 바뀐다.

  {child}   아이 이름        {actor}  처리한 사람 이름
  {points}  점수             {won}    돈으로 바꾼 금액
  {reason}  이유             {balance} 처리 뒤 남은 점수
  {note}    거절할 때 적은 메모    {minutes} 보물찾기 시간(분)

to: 누구에게 보낼지 — "child"(그 아이), "parents"(엄마 아빠 모두), "children"(아이들 모두)
"""

MESSAGES = {
    "give": {
        "to": "child",
        "title": "칭찬 점수 +{points}점",
        "body": "{actor}: {reason} (지금 {balance}점)",
    },
    "take": {
        "to": "child",
        "title": "점수 {points}점",
        "body": "{actor}: {reason} (지금 {balance}점)",
    },
    "revoke": {
        "to": "child",
        "title": "점수 취소 {points}점",
        "body": "{actor}: {reason} (지금 {balance}점)",
    },
    "request": {
        "to": "parents",
        "title": "{child}: 점수 주세요!",
        "body": "{reason} · {points}점",
    },
    "request_approved": {
        "to": "child",
        "title": "좋아요! +{points}점",
        "body": "{reason} (지금 {balance}점)",
    },
    "request_rejected": {
        "to": "child",
        "title": "이번에는 다음에",
        "body": "{reason} {note}",
    },
    "exchange_request": {
        "to": "parents",
        "title": "{child}: 돈으로 바꿔 주세요",
        "body": "{points}점 → {won}원",
    },
    "exchange_approved": {
        "to": "child",
        "title": "돈으로 바꿨어요",
        "body": "{points}점 → {won}원 (남은 점수 {balance}점)",
    },
    "exchange_rejected": {
        "to": "child",
        "title": "돈으로 바꾸기는 다음에",
        "body": "{points}점 {note}",
    },
    # 칭찬 가게 (이용권). {reason} 자리에 이용권 이름이 들어간다.
    "shop_buy": {
        "to": "parents",
        "title": "{child}: 이용권을 샀어요",
        "body": "{reason} · {points}점 (지금 {balance}점)",
    },
    "ticket_use": {
        "to": "parents",
        "title": "{child}: 이용권을 쓰고 싶어요!",
        "body": "{reason} — 칭찬통장에서 확인해 주세요",
    },
    "ticket_ok": {
        "to": "child",
        "title": "이용권 OK! 🎉",
        "body": "{reason} — 지금 해도 좋아요!",
    },
    "ticket_later": {
        "to": "child",
        "title": "이용권은 조금 이따가",
        "body": "{reason} — 이용권은 그대로 있어요. 다음에 다시 눌러 봐요!",
    },
    # 시간 제한 이벤트. {reason} 자리에 "이름 (제한 시간)" 이 들어간다.
    "event_start": {
        "to": "child",
        "title": "⏱️ 이벤트 시작!",
        "body": "{actor}: {reason} — 시간 안에 끝내면 {points}점!",
    },
    # 아침 기상 미션
    "morning_done": {
        "to": "child",
        "title": "☀️ 아침 미션 성공! +{points}점",
        "body": "일찍 일어나서 멋져요! (지금 {balance}점)",
    },
    # 보물찾기
    "treasure": {
        "to": "parents",
        "title": "{child}: 보물 상자를 열었어요!",
        "body": "{reason} · +{points}점 (끝내기 때 확인해서 통장에 넣어요)",
    },
    "treasure_all_child": {
        "to": "child",
        "title": "🎉 모든 보물을 찾았어요!",
        "body": "대단해요! 아빠가 점수를 확인하면 통장에 들어가요.",
    },
    "treasure_all_done": {
        "to": "parents",
        "title": "🎉 모든 보물을 다 찾았어요!",
        "body": "{names} 모두 보물을 다 찾았어요. 끝내기를 눌러 점수를 확인해 주세요.",
    },
    "treasure_found": {
        "to": "child",
        "title": "🎁 보물을 찾았어요!",
        "body": "눌러서 보물 상자를 열어 봐요!",
    },
    "treasure_again": {
        "to": "child",
        "title": "😢 이미 찾은 보물이에요",
        "body": "{name}은 벌써 열었어요. 다른 보물을 찾아 봐요!",
    },
    "hunt_start": {
        "to": "children",
        "title": "🗺️ 보물찾기 시작!",
        "body": "{minutes}분 동안 숨은 보물을 찾아요. 스티커에 폰을 대 보세요!",
    },
    "hunt_end": {
        "to": "children",
        "title": "보물찾기 끝!",
        "body": "수고했어요. 찾은 상자는 칭찬통장에서 열 수 있어요.",
    },
}
