"""아침 기상 미션 자료.

토요일만 빼고 매일 아침에 칭찬통장을 열면 그날의 미션이 나온다. 휴대폰을 들고 걷는 미션 하나와 퀴즈 3문제다.
날짜로 고르기 때문에 하루 동안은 같은 미션이 나오고, 날마다 바뀐다.
아이들과 함께 미션과 퀴즈를 마음대로 더하거나 고쳐 보자. (answer 는 options 안에서 맞는 것의 번호, 0부터)
"""

MOVES = [
    {"emoji": "🐻", "title": "곰 걸음 산책",
     "steps": ["휴대폰을 꼭 들고 일어나요", "곰처럼 쿵쿵 걸어서 거실을 한 바퀴 돌아요", "화장실까지 갔다가 돌아와요"]},
    {"emoji": "🔎", "title": "색깔 탐험",
     "steps": ["휴대폰을 들고 집 안을 걸어요", "빨간색 물건을 하나 찾아요", "파란색 물건도 하나 찾아요"]},
    {"emoji": "🐧", "title": "펭귄 걸음",
     "steps": ["휴대폰을 들고 펭귄처럼 뒤뚱뒤뚱 걸어요", "방에서 거실까지 가요", "다시 돌아와서 한 바퀴 더 걸어요"]},
    {"emoji": "🕵️", "title": "비밀 요원 걷기",
     "steps": ["휴대폰을 들고 살금살금 걸어요", "집 안을 한 바퀴 돌아요", "가족 한 명에게 '굿모닝!' 인사하고 와요"]},
    {"emoji": "🐘", "title": "코끼리 걷기",
     "steps": ["휴대폰을 들고 코끼리처럼 크게 걸어요", "한 걸음 한 걸음 쿵쿵!", "거실을 두 바퀴 돌아요"]},
    {"emoji": "🦒", "title": "기린 걸음",
     "steps": ["휴대폰을 들고 발끝으로 걸어요", "목을 길게 쭉 늘려요", "방과 거실을 왔다 갔다 해요"]},
    {"emoji": "🚶", "title": "아침 인사 산책",
     "steps": ["휴대폰을 들고 집 안을 걸어요", "창문 밖 하늘을 구경해요", "물 한 컵 마시고 와요"]},
]

QUIZ = [
    {"q": "7 + 5 는 얼마일까요?", "options": ["11", "12", "13"], "answer": 1},
    {"q": "15 - 8 은 얼마일까요?", "options": ["6", "7", "8"], "answer": 1},
    {"q": "2 + 2 + 2 는 얼마일까요?", "options": ["4", "6", "8"], "answer": 1},
    {"q": "아침에 먹는 밥은 무엇일까요?", "options": ["아침밥", "점심밥", "저녁밥"], "answer": 0},
    {"q": "다리가 가장 많은 동물은?", "options": ["고양이", "거미", "닭"], "answer": 1},
    {"q": "무지개는 모두 몇 가지 색일까요?", "options": ["5가지", "7가지", "9가지"], "answer": 1},
    {"q": "해는 하루 중 언제 뜰까요?", "options": ["아침", "한밤중", "저녁"], "answer": 0},
    {"q": "10 보다 3 큰 수는?", "options": ["12", "13", "14"], "answer": 1},
    {"q": "일주일은 며칠일까요?", "options": ["5일", "7일", "10일"], "answer": 1},
    {"q": "'사과'와 '바나나'는 무엇일까요?", "options": ["과일", "탈것", "옷"], "answer": 0},
    {"q": "양치를 하면 무엇이 깨끗해질까요?", "options": ["이", "손톱", "머리카락"], "answer": 0},
    {"q": "9 - 4 는 얼마일까요?", "options": ["4", "5", "6"], "answer": 1},
    {"q": "눈이 오는 계절은?", "options": ["여름", "겨울", "봄"], "answer": 1},
    {"q": "고양이는 어떻게 울까요?", "options": ["야옹", "멍멍", "음메"], "answer": 0},
    {"q": "6 + 6 은 얼마일까요?", "options": ["10", "12", "14"], "answer": 1},
    {"q": "신호등에서 '건너도 돼요'는 무슨 색일까요?", "options": ["빨간색", "초록색", "노란색"], "answer": 1},
]

QUIZ_COUNT = 3


def mission_for(day):
    """그날(datetime.date)의 미션. answer 가 들어 있는 전체 버전."""
    n = day.toordinal()
    move = MOVES[n % len(MOVES)]
    start = (n * QUIZ_COUNT) % len(QUIZ)
    quiz = [QUIZ[(start + i) % len(QUIZ)] for i in range(QUIZ_COUNT)]
    return {"move": move, "quiz": quiz}


def public_mission(day):
    """아이 화면에 보내는 버전: 정답은 빼고 보낸다."""
    m = mission_for(day)
    return {"move": m["move"],
            "quiz": [{"q": q["q"], "options": q["options"]} for q in m["quiz"]]}


def check_answers(day, answers):
    """고른 답을 확인한다. 틀린 문제 번호(0부터) 목록을 돌려준다. 비면 모두 맞은 것."""
    quiz = mission_for(day)["quiz"]
    if not isinstance(answers, list) or len(answers) != len(quiz):
        return list(range(len(quiz)))
    wrong = []
    for i, q in enumerate(quiz):
        if answers[i] != q["answer"] or isinstance(answers[i], bool):
            wrong.append(i)
    return wrong
