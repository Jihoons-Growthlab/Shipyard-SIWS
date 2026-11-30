# SIWS 공개 데모

기존 SIWS 포털과 생산 관제 화면을 가상 운영 데이터의 승인된 스냅샷으로 제공한다. 트윈은 같은 호선과 블록 모델을 사용하고 브라우저마다 독립적으로 재생한다. 공개 서버의 조회는 `/demo/data/` 아래의 지정된 경로에서 스냅샷만 읽는다.

## 빌드와 실행

저장소 루트에서 실행한다. 프로젝트와 결과는 Git에서 제외하는 `apps/twin/Builds/public-demo-*`에 생성된다. Unity 6000.3.23f1의 WebGL 모듈과 `liblz4`가 필요하다.

```sh
demo_work="$(python3 ops/public-demo/prepare.py --current)"
"/Applications/Unity/Hub/Editor/6000.3.23f1/Unity.app/Contents/MacOS/Unity" \
  -batchmode -projectPath "$demo_work/unity" -buildTarget WebGL \
  -executeMethod ShipyardTwin.Editor.ShipyardTwinBuild.BuildWebBatch \
  -logFile "$demo_work/unity-build.log"
python3 ops/public-demo/serve.py "$demo_work/Builds/WebGL"
```

빌드 전용 프로젝트는 가상 운영 데이터의 허용된 열과 관련 모델만 복사하며, 위성 자료를 제외한다. 서버는 Unity 데이터 번들을 풀어 승인된 스냅샷을 확인한 뒤 시작한다. `http://127.0.0.1:18089/`에서 홈과 관제, 트윈 로딩을 검증한다.

공개할 때는 별도 터미널에서 이 포트만 연결한다. URL은 생성한 터널마다 달라지고 해당 터널 프로세스를 종료하면 공개가 중단된다.

```sh
cloudflared tunnel --config /dev/null --no-autoupdate --protocol http2 --url http://127.0.0.1:18089
```

공개 URL에서는 홈, 관제, WebGL 파일의 로딩과 `/erp/`, `/api/me`, `/assistant/health`, `/mcp/`, `/.env`의 404를 확인한다. `POST /api/login`과 `POST /demo/data/hulls`는 405여야 한다. 로그인 정보가 없는 브라우저에서 트윈과 관제의 호선 수를 확인한다. 작은 가상 예제를 사용하려면 준비 명령에서 `--current`를 생략한다.

## 전체 기능으로 이동

Cloudflare 이메일 인증 없이 기존 SIWS 로그인 화면을 바로 제공하려면 공개 터널의 루프백 포트에서 `live.py`를 실행한다. 실제 Portal의 화면과 API를 연결하고, 로그인 성공 후 발급한 보안 쿠키를 ERP 세션과 대조해 화면과 WebGL 파일에 접근하도록 한다. API 조회·저장은 기존 ERP 권한을 따른다.

```sh
python3 ops/public-demo/live.py <호스트>.trycloudflare.com
```

미로그인 상태에서 홈은 로그인 양식을 열고, 장비 모니터링 등의 화면 주소는 홈으로 이동한다. WebGL 파일과 ERP 조회는 401을 반환한다. 이 방식에서도 Tunnel은 HTTPS 연결을 제공한다.

이메일로 보호된 별도 Cloudflare 링크에서 ERP에 로그인하면 기존 계정 권한으로 SIWS 웹 기능을 사용할 수 있다. 보호 터널은 [전용 Nginx 설정](../nginx/cloudflare-full.conf.in)의 루프백 포트 18091에 연결한다. 설정에 보호 호스트 이름을 넣고, 인증하지 않은 외부 요청이 이메일 확인 화면으로 이동하는지 검증한 후 사용한다.

공개 서버 실행 시 `--full-url https://<보호 호스트>`를 지정하면 포털 헤더에 **SIWS 전체 기능 로그인** 링크가 표시된다. 공개 주소와 보호 주소의 터널은 별개로 관리한다.

운영 절차(시작·재시작·장애 대응)는 [Cloudflare 운영 매뉴얼](CLOUDFLARE.md)과 `ops/public-demo/tunnel.sh`를 사용한다.
