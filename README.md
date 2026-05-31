# LabFlow-AI

교육 공공데이터를 바탕으로 실험 가능한 시간을 찾고, 실험실·장비·안전 조건까지 함께 추천하는 Streamlit 앱입니다.

## 로컬 실행

```bash
pip install -r requirements.txt
streamlit run app.py
```

`NEIS_API_KEY`가 없거나 API 호출이 실패하면 앱은 데모 모드로 실행됩니다.

## Render 배포

이 저장소는 Render 배포용 설정 파일이 포함되어 있습니다.

- `render.yaml`
- `.streamlit/config.toml`

### 1. GitHub에 업로드

이 프로젝트를 GitHub 저장소에 push합니다.

### 2. Render에서 새 Web Service 생성

Render 대시보드에서:

- `New +`
- `Web Service`
- GitHub 저장소 연결

### 3. 배포 설정

`render.yaml`을 그대로 사용하면 됩니다.

기본값:

- Build Command: `pip install -r requirements.txt`
- Start Command: `streamlit run app.py --server.address 0.0.0.0 --server.port $PORT --server.headless true`

### 4. 환경변수 설정

Render의 `Environment`에서 아래 값을 추가합니다.

- `NEIS_API_KEY` = 발급받은 실제 나이스 API 키

키를 넣지 않아도 앱은 실행되지만, 그 경우 데모 모드로 동작합니다.

### 5. 배포 후 확인

배포가 끝나면 Render가 발급한 URL에서 앱이 열립니다.

## 포함된 데이터

- `data/labs.csv`
- `data/safety_rules.csv`
- `data/gangwon_science_highschool_labs.csv`

## 참고

Vercel은 현재 구조의 Streamlit 앱을 그대로 호스팅하기에 제약이 있어서, 이 프로젝트는 Render 배포를 기준으로 정리했습니다.
