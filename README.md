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
