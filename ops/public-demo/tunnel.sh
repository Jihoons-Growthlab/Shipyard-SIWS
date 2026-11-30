#!/bin/sh
# SIWS Cloudflare 퀵 터널 수동 운영 도구. 사용법은 ops/public-demo/CLOUDFLARE.md 참고.
#   ops/public-demo/tunnel.sh            # 메뉴
#   ops/public-demo/tunnel.sh status|check|start|stop|restart|cleanup [public|full|all]
set -eu
root="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"
cd "$root"

STATE="${SIWS_TUNNEL_STATE:-$HOME/Library/Application Support/SIWS/cloudflare}"
MAILS_FILE="$STATE/allowed-mails"
CLOUDFLARED="${CLOUDFLARED_BIN:-$(command -v cloudflared || echo /opt/homebrew/bin/cloudflared)}"
NGINX="${NGINX_BIN:-$(command -v nginx || echo /opt/homebrew/bin/nginx)}"
PYTHON="${PYTHON_BIN:-python3}"
PUBLIC_PORT=18089   # live.py (SIWS 로그인 게이트웨이)
FULL_PORT=18091     # Nginx (Cloudflare Access 이메일 인증 뒤)
PORTAL_PORT=8080
ERP_PORT=8001

say() { printf '%s\n' "$*"; }
die() { printf '오류: %s\n' "$*" >&2; exit 1; }
pid_alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
listening() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }
http_code() { curl -s -o /dev/null -w '%{http_code}' --max-time "${2:-8}" "$1" 2>/dev/null || true; }

wait_url() { # $1=log 파일 → trycloudflare 주소 출력
  i=0
  while [ $i -lt 40 ]; do
    url="$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$1" 2>/dev/null | head -n 1 || true)"
    [ -n "$url" ] && { printf '%s\n' "$url"; return 0; }
    i=$((i + 1)); sleep 1
  done
  return 1
}

