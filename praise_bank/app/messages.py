"""알림 문구 모음.

폰 알림에 뜨는 제목(title)과 내용(body)이다. 아이들과 함께 마음대로 바꿔 보자.
중괄호 안의 낱말은 그때그때 실제 값으로 바뀐다.

  {child}   아이 이름        {actor}  처리한 사람 이름
  {points}  점수             {won}    돈으로 바꾼 금액
  {reason}  이유             {balance} 처리 뒤 남은 점수
  {note}    거절할 때 적은 메모

to: 누구에게 보낼지 — "child"(그 아이) 또는 "parents"(엄마 아빠 모두)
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
    "request": {
        "to": "parents",
        "title": "{child}의 점수 요청",
        "body": "{reason} · {points}점",
    },
    "request_approved": {
        "to": "child",
        "title": "요청 승인 +{points}점",
        "body": "{reason} (지금 {balance}점)",
    },
    "request_rejected": {
        "to": "child",
        "title": "요청이 거절됐어요",
        "body": "{reason} {note}",
    },
    "exchange_request": {
        "to": "parents",
        "title": "{child}의 환전 신청",
        "body": "{points}점 → {won}원",
    },
    "exchange_approved": {
        "to": "child",
        "title": "환전 완료",
        "body": "{points}점 → {won}원 (남은 점수 {balance}점)",
    },
    "exchange_rejected": {
        "to": "child",
        "title": "환전 신청이 거절됐어요",
        "body": "{points}점 {note}",
    },
}
