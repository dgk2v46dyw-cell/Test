# 정시 클릭 도우미

정해진 시각에 웹페이지 버튼을 **딱 한 번** 클릭합니다. 로그인·입력·결제는 직접 하세요.

## 설치 (최초 1회)
```bash
pip install -r requirements.txt
playwright install chromium
```

## 사용법
```bash
python clicker.py --url "https://사이트주소/신청페이지" --selector "text=신청하기" --time "2026-11-24 10:00:00"
```
1. 브라우저가 열리면 로그인하고 신청 페이지까지 들어가 둡니다.
2. 터미널에서 Enter → 서버 시계에 맞춰 대기 → 정각에 1회 클릭.

| 옵션 | 설명 |
|---|---|
| `--selector` | 누를 버튼. `text=신청하기`, `#btnId`, `button.apply` 등 |
| `--early-ms 50` | 50ms 먼저 클릭 (네트워크 지연 보정) |
| `--reload` | 정각에 새로고침 후 클릭 (버튼이 정각에 나타나는 페이지) |

**선택자 찾는 법**: 버튼 우클릭 → 검사 → 해당 요소 우클릭 → Copy → Copy selector.

## 모바일 이벤트 페이지 예시 (m.사이트)
```bash
python clicker.py --mobile --url "https://m.mimacstudy.com/mobile/ex/t1063/2026/1119/182315_indexfull.ds" --selector "text=신청하기" --time "2026-11-24 10:00:00"
```
- `--mobile`: 휴대폰 화면으로 엽니다. PC로 열면 PC 페이지로 넘어가는 사이트에 씁니다.
- "신청하시겠습니까?" 같은 확인창은 자동으로 '확인'을 누르고, 결과 알림 문구("신청 완료", "마감" 등)는 터미널에 출력됩니다.
- 버튼이 글자가 아니라 이미지라면 `text=` 대신 선택자를 쓰세요. 예: `img[alt*='신청']`, `a[href*='Apply']`

## 대성마이맥 손승연 소노라마 광클 이벤트 (매일 오후 6시)
이 페이지는 **오픈 전에 받은 페이지의 버튼은 정각이 지나도 계속 "오픈됩니다" 알림만 띄웁니다.**
오후 6시 이후에 새로 받은 페이지에서만 버튼이 실제 신청(`eventCheck`)으로 바뀌므로 `--reload --ready eventCheck`가 꼭 필요합니다.
```bash
python clicker.py --mobile --reload --ready eventCheck \
  --url "https://m.mimacstudy.com/mobile/ex/t1063/2026/1119/182315_indexfull.ds" \
  --selector "li:has-text('11월 24일') button.btn_enter" \
  --time "2026-11-24 18:00:00"
```
날짜 부분(`11월 24일`, `2026-11-24`)만 그날에 맞게 바꾸세요. 아이디당 1회만 참여 가능합니다.

## 정석준의 생각 SEASON ZERO 광클 (PC, 매일 오후 5시)
더블클릭 → 이벤트 번호 `1` → 날짜 `24` → 로그인 → Enter.
서버가 "아직 시간 전"이라고 답하면 0.2초 뒤 최대 5번까지 다시 누릅니다.

# 네이버 블로그 댓글 수집기

글 링크만 넣으면 댓글과 답글을 엑셀에서 열리는 CSV 파일로 저장합니다. 설치할 패키지는 없습니다.
```bash
python naver_comments.py "https://blog.naver.com/아이디/글번호"
```
- `naver_comments.py`를 더블클릭한 뒤 링크를 붙여넣어도 됩니다.
- 결과는 같은 폴더의 `댓글_아이디_글번호.csv`에 저장됩니다.
- 전체 공개 글만 됩니다. 비밀 댓글은 내용 없이 `(비밀 댓글)`로 표시됩니다.
- 작성자 닉네임과 블로그ID가 들어 있으니, 결과를 공유하거나 발표에 쓸 때는 두 칸을 지우세요.
