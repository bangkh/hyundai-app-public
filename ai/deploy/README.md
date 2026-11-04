# AI 서버 배포 (네이버 클라우드)

서버 한 대에 Docker로 AI 서버와 Caddy(HTTPS 프록시)를 함께 띄운다.

```
앱 ──HTTPS──▶ Caddy(80, 443) ──▶ ai(8000) ──▶ Gemini API
```

**서버를 한 대만 쓰는 이유**
- 운행 중 대화 세션과 미리 만들어 둔 말을 서버 메모리에 둔다.
- 서버가 여러 대면 요청마다 다른 서버로 가서 세션이 끊긴다.
- 같은 이유로 요청이 올 때만 잠깐 실행되는 방식(Cloud Functions 등)도 맞지 않는다.

## 1. 서버 만들기 (네이버 클라우드 콘솔)

| 항목 | 값 |
|---|---|
| 환경 | VPC |
| 리전 | 한국 |
| 이미지 | Ubuntu 22.04 이상 |
| 사양 | vCPU 2개, 메모리 2GB 이상이면 충분하다 |
| 공인 IP | 할당 |

**ACG(방화벽) 규칙**

| 프로토콜 | 포트 | 허용할 곳 |
|---|---|---|
| TCP | 22 | 내 IP만 |
| TCP | 80, 443 | 전체(0.0.0.0/0) |
| UDP | 443 | 전체. HTTP/3용이며 없어도 동작한다 |

만든 뒤 콘솔의 "관리자 비밀번호 확인"(인증키 `.pem` 필요)으로 비밀번호를 받아 SSH로 접속한다.

## 2. Docker 설치

```sh
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER   # 다시 로그인하면 sudo 없이 docker를 쓸 수 있다
```

## 3. 코드 받기

레포가 비공개라서 서버에 읽기 전용 권한을 준다.

1. 서버에서 `ssh-keygen -t ed25519`로 키를 만든다.
2. 공개키(`~/.ssh/id_ed25519.pub`)를 GitHub 레포 → Settings → Deploy keys에 등록한다. 쓰기 권한은 주지 않는다.
3. 레포를 받는다.

```sh
git clone git@github.com:rhwhdgks/hyundai-app.git
cd hyundai-app/ai/deploy
```

## 4. 설정

```sh
cp .env.example .env
chmod 600 .env
nano .env   # GEMINI_API_KEY, APP_TOKEN 채우기
```

- API 키는 이 파일에만 둔다. 앱(APK)에는 절대 넣지 않는다.
- 이미지를 만들 때 `.env` 파일은 빠지도록 `.dockerignore`에 막아 두었다.
- `APP_TOKEN`은 앱이 `Authorization: Bearer <토큰>`으로 보내는 값이다. 비어 있으면 서버가 API 요청을 받지 않는다. 만들기: `openssl rand -hex 24`

## 5. 실행과 확인

```sh
docker compose up -d --build
curl http://<공인 IP>/health
# {"ok":true,"service":"seatmate-ai"}
```

| 할 일 | 명령 |
|---|---|
| 로그 보기 | `docker compose logs -f ai` |
| 새 코드 반영 | `git pull && docker compose up -d --build` |
| 끄기 | `docker compose down` |

새 코드를 반영하면 AI 서버가 재시작되면서 진행 중인 대화 세션이 사라진다. 시연 직전에는 반영하지 않는다.

## 6. HTTPS

안드로이드는 기본적으로 HTTP(암호화 없는 연결)를 막는다. 대화 내용도 오가니 HTTPS로 여는 것이 맞다.

1. 도메인을 하나 마련해 A 레코드를 서버 공인 IP로 연결한다.
2. `.env`의 `SITE_ADDRESS`를 그 도메인으로 바꾼다. 예: `SITE_ADDRESS=api.example.com`
3. `docker compose up -d`를 실행하면 Caddy가 인증서를 자동으로 받고 갱신한다.

도메인이 생기기 전 개발 중에는 `SITE_ADDRESS=:80`(HTTP)으로 연다. 이 경우 앱에서 이 서버 IP만 HTTP를 허용하도록 `network_security_config`를 설정해야 한다(C 담당).

## 아직 남은 것

- 앱 토큰은 APK 안에 들어가므로 마음먹으면 꺼낼 수 있다. 요청 수 제한을 더 넣는다.
- 서버에서 Gemini까지 걸리는 시간은 배포 후 다시 잰다.
