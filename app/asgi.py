"""서버 실행 진입점.

- 로컬·Docker: `uvicorn app.asgi:app`
- Vercel: `app/` 폴더의 `asgi.py`에 있는 `app`을 자동으로 찾아 실행합니다.

Vercel은 이 파일에서 `app`을 찾아 서버리스 함수로 만듭니다. 그래서 여기서는 앱을
만들기만 하고, 실패했을 때의 안전망은 `app/web.py`(create_app)가 맡습니다.
(DB 주소가 없거나 DB가 죽어도 첫 화면·개인정보·이용 안내·/healthz·정적 파일이 뜹니다.)
"""

from fastapi import FastAPI

from .web import create_app

app: FastAPI = create_app()