need_local() {
  [ "$(http_code "http://127.0.0.1:$ERP_PORT/" 3)" != 000 ] || die "ERP($ERP_PORT)가 꺼져 있습니다. 먼저 'tools/dev erp'를 실행하세요."
  [ "$(http_code "http://127.0.0.1:$PORTAL_PORT/" 3)" != 000 ] || die "Portal($PORTAL_PORT)이 꺼져 있습니다. 먼저 'tools/dev portal'을 실행하세요."
}

keep_awake() { # 터널이 살아있는 동안 시스템 잠자기 방지(전원 연결 시). 덮개를 닫은 배터리 상태는 막지 못한다.
  nohup caffeinate -ims -w "$1" >/dev/null 2>&1 &
}

start_public() {
  d="$STATE/public"; mkdir -p "$d"
  pid_alive "$d/cloudflared.pid" && die "공개 터널이 이미 실행 중입니다. restart public을 사용하세요."
  listening $PUBLIC_PORT && die "포트 $PUBLIC_PORT 사용 중입니다(예전 live.py). 'cleanup'을 먼저 실행하세요."
  need_local
  : > "$d/cloudflared.log"
  nohup "$CLOUDFLARED" tunnel --config /dev/null --no-autoupdate --protocol http2 \
    --url "http://127.0.0.1:$PUBLIC_PORT" >>"$d/cloudflared.log" 2>&1 &
  echo $! > "$d/cloudflared.pid"
  url="$(wait_url "$d/cloudflared.log")" || die "터널 주소를 받지 못했습니다. $d/cloudflared.log 확인"
  host="${url#https://}"
  nohup "$PYTHON" ops/public-demo/live.py "$host" --port $PUBLIC_PORT >"$d/live.log" 2>&1 &
  echo $! > "$d/live.pid"
  keep_awake "$(cat "$d/cloudflared.pid")"
  echo "$url" > "$d/url.txt"
  say "공개(로그인) 주소: $url"
}

start_full() {
  d="$STATE/full"; mkdir -p "$d/temp/client_body" "$d/temp/proxy"
  pid_alive "$d/cloudflared.pid" && die "보호 터널이 이미 실행 중입니다. restart full을 사용하세요."
  listening $FULL_PORT && die "포트 $FULL_PORT 사용 중입니다(예전 Nginx). 'cleanup'을 먼저 실행하세요."
  mails="${SIWS_ALLOWED_MAILS:-}"
  [ -z "$mails" ] && [ -f "$MAILS_FILE" ] && mails="$(grep -v '^[[:space:]]*#' "$MAILS_FILE" | tr '\n' ' ')"
  [ -n "$(printf '%s' "$mails" | tr -d ' ')" ] || die "허용 이메일이 없습니다. '$MAILS_FILE'에 한 줄에 하나씩 적으세요."
  need_local
  set --
  for m in $mails; do set -- "$@" --allowed-mail "$m"; done
  : > "$d/cloudflared.log"
  nohup "$CLOUDFLARED" tunnel --no-autoupdate --url "http://127.0.0.1:$FULL_PORT" "$@" >>"$d/cloudflared.log" 2>&1 &
  echo $! > "$d/cloudflared.pid"
  url="$(wait_url "$d/cloudflared.log")" || die "터널 주소를 받지 못했습니다. $d/cloudflared.log 확인"
  host="${url#https://}"
  sed "s/__SIWS_FULL_HOST__/$host/g" ops/nginx/cloudflare-full.conf.in > "$d/nginx.conf"
  "$NGINX" -e stderr -p "$d/" -c "$d/nginx.conf" 2>>"$d/nginx.err"
  keep_awake "$(cat "$d/cloudflared.pid")"
  echo "$url" > "$d/url.txt"
  say "보호(이메일 인증) 주소: $url"
}

stop_one() {
  d="$STATE/$1"
  for f in live cloudflared; do
    if pid_alive "$d/$f.pid"; then kill "$(cat "$d/$f.pid")" && say "$1: $f 종료"; fi
    rm -f "$d/$f.pid"
  done
  if [ "$1" = full ] && pid_alive "$d/nginx.pid"; then
    "$NGINX" -e stderr -p "$d/" -c "$d/nginx.conf" -s stop 2>/dev/null && say "full: nginx 종료"
  fi
}

cleanup() { # 이 스크립트 이전에 손으로 띄운 터널·게이트웨이·Nginx 정리 (본인용 Tailscale Nginx는 건드리지 않음)
  pkill -f "cloudflared tunnel .*--url http://127.0.0.1:(18083|$PUBLIC_PORT|$FULL_PORT)" 2>/dev/null && say "예전 cloudflared 종료" || true
  pkill -f "ops/public-demo/(live|serve)\.py" 2>/dev/null && say "예전 live.py/serve.py 종료" || true
  pkill -f "nginx: master process .*(siws-full-cloudflare|siws-protected-demo)" 2>/dev/null && say "예전 Cloudflare용 Nginx 종료" || true
  stop_one public; stop_one full
}

status_one() {
  d="$STATE/$1"; url="$(cat "$d/url.txt" 2>/dev/null || echo '-')"
  if pid_alive "$d/cloudflared.pid"; then run=실행중; else run=꺼짐; fi
  say "[$1] cloudflared: $run  주소: $url"
  if [ -f "$d/cloudflared.log" ] && tail -n 5 "$d/cloudflared.log" | grep -q 'Tunnel not found'; then
    say "  ! 'Tunnel not found' — Cloudflare가 이 퀵 터널을 삭제했습니다. restart $1 필요(주소가 바뀜)."
  fi
  if [ "$url" != "-" ]; then say "  외부 응답: $(http_code "$url/" 10)  (000=DNS 없음/연결 실패)"; fi
}

status() {
  say "로컬: ERP $ERP_PORT=$(http_code http://127.0.0.1:$ERP_PORT/ 3)  Portal $PORTAL_PORT=$(http_code http://127.0.0.1:$PORTAL_PORT/ 3)  live $PUBLIC_PORT=$(http_code http://127.0.0.1:$PUBLIC_PORT/ 3)  nginx $FULL_PORT=$(http_code http://127.0.0.1:$FULL_PORT/ 3)"
  say "  (live/nginx는 Host가 터널 주소가 아니면 403이 정상, 000이면 꺼짐)"
  status_one public; status_one full
  others="$(pgrep -fl 'cloudflared tunnel' 2>/dev/null || true)"
  [ -n "$others" ] && { say "실행 중인 cloudflared 전체:"; say "$others"; }
  return 0
}

check() { # README의 공개 주소 점검 항목
  url="$(cat "$STATE/public/url.txt" 2>/dev/null)" || die "공개 주소가 없습니다."
  for p in / /erp/ /api/me /assistant/health /mcp/ /.env; do say "GET  $p → $(http_code "$url$p" 10)"; done
  say "GET  /api/login → $(http_code "$url/api/login" 10)"
  say "기대값: / 200, /erp/ 303, /api/me·/assistant/health 401, /mcp/ 404, /.env·/api/login(GET) 401"
}

targets() { case "${1:-all}" in public) echo public ;; full) echo full ;; all) echo public full ;; *) die "대상은 public|full|all" ;; esac; }

run() {
  cmd="$1"; shift || true
  case "$cmd" in
    status) status ;;
    check) check ;;
    start) for t in $(targets "${1:-all}"); do "start_$t"; done ;;
    stop) for t in $(targets "${1:-all}"); do stop_one "$t"; done ;;
    restart) for t in $(targets "${1:-all}"); do stop_one "$t"; sleep 1; "start_$t"; done ;;
    cleanup) cleanup ;;
    *) die "명령: status | check | start | stop | restart | cleanup [public|full|all]" ;;
  esac
}

if [ $# -gt 0 ]; then run "$@"; exit; fi

while :; do
  say ''
  say '== SIWS Cloudflare 터널 =='
  say ' 1) 상태 보기            2) 공개 주소 점검'
  say ' 3) 공개(로그인) 시작     4) 보호(이메일) 시작'
  say ' 5) 전체 재시작          6) 전체 중지'
  say ' 7) 예전 프로세스 정리    q) 종료'
  printf '선택: '; read -r ans || exit 0
  case "$ans" in
    1) run status ;;
    2) (run check) || true ;;
    3) (run start public) || true ;;
    4) (run start full) || true ;;
    5) (run restart all) || true ;;
    6) run stop all ;;
    7) run cleanup ;;
    q|Q) exit 0 ;;
  esac
done
