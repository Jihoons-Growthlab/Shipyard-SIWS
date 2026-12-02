/*
 * SIWS assistant widget: one chat panel shared by the Portal, the ERP (/erp/) and the digital twin WebGL page (/twin/).
 *
 *   <script src="/assistant/widget.js" data-context="erp|twin|portal" [data-launcher="none"]></script>
 *
 * - Shows itself only when the page is a secure context (HTTPS or localhost), the tab holds a login
 *   (sessionStorage 'shipyard-token') and GET /assistant/health answers {ready:true}. Elsewhere (a friend's demo, the
 *   ERP opened directly without the assistant service) it stays hidden and SiwsAssistant.open() returns false.
 * - On the ERP it hides while the page is signed out (body.signed-out).
 * - POST /assistant/chat, Bearer token, JSON {message, history:[{role, content}], context}; answer
 *   {answer, sources:[{label, url}], model}; errors carry a `detail` string. All text goes in with textContent;
 *   source links are kept only for same-origin paths ("/...").
 * - The conversation lives in this page's memory only and is cleared when the login token changes.
 * - Unity WebGL captures the keyboard on the window; a window capture listener registered before the Unity loader
 *   keeps keys typed in the panel away from Unity (and handles the panel's own keys there).
 *
 * Per screen (one shared UI): the ERP gets a floating launcher and, on wide screens, a panel docked beside the work
 * area; the twin opens the panel from its left chat button, in the drawer slot next to the rail, with a note that
 * answers follow the ERP data and the shared plan replay rather than this browser's own playback.
 * Source links: an ERP view on the ERP page opens in place (hash deep link); other pages open in a new tab so the
 * current screen and the conversation stay.
 *
 * Twin mode (/twin/ only): a yard guide character in a dark panel matching the dashboard, and camera moves in the open
 * scene. A move runs only for an explicit request typed by the user ("J안벽으로 이동해줘", "SN2051-B101 블록 보여줘") or a
 * move button the user pressed; the target is a name/ID from the user's own text, never anything from a model answer.
 * The scene side is TwinAssistantBridge.cs (Unity) through ShipyardWeb.jslib: window.SiwsTwinScene.queue holds JSON
 * requests {id, op:'find'|'open'|'state', query|pick}, onReply receives the answers. Finding and framing reuse the
 * unified search (YardObjectSearch.Find/Open); success is shown only after the scene reports the camera arrived.
 * On the twin screen the guide also stands pinned at the bottom right, above the scene's cards, as a companion that
 * says something in a speech bubble (what the goliath is lifting, the playback pausing, a tip). It keeps quiet while
 * the user is working the scene, waits 20 s after a remark before a live lift, 45 s before other news and 2 min before a
 * tip, mentions a lift only while it is still going on, and "그만 말하기" silences it (kept per
 * browser). Pressing it opens the conversation; the rail's chat button still does too.
 *
 * Console (every screen; 야드 자산 on the twin only): a tab row starts guided flows that the user steers with buttons —
 * 야드 자산 (category → the scene's list → camera move + that object's ERP card), 계획 데스크 (plan → hull/period → lookup),
 * 현황 브리핑 (three lookups at once) and 자유 질문 (the typed chat). A button-picked lookup posts /assistant/chat with
 * {run:{tool, arguments}}: the server runs that one read-only tool without the model and returns `views`, display
 * blocks (KPI tiles, bars, a Gantt chart, tables, notes; apps/assistant/views.py) drawn here with DOM and inline SVG.
 * Typed questions get the same blocks under the model's answer as its evidence.
 *
 * API: window.SiwsAssistant = { open() -> bool, close(), toggle() -> bool, isOpen() -> bool, available() -> bool,
 *                               status() -> 'ready'|'login'|'checking'|'offline'|'unsupported' }.
 */
(function () {
  'use strict';
  if (window.SiwsAssistant) return;

  var script = document.currentScript;
  var context = (script && script.getAttribute('data-context')) || guessContext();
  var launcherWanted = !(script && script.getAttribute('data-launcher') === 'none');
  var HISTORY_LIMIT = 12;          // past messages sent with a question (server: at most 12)
  var MESSAGE_LIMIT = 1600;        // server: a question of at most 1600 characters
  var REQUEST_TIMEOUT_MS = 65000;  // the server gives up after 52 s, the Portal proxy after 56 s
  var RETRY_HEALTH_MS = 30000;
  var DOCK_MIN_WIDTH = 1180;       // ERP: docked beside the work area from this width, an overlay below it
  var SN_HULL = /^SN\d{3,8}$/i, SN_BLOCK = /^SN\d{3,8}-[A-Z0-9][A-Z0-9_-]*$/i, CRANE_ID = /^(LC|JC)-[A-Z0-9-]{2,32}$/i;

  // Example questions follow what the assistant can look up (hull progress, block position and erection, dock and
  // quay plans, jib crane plan simulation, the shared twin replay). IDs come from this account's ERP data when the
  // account may read them; without an ID a click puts the question in the input for the user to complete.
  var TOPICS = {
    hull: { tag: '호선 진행', ask: function (s) { return s.hull ? s.hull + ' 호선 진행 상황과 지연 여부 알려줘' : '지연 위험이 있는 호선과 진행 상황 알려줘'; } },
    block: { tag: '블록 실적', ask: function (s) { return s.block ? s.block + ' 블록 위치와 탑재 실적 알려줘' : null; },
             template: '블록 위치와 탑재 실적 알려줘: SN' },
    blockTwin: { tag: '블록 위치', ask: function (s) { return s.block ? s.block + ' 블록 지금 어디 있고 탑재됐어?' : null; },
                 template: '블록 위치와 탑재 여부 알려줘: SN' },
    erection: { tag: '탑재 계획', ask: function (s) { return s.hull ? s.hull + ' 호선 탑재 예정과 합격 실적 알려줘' : '이번 주 탑재 계획과 합격 실적 알려줘'; } },
    yard: { tag: '도크·안벽', ask: function () { return '오늘 도크 예약과 안벽 선석 배정 알려줘'; } },
    crane: { tag: '크레인 모의', ask: function (s) { return (s.crane ? s.crane + ' ' : '') + '지브 크레인 지금 계획 모의 상태 알려줘'; } },
    replay: { tag: '공용 재생', ask: function () { return '공용 트윈 재생은 지금 몇 시 어떤 작업 중이야?'; } }
  };
  var SCREENS = {
    erp: { label: '생산관리 ERP', topics: ['hull', 'block', 'erection', 'yard'],
           intro: '이 계정의 ERP 조회 권한으로 호선 진행, 블록 위치·탑재 실적, 탑재 계획, 도크·안벽 계획을 찾아 답합니다. 조회만 하며 입력·수정은 하지 않습니다.' },
    twin: { label: '디지털 트윈', topics: [],
            intro: '장면의 시설·크레인·블록으로 카메라를 옮기고, 탑재 계획·도크·안벽 배치·공용 트윈 재생을 ERP에서 조회합니다.',
            basis: '조회 답변은 ERP 계획·실적과 공용 계획 재생 기준이며, 이 화면에서 돌리는 재생과는 별개입니다.' },
    portal: { label: 'SIWS 포털', topics: ['hull', 'erection', 'yard', 'replay'],
              intro: '이 계정의 ERP 조회 권한으로 호선 진행, 블록 위치·탑재, 도크·안벽 계획, 크레인 계획 모의, 공용 트윈 재생을 찾아 답합니다.' }
  };
  var screen = SCREENS[context] || SCREENS.portal;
  var twin = context === 'twin';
  // The yard guide companion stands at the bottom right on every screen (in place of the launcher button); the twin
  // has its dark style, the ERP and portal pages the light one.
  // The WebGL template suppresses the generic launcher; its yard guide is the entry point.
  var companion = twin || launcherWanted;

  var state = {
    token: readToken(),
    healthy: false,
    checking: false,
    checked: false,     // a health answer arrived for this token
    model: '',
    open: false,
    busy: false,
    generation: 0,      // bumps on a token change or reset: late answers of an old conversation are dropped
    history: [],        // [{role:'user'|'assistant', content}]
    returnFocus: null,
    retryTimer: 0,
    pressing: false,    // a press is held on one of the widget's buttons (no rebuild under it)
    samples: {},        // {hull, block, crane} from this account's ERP data
    samplesFor: null,
    hulls: null,        // [{id, type, risk}] for the plan desk's hull buttons, per login
    hullsFor: null
  };

  function guessContext() {
    var path = location.pathname;
    if (path.indexOf('/erp') === 0) return 'erp';
    if (path.indexOf('/twin') === 0) return 'twin';
    return 'portal';
  }

  function readToken() {
    try { return sessionStorage.getItem('shipyard-token') || ''; } catch (e) { return ''; }
  }

  function signedOut() {
    return !document.body || document.body.classList.contains('signed-out');
  }

  // ------------------------------------------------------------------ styles
  // Every rule is scoped under .siws-ai so the host page's element rules (the ERP styles section, form and
  // button:hover) cannot override it, and the reset below neutralises what they set.

  var css = [
    '.siws-ai{--ai-accent:#0f7f86;--ai-accent-dark:#075c67;--ai-ink:#18374c;--ai-dim:#5d7384;--ai-line:#dce5ed;--ai-soft:#eef6f7;',
    'font:14px/1.55 -apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",sans-serif;color:var(--ai-ink);',
    '-webkit-user-select:text;user-select:text;-webkit-touch-callout:default}',
    '.siws-ai *,.siws-ai *::before,.siws-ai *::after{box-sizing:border-box}',
    '.siws-ai :is(div,form,p,b,span,small,em,a,button,textarea){margin:0;letter-spacing:normal;text-transform:none}',
    '.siws-ai button{font-family:inherit;transition:none;opacity:1;min-height:0;width:auto;box-shadow:none}',
    '.siws-ai .siws-ai-form{margin:0!important}.siws-ai .siws-ai-form button{align-self:auto!important;float:none!important}',
    '.siws-ai[hidden],.siws-ai [hidden]{display:none!important}',
    'body.signed-out .siws-ai{display:none!important}',
    'html.siws-ai-pad body{padding-bottom:88px}',
    '@media (min-width:' + DOCK_MIN_WIDTH + 'px){html.siws-ai-docked body{padding-right:calc(min(400px,100vw - 32px) + 24px)}}',
    '.siws-ai .siws-ai-launch{position:fixed;z-index:2147483000;right:calc(env(safe-area-inset-right) + 20px);bottom:calc(env(safe-area-inset-bottom) + 20px);',
    'display:inline-flex;align-items:center;gap:8px;height:48px;padding:0 18px 0 14px;border:0;border-radius:24px;cursor:pointer;',
    'background:var(--ai-accent);color:#fff;font:650 14px/1 inherit;font-family:inherit;box-shadow:0 8px 24px #0d3d4a40}',
    '.siws-ai .siws-ai-launch:hover{background:var(--ai-accent-dark);color:#fff}',
    '.siws-ai .siws-ai-launch svg{width:20px;height:20px}',
    '.siws-ai :is(button,a,textarea):focus-visible{outline:3px solid #58aab7;outline-offset:2px}',
    '.siws-ai-open .siws-ai-launch{display:none}',
    '.siws-ai .siws-ai-panel{position:fixed;z-index:2147483002;top:calc(var(--siws-ai-top,72px) + 12px);right:calc(env(safe-area-inset-right) + 16px);',
    'bottom:calc(env(safe-area-inset-bottom) + 16px);width:min(400px,calc(100vw - 32px));display:flex;flex-direction:column;padding:0;',
    'background:#fff;border:1px solid var(--ai-line);border-radius:14px;box-shadow:0 18px 48px #0b263a40;overflow:hidden;outline:none}',
    // Twin: the drawer slot next to the left rail, clear of the top-right tools and the detail popup.
    '.siws-ai--twin .siws-ai-panel{left:calc(env(safe-area-inset-left) + 86px);right:auto;width:min(380px,calc(100vw - 102px));box-shadow:0 18px 48px #00000066}',
    '.siws-ai .siws-ai-head{display:flex;align-items:center;gap:4px;padding:10px 8px 10px 16px;border-bottom:1px solid var(--ai-line);flex:none}',
    '.siws-ai .siws-ai-title{flex:1;min-width:0}',
    '.siws-ai .siws-ai-title b{display:block;font-size:15px;font-weight:700}',
    '.siws-ai .siws-ai-title span{display:block;font-size:11px;color:var(--ai-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '.siws-ai .siws-ai-icon{display:inline-flex;align-items:center;justify-content:center;min-width:40px;height:40px;padding:0 8px;border:0;border-radius:8px;',
    'background:transparent;color:var(--ai-dim);cursor:pointer;font:600 12px/1 inherit;font-family:inherit}',
    '.siws-ai .siws-ai-icon:hover{background:var(--ai-soft);color:var(--ai-accent-dark)}',
    '.siws-ai .siws-ai-icon:disabled{opacity:.45;cursor:default;background:transparent}',
    '.siws-ai .siws-ai-icon svg{width:18px;height:18px}',
    '.siws-ai .siws-ai-basis{flex:none;padding:8px 16px;background:#fff8e8;border-bottom:1px solid #f0e0b8;color:#6d5310;font-size:12px;line-height:1.45}',
    '.siws-ai .siws-ai-log{flex:1;min-height:0;overflow-y:auto;padding:14px 14px 6px;overscroll-behavior:contain;-webkit-overflow-scrolling:touch}',
    '.siws-ai .siws-ai-welcome{padding:4px 2px 10px;color:var(--ai-dim);font-size:13px}',
    '.siws-ai .siws-ai-welcome b{display:block;color:var(--ai-ink);font-size:14px;margin-bottom:4px}',
    '.siws-ai .siws-ai-welcome p{margin-top:6px}',
    '.siws-ai .siws-ai-examples{display:flex;flex-direction:column;gap:6px;margin-top:12px}',
    '.siws-ai .siws-ai-example{display:flex;flex-direction:column;align-items:flex-start;gap:2px;text-align:left;padding:8px 12px;border:1px solid var(--ai-line);',
    'border-radius:10px;background:#fff;color:var(--ai-ink);cursor:pointer;font:500 13px/1.4 inherit;font-family:inherit}',
    '.siws-ai .siws-ai-example small{font-size:11px;font-weight:650;color:var(--ai-accent-dark)}',
    '.siws-ai .siws-ai-example:hover{border-color:var(--ai-accent);background:var(--ai-soft);color:var(--ai-ink)}',
    '.siws-ai .siws-ai-example:disabled{opacity:.55;cursor:default}',
    '.siws-ai .siws-ai-msg{max-width:88%;margin:0 0 10px;padding:9px 12px;border-radius:12px;white-space:pre-wrap;word-break:break-word;overflow-wrap:anywhere}',
    '.siws-ai .siws-ai-msg--user{margin-left:auto;background:var(--ai-accent);color:#fff;border-bottom-right-radius:4px}',
    '.siws-ai .siws-ai-msg--assistant{background:#f3f6f8;border-bottom-left-radius:4px}',
    '.siws-ai .siws-ai-msg--error{background:#fff1ef;color:#96352d;border:1px solid #f3c9c2}',
    '.siws-ai .siws-ai-sources{display:flex;flex-wrap:wrap;align-items:center;gap:4px 6px;margin-top:8px;padding-top:6px;border-top:1px solid #dfe6ea;font-size:12px;white-space:normal}',
    '.siws-ai .siws-ai-sources > span{color:var(--ai-dim)}',
    '.siws-ai .siws-ai-sources a,.siws-ai .siws-ai-sources em{display:inline-block;max-width:100%;padding:3px 9px;border-radius:10px;background:#fff;',
    'border:1px solid var(--ai-line);color:var(--ai-accent-dark);text-decoration:none;font-style:normal;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '.siws-ai .siws-ai-sources a:hover{border-color:var(--ai-accent);background:var(--ai-soft)}',
    '.siws-ai .siws-ai-sources em{color:var(--ai-dim)}',
    '.siws-ai .siws-ai-source-move{padding:3px 10px;border-radius:10px;border:1px solid #14b8b0;background:#0e8f89;color:#fff;cursor:pointer;font:600 12px/1.4 inherit;font-family:inherit}',
    '.siws-ai .siws-ai-source-move:hover{background:#14b8b0;color:#fff}',
    '.siws-ai .siws-ai-retry{display:inline-block;margin-top:8px;padding:6px 12px;border:1px solid #e2a79e;border-radius:8px;background:#fff;color:#96352d;cursor:pointer;',
    'font:600 12px/1.2 inherit;font-family:inherit}',
    '.siws-ai .siws-ai-retry:hover{background:#fff6f4;color:#96352d}',
    '.siws-ai .siws-ai-pending{display:inline-flex;gap:4px;align-items:center;color:var(--ai-dim);font-size:13px}',
    '.siws-ai .siws-ai-pending i{flex:none;width:6px;height:6px;border-radius:3px;background:var(--ai-accent);opacity:.3;animation:siws-ai-dot 1.2s infinite}',
    '.siws-ai .siws-ai-pending i:nth-child(2){animation-delay:.2s}.siws-ai .siws-ai-pending i:nth-child(3){animation-delay:.4s}',
    '@keyframes siws-ai-dot{0%,80%,100%{opacity:.25}40%{opacity:1}}',
    '.siws-ai .siws-ai-form{display:flex;gap:8px;align-items:flex-end;padding:10px 12px 8px;border-top:1px solid var(--ai-line);flex:none}',
    '.siws-ai .siws-ai-form textarea{flex:1;min-width:0;min-height:42px;max-height:140px;resize:none;padding:10px 12px;border:1px solid #c9d6df;',
    'border-radius:10px;font:15px/1.4 inherit;font-family:inherit;color:var(--ai-ink);background:#fff;outline:none}',
    '.siws-ai .siws-ai-form textarea:focus{border-color:var(--ai-accent);box-shadow:0 0 0 3px #0f7f8622}',
    '.siws-ai .siws-ai-send{height:42px;min-width:64px;padding:0 14px;border:0;border-radius:10px;background:var(--ai-accent);color:#fff;cursor:pointer;',
    'font:650 14px/1 inherit;font-family:inherit;white-space:nowrap}',
    '.siws-ai .siws-ai-send:hover{background:var(--ai-accent-dark);color:#fff}',
    '.siws-ai .siws-ai-send:disabled{background:#9fbcc2;color:#fff;cursor:default}',
    '.siws-ai .siws-ai-foot{display:flex;justify-content:space-between;gap:8px;padding:0 14px 10px;font-size:11px;color:var(--ai-dim);flex:none}',
    '.siws-ai .siws-ai-count--near{color:#96352d;font-weight:650}',
    // Phones and short landscape screens: the whole viewport, sized to the visual viewport so the on-screen keyboard
    // never covers the input (--siws-ai-vh / --siws-ai-vt follow window.visualViewport).
    '@media (max-width:640px),(max-height:500px){.siws-ai .siws-ai-panel,.siws-ai--twin .siws-ai-panel{left:0;right:0;top:var(--siws-ai-vt,0px);bottom:auto;',
    'width:auto;height:var(--siws-ai-vh,100dvh);border-radius:0;border:0;box-shadow:none;',
    'padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)}',
    '.siws-ai .siws-ai-form textarea{font-size:16px}.siws-ai .siws-ai-keys{display:none}',
    '.siws-ai .siws-ai-icon{min-width:44px;height:44px}',
    '.siws-ai .siws-ai-launch{height:52px;right:calc(env(safe-area-inset-right) + 14px);bottom:calc(env(safe-area-inset-bottom) + 14px)}}',
    // ---- twin: dark panel in the dashboard's colours, yard guide character, move cards
    ':is(.siws-ai--twin,.siws-ai--dark){--ai-accent:#14b8b0;--ai-accent-dark:#0e8f89;--ai-ink:#e6ebf3;--ai-dim:#9fb2c3;--ai-line:#2a3a4c;--ai-soft:#1f3040}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-panel{background:#121a25;border-color:#2a3a4c;color:var(--ai-ink)}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-head{align-items:flex-start;gap:10px;padding:12px 8px 12px 12px;background:linear-gradient(180deg,#17324099,#121a2500)}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-title b{color:#fff}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-speech{margin-top:5px;padding:6px 9px;border-radius:9px;border-top-left-radius:2px;background:#1e2e3d;color:#d7e5ee;font-size:12px;line-height:1.45;',
    'white-space:normal;overflow:visible;transition:background-color .25s}',
    ':is(.siws-ai--twin,.siws-ai--dark) [data-guide=fail] .siws-ai-speech{background:#3a2326;color:#ffc9c0}',
    ':is(.siws-ai--twin,.siws-ai--dark) [data-guide=arrived] .siws-ai-speech{background:#16393a;color:#bff3e9}',
    '.siws-ai .siws-ai-guide{flex:none;width:58px;height:58px;border-radius:16px;background:#0f2a36;overflow:hidden}',
    '.siws-ai .siws-ai-guide svg{display:block;width:58px;height:58px}',
    // ---- the guide figure (2D): moods show faces and poses; short one-off motions (wave, talk, hop), a slow blink
    '.siws-ai-char .st{display:none}',
    '.siws-ai-char :is(.arm,.leg,.head,.body,.mouth,.eyes){transform-box:view-box}',
    '.siws-ai-char .arm-l{transform-origin:28px 67px}.siws-ai-char .arm-r{transform-origin:72px 67px}',
    '.siws-ai-char .leg-l{transform-origin:43px 110px}.siws-ai-char .leg-r{transform-origin:57px 110px}',
    '.siws-ai-char .head{transform-origin:50px 58px}.siws-ai-char .mouth{transform-origin:50px 48px}.siws-ai-char .eyes{transform-origin:50px 40px}',
    '.siws-ai-char .body{transform-origin:50px 160px}',
    '.siws-ai-char .arm,.siws-ai-char .head{transition:transform .35s ease}',
    '.siws-ai :is([data-guide=idle],[data-guide=answer],[data-guide=choose],[data-guide=move],[data-guide=fail]) .siws-ai-char .st-open{display:inline}',
    '.siws-ai :is([data-guide=idle],[data-guide=answer],[data-guide=choose]) .siws-ai-char .st-smile{display:inline}',
    '.siws-ai :is([data-guide=think],[data-guide=search]) .siws-ai-char :is(.st-up,.st-flat,.st-think){display:inline}',
    '.siws-ai [data-guide=move] .siws-ai-char .st-grin{display:inline}',
    '.siws-ai [data-guide=arrived] .siws-ai-char :is(.st-happy,.st-grin){display:inline}',
    '.siws-ai [data-guide=fail] .siws-ai-char :is(.st-sad,.st-frown){display:inline}',
    '.siws-ai :is([data-guide=think],[data-guide=search]) .siws-ai-char .arm-l{transform:rotate(-40deg)}',
    '.siws-ai :is([data-guide=think],[data-guide=search]) .siws-ai-char .arm-r{transform:rotate(40deg)}',
    '.siws-ai [data-guide=move] .siws-ai-char .arm-r{transform:rotate(-128deg)}',
    '.siws-ai [data-guide=fail] .siws-ai-char .head{transform:rotate(7deg)}',
    '.siws-ai-char .eyes{animation:siws-ai-blink 5.2s infinite}',
    '@keyframes siws-ai-blink{0%,94%,100%{transform:scaleY(1)}96%{transform:scaleY(.12)}}',
    '.siws-ai-talk .siws-ai-char .mouth{animation:siws-ai-talk .18s ease-in-out 8 alternate}',
    '@keyframes siws-ai-talk{to{transform:scaleY(.3)}}',
    '.siws-ai-wave .siws-ai-char .arm-r{animation:siws-ai-wave .42s ease-in-out 5 alternate}',
    '@keyframes siws-ai-wave{from{transform:rotate(-155deg)}to{transform:rotate(-118deg)}}',
    '.siws-ai-hop .siws-ai-char .body{animation:siws-ai-hop .5s ease-out 2}',
    '@keyframes siws-ai-hop{40%{transform:translateY(-10px)}}',

    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-basis{background:#1a2230;border-bottom-color:#2a3a4c;color:#c9d6e2}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-basis b{color:#f3d38b;font-weight:650}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-basis span{display:block;color:#93a6b8;margin-top:2px}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-welcome b{color:#fff}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-group{margin-top:12px;font-size:11px;font-weight:650;letter-spacing:.04em;color:#7fd6cf}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-examples{margin-top:6px}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-example{background:#18232f;border-color:#2a3a4c;color:#e6ebf3}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-example small{color:#7fd6cf}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-example:hover{background:#1f3040;border-color:#14b8b0;color:#fff}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-msg--assistant{background:#1c2836;color:#e6ebf3}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-msg--user{background:#0e8f89}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-msg--error{background:#35201f;color:#ffc9c0;border-color:#6b3a35}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-sources{border-top-color:#2a3a4c}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-sources a,:is(.siws-ai--twin,.siws-ai--dark) .siws-ai-sources em{background:#121a25;border-color:#33465a;color:#8fe3da}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-sources a:hover{background:#1f3040;border-color:#14b8b0}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-retry{background:#121a25;border-color:#6b3a35;color:#ffc9c0}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-form textarea{background:#0e151e;border-color:#33465a;color:#e6ebf3}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-form textarea::placeholder{color:#7f93a6}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-send:disabled{background:#2c4a50;color:#9fb2c3}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-icon:hover{background:#1f3040;color:#fff}',
    '.siws-ai .siws-ai-scene{display:block;white-space:normal}',
    '.siws-ai .siws-ai-scene-line{display:flex;gap:8px;align-items:flex-start}',
    '.siws-ai .siws-ai-scene-line i{flex:none;width:8px;height:8px;margin-top:7px;border-radius:4px;background:#7f93a6}',
    '.siws-ai .siws-ai-scene--moving .siws-ai-scene-line i{background:#f3d38b}',
    '.siws-ai .siws-ai-scene--arrived .siws-ai-scene-line i{background:#3ddc97}',
    '.siws-ai .siws-ai-scene--failed .siws-ai-scene-line i{background:#ff8a7a}',
    '.siws-ai .siws-ai-scene small{display:block;margin-top:4px;color:var(--ai-dim);font-size:11px}',
    '.siws-ai .siws-ai-choices{display:flex;flex-direction:column;gap:6px;margin-top:8px}',
    '.siws-ai .siws-ai-choice{display:flex;flex-direction:column;align-items:flex-start;gap:1px;width:100%;text-align:left;padding:8px 10px;border-radius:9px;cursor:pointer;',
    'border:1px solid #33465a;background:#121a25;color:#e6ebf3;font:500 13px/1.35 inherit;font-family:inherit}',
    '.siws-ai .siws-ai-choice:hover{border-color:#14b8b0;background:#1f3040;color:#fff}',
    '.siws-ai .siws-ai-choice small{color:#93a6b8;font-size:11px}',
    '.siws-ai .siws-ai-choice[aria-disabled=true]{opacity:.6;cursor:default;border-style:dashed}',
    '.siws-ai .siws-ai-choice[aria-current=true]{border-color:#3ddc97}',
    '@media (max-width:640px),(max-height:500px){.siws-ai .siws-ai-guide,.siws-ai .siws-ai-guide svg{width:48px;height:48px}}',
    // ---- twin companion: the guide pinned at the bottom right, above everything (Unity cards included), with a speech
    // bubble on its left. It never moves, so a press always lands on it.
    '.siws-ai .siws-ai-buddy{position:fixed;z-index:2147483001;right:calc(env(safe-area-inset-right) + var(--buddy-right,16px));bottom:calc(env(safe-area-inset-bottom) + var(--buddy-bottom,18px));',
    'display:flex;flex-direction:row-reverse;align-items:flex-start;gap:4px;pointer-events:none}',
    '.siws-ai-open .siws-ai-buddy{display:none}',
    '.siws-ai .siws-ai-buddy-me{pointer-events:auto;flex:none;width:76px;height:160px;padding:0;border:0;border-radius:12px;background:transparent;cursor:pointer;',
    'overflow:visible;filter:drop-shadow(0 6px 10px #00000066)}',
    '.siws-ai .siws-ai-buddy-me:hover{background:transparent;filter:drop-shadow(0 0 6px #73dec2aa) drop-shadow(0 6px 10px #00000066)}',
    '.siws-ai .siws-ai-buddy-me svg{display:block;width:100%;height:100%;overflow:visible}',
    '.siws-ai .siws-ai-bubble{pointer-events:auto;position:relative;max-width:270px;margin:2px 18px 0 0;padding:9px 30px 9px 12px;border-radius:12px;border-top-right-radius:3px;',
    'background:#121a25;border:1px solid #2a3a4c;color:#e6ebf3;font-size:13px;line-height:1.45;box-shadow:0 10px 26px #0000008c;opacity:0;transform:translateY(6px);',
    'transition:opacity .25s,transform .25s}',
    '.siws-ai .siws-ai-bubble--on{opacity:1;transform:none}',
    '.siws-ai .siws-ai-bubble-x{position:absolute;top:4px;right:4px;width:24px;height:24px;padding:0;border:0;border-radius:6px;background:transparent;color:#93a6b8;cursor:pointer;font:600 15px/1 inherit}',
    '.siws-ai .siws-ai-bubble-x:hover{background:#1f3040;color:#fff}',
    '.siws-ai .siws-ai-bubble-actions{display:flex;flex-wrap:wrap;gap:6px;margin-top:7px}',
    '.siws-ai .siws-ai-bubble-actions button{padding:4px 10px;border-radius:8px;border:1px solid #33465a;background:#18232f;color:#e6ebf3;cursor:pointer;font:600 12px/1.3 inherit;font-family:inherit}',
    '.siws-ai .siws-ai-bubble-actions button:first-child:not(.siws-ai-bubble-quiet){border-color:#14b8b0;background:#0e8f89;color:#fff}',
    '.siws-ai .siws-ai-bubble-actions button:hover{border-color:#73dec2}',
    '.siws-ai .siws-ai-quiet-toggle{margin-top:10px;padding:0;border:0;background:none;color:#7fd6cf;cursor:pointer;text-decoration:underline;font:500 12px/1.4 inherit;font-family:inherit}',
    // ---- ERP companion: same guide on the light ERP page (light bubble and speech line, a little smaller)
    '.siws-ai--light .siws-ai-head{align-items:flex-start;gap:10px}',
    '.siws-ai--light .siws-ai-speech{margin-top:5px;padding:6px 9px;border-radius:9px;border-top-left-radius:2px;background:var(--ai-soft);color:var(--ai-ink);font-size:12px;line-height:1.45;',
    'white-space:normal;overflow:visible;font-weight:400}',
    '.siws-ai--light [data-guide=fail] .siws-ai-speech{background:#fdecea;color:#8a2c22}',
    '.siws-ai--light .siws-ai-buddy-me{width:64px;height:134px;filter:drop-shadow(0 6px 10px #0d3d4a40)}',
    '.siws-ai--light .siws-ai-buddy-me:hover{filter:drop-shadow(0 0 6px #0f7f8699) drop-shadow(0 6px 10px #0d3d4a40)}',
    '.siws-ai--light .siws-ai-bubble{background:#fff;border-color:var(--ai-line);color:var(--ai-ink);box-shadow:0 10px 26px #0d3d4a33}',
    '.siws-ai--light .siws-ai-bubble-x{color:var(--ai-dim)}.siws-ai--light .siws-ai-bubble-x:hover{background:var(--ai-soft);color:var(--ai-ink)}',
    '.siws-ai--light .siws-ai-bubble-actions button{border-color:var(--ai-line);background:#fff;color:var(--ai-ink)}',
    '.siws-ai--light .siws-ai-bubble-actions button:first-child:not(.siws-ai-bubble-quiet){border-color:var(--ai-accent);background:var(--ai-accent);color:#fff}',
    '.siws-ai--light .siws-ai-bubble-actions button:hover{border-color:var(--ai-accent-dark)}',
    '.siws-ai--light .siws-ai-quiet-toggle{color:var(--ai-accent)}',
    'html.siws-ai-pad-buddy body{padding-bottom:150px}',
    '@media (max-width:640px),(max-height:500px){.siws-ai .siws-ai-buddy{--buddy-right:8px;--buddy-bottom:12px}',
    '.siws-ai .siws-ai-buddy-me{width:56px;height:118px}.siws-ai .siws-ai-bubble{max-width:calc(100vw - 140px);font-size:12px}}',
    // ---- console: tabs, guided steps, result cards and display blocks (light by default, dark on the twin)
    '.siws-ai{--tone-ok:#1f9d6b;--tone-warn:#c98a12;--tone-bad:#c8473b;--tone-info:#2f7fc1;--tone-plan:#2f7fc1;--tone-done:#8aa0b2;--ai-card:#f6f9fb;--ai-track:#e3ebf1}',
    ':is(.siws-ai--twin,.siws-ai--dark){--tone-ok:#3ddc97;--tone-warn:#f3c25b;--tone-bad:#ff7a6b;--tone-info:#6cb8ff;--tone-plan:#6cb8ff;--tone-done:#7f93a6;--ai-card:#152130;--ai-track:#223244}',
    '.siws-ai [data-tone=ok]{--tone:var(--tone-ok)}.siws-ai [data-tone=warn]{--tone:var(--tone-warn)}.siws-ai [data-tone=bad]{--tone:var(--tone-bad)}',
    '.siws-ai [data-tone=info]{--tone:var(--tone-info)}.siws-ai [data-tone=plan]{--tone:var(--tone-plan)}.siws-ai [data-tone=done]{--tone:var(--tone-done)}',
    '.siws-ai--twin .siws-ai-panel{width:min(460px,calc(100vw - 102px))}',
    '.siws-ai .siws-ai-tabs{display:flex;gap:6px;padding:8px 10px;border-bottom:1px solid var(--ai-line);overflow-x:auto;flex:none;scrollbar-width:none}',
    '.siws-ai .siws-ai-tabs::-webkit-scrollbar{display:none}',
    '.siws-ai .siws-ai-tab{display:inline-flex;align-items:center;gap:6px;flex:none;height:32px;padding:0 12px 0 9px;border:1px solid var(--ai-line);border-radius:16px;',
    'background:transparent;color:var(--ai-dim);cursor:pointer;font:600 12.5px/1 inherit;font-family:inherit;white-space:nowrap}',
    '.siws-ai .siws-ai-tab svg{width:16px;height:16px;flex:none}',
    '.siws-ai .siws-ai-tab:hover{border-color:var(--ai-accent);color:var(--ai-ink);background:var(--ai-soft)}',
    '.siws-ai .siws-ai-tab[aria-current=true]{border-color:var(--ai-accent);background:var(--ai-accent);color:#fff}',
    '.siws-ai--portal .siws-ai-tabs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--siws-space-2)}',
    '.siws-ai--portal .siws-ai-tab{min-width:0;min-height:44px;height:auto;white-space:normal;text-align:left}',
    '.siws-ai .siws-ai-sources--features{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:stretch;gap:var(--siws-space-2,8px)}',
    '.siws-ai .siws-ai-sources--features > span{grid-column:1/-1;font-weight:700}',
    '.siws-ai .siws-ai-sources--features a{display:flex;align-items:center;min-height:44px;overflow-wrap:anywhere}',
    '.siws-ai .siws-ai-feature-menus{margin-top:var(--siws-space-3,12px)}',
    '.siws-ai .siws-ai-feature-menus summary{cursor:pointer;min-height:44px;align-content:center}',
    '.siws-ai .siws-ai-msg.siws-ai-step,.siws-ai .siws-ai-msg.siws-ai-card{max-width:100%;width:100%;white-space:normal}',
    '.siws-ai .siws-ai-step-title{display:block;font-size:14px;font-weight:700}',
    '.siws-ai .siws-ai-step-note{display:block;margin-top:2px;color:var(--ai-dim);font-size:12px}',
    '.siws-ai .siws-ai-options{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}',
    '.siws-ai .siws-ai-options--grid,.siws-ai .siws-ai-options--home{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr))}',
    '.siws-ai .siws-ai-options--home .siws-ai-option{padding:12px}',
    '.siws-ai .siws-ai-options--list{display:flex;flex-direction:column;flex-wrap:nowrap;gap:4px;max-height:300px;overflow-y:auto;padding-right:2px;overscroll-behavior:contain}',
    '.siws-ai .siws-ai-option{display:flex;align-items:center;gap:8px;min-width:0;padding:8px 10px;border:1px solid var(--ai-line);border-radius:10px;background:var(--ai-card);',
    'color:var(--ai-ink);cursor:pointer;text-align:left;font:500 13px/1.35 inherit;font-family:inherit}',
    '.siws-ai .siws-ai-options--chips .siws-ai-option{padding:6px 10px}',
    '.siws-ai .siws-ai-options--list .siws-ai-option{flex:none}',
    '.siws-ai .siws-ai-option:hover:not(:disabled){border-color:var(--ai-accent);background:var(--ai-soft);color:var(--ai-ink)}',
    '.siws-ai .siws-ai-option:disabled{opacity:.4;cursor:default}',
    '.siws-ai .siws-ai-option[aria-pressed=true]{border-color:var(--ai-accent);box-shadow:inset 0 0 0 1px var(--ai-accent);opacity:1}',
    '.siws-ai .siws-ai-option[data-muted=true]{border-style:dashed}',
    '.siws-ai .siws-ai-option[data-muted=true] .siws-ai-option-label{color:var(--ai-dim)}',
    '.siws-ai .siws-ai-option-icon{flex:none;display:inline-flex;width:30px;height:30px;align-items:center;justify-content:center;border-radius:8px;background:var(--ai-soft);color:var(--ai-accent)}',
    '.siws-ai .siws-ai-option-icon svg{width:18px;height:18px}',
    '.siws-ai .siws-ai-option-body{display:flex;flex-direction:column;min-width:0;flex:1}',
    '.siws-ai .siws-ai-option-label{font-weight:650;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '.siws-ai .siws-ai-option small{color:var(--ai-dim);font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '.siws-ai .siws-ai-option-badge{flex:none;padding:2px 6px;border-radius:6px;background:var(--ai-line);color:var(--ai-dim);font:600 10.5px/1.3 inherit;font-style:normal}',
    '.siws-ai .siws-ai-option-badge[data-tone]{background:var(--tone);color:#0b1620}',
    '.siws-ai .siws-ai-filter{display:flex;flex-wrap:wrap;gap:4px;margin-top:8px}',
    '.siws-ai .siws-ai-chip{height:26px;padding:0 10px;border:1px solid var(--ai-line);border-radius:13px;background:transparent;color:var(--ai-dim);cursor:pointer;font:600 11.5px/1 inherit;font-family:inherit}',
    '.siws-ai .siws-ai-chip:hover{border-color:var(--ai-accent);color:var(--ai-ink)}',
    '.siws-ai .siws-ai-chip[aria-pressed=true]{background:var(--ai-accent);border-color:var(--ai-accent);color:#fff}',
    '.siws-ai .siws-ai-inline{display:flex;gap:6px;margin:8px 0 0!important}',
    '.siws-ai .siws-ai-inline input{flex:1;min-width:0;height:34px;padding:0 10px;border:1px solid var(--ai-line);border-radius:8px;background:var(--ai-card);color:var(--ai-ink);font:14px/1 inherit;font-family:inherit;outline:none}',
    '.siws-ai .siws-ai-inline input:focus{border-color:var(--ai-accent)}',
    '.siws-ai .siws-ai-inline button{height:34px;padding:0 14px;border:0;border-radius:8px;background:var(--ai-accent);color:#fff;cursor:pointer;font:650 13px/1 inherit;font-family:inherit}',
    '.siws-ai .siws-ai-card-head{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin-bottom:8px}',
    '.siws-ai .siws-ai-card-head b{font-size:14px;font-weight:700}',
    '.siws-ai .siws-ai-card-tag{flex:none;font-size:10.5px;color:var(--ai-dim)}',
    '.siws-ai .siws-ai-card-body > * + *{margin-top:10px}',
    '.siws-ai .siws-ai-card-text{white-space:pre-wrap}',
    '.siws-ai .siws-ai-evidence{margin-top:10px;padding-top:8px;border-top:1px dashed var(--ai-line)}',
    '.siws-ai .siws-ai-evidence-title{display:block;font-size:11px;font-weight:650;color:var(--ai-accent)}',
    '.siws-ai .siws-ai-skeleton{height:64px;border-radius:8px;background:linear-gradient(90deg,var(--ai-track) 0%,var(--ai-soft) 50%,var(--ai-track) 100%);background-size:200% 100%;animation:siws-ai-shimmer 1.2s linear infinite}',
    '@keyframes siws-ai-shimmer{to{background-position:-200% 0}}',
    '.siws-ai .siws-ai-actions{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}',
    '.siws-ai .siws-ai-action{padding:5px 11px;border:1px solid var(--ai-accent);border-radius:8px;background:transparent;color:var(--ai-accent);cursor:pointer;font:600 12px/1.3 inherit;font-family:inherit}',
    '.siws-ai .siws-ai-action:hover{background:var(--ai-accent);color:#fff}',
    '.siws-ai .siws-ai-action--quiet{border-color:var(--ai-line);color:var(--ai-dim)}',
    '.siws-ai .siws-ai-block-title{display:block;margin-bottom:6px;font-size:12px;font-weight:650;color:var(--ai-dim)}',
    '.siws-ai .siws-ai-block-foot{margin-top:4px;font-size:11px;color:var(--ai-dim)}',
    '.siws-ai .siws-ai-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(96px,1fr));gap:6px}',
    '.siws-ai .siws-ai-kpi{position:relative;min-width:0;padding:8px 10px 8px 12px;border-radius:9px;background:var(--ai-card);border:1px solid var(--ai-line)}',
    '.siws-ai .siws-ai-kpi::before{content:"";position:absolute;left:0;top:8px;bottom:8px;width:3px;border-radius:2px;background:var(--tone,transparent)}',
    '.siws-ai .siws-ai-kpi span{display:block;font-size:11px;color:var(--ai-dim)}',
    '.siws-ai .siws-ai-kpi b{display:block;margin-top:2px;font-size:15px;font-weight:700;line-height:1.25;overflow-wrap:anywhere}',
    '.siws-ai .siws-ai-kpi[data-tone] b{color:var(--tone)}',
    '.siws-ai .siws-ai-kpi small{display:block;margin-top:1px;font-size:11px;color:var(--ai-dim)}',
    '.siws-ai .siws-ai-bars{display:grid;grid-template-columns:minmax(52px,max-content) 1fr auto;gap:5px 8px;align-items:center;font-size:12px}',
    '.siws-ai .siws-ai-bar-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:110px}',
    '.siws-ai .siws-ai-bar-track{height:10px;border-radius:5px;background:var(--ai-track);overflow:hidden}',
    '.siws-ai .siws-ai-bar-fill{height:100%;border-radius:5px;background:var(--tone,var(--ai-accent));min-width:2px;transition:width .5s ease}',
    '.siws-ai .siws-ai-bar-value{font-variant-numeric:tabular-nums;color:var(--ai-dim);text-align:right;white-space:nowrap;font-size:11.5px}',
    '.siws-ai .siws-ai-gantt{color:var(--ai-ink)}',
    '.siws-ai .siws-ai-gantt svg{display:block;width:100%;height:auto}',
    '.siws-ai .siws-ai-gantt text{font-family:inherit;fill:var(--ai-dim)}',
    '.siws-ai .siws-ai-gantt .siws-ai-gantt-row{fill:var(--ai-ink);font-weight:600}',
    '.siws-ai .siws-ai-gantt-grid{stroke:currentColor;stroke-opacity:.12}',
    '.siws-ai .siws-ai-gantt-band{fill:currentColor;fill-opacity:.04}',
    '.siws-ai .siws-ai-gantt .siws-ai-gantt-label{fill:var(--ai-ink);font-weight:600;paint-order:stroke;stroke:var(--ai-card);stroke-width:2.4px;stroke-linejoin:round}',
    '.siws-ai .siws-ai-gantt-today{stroke:var(--tone-bad);stroke-width:1.2;stroke-dasharray:3 2}',
    '.siws-ai .siws-ai-gantt .siws-ai-gantt-now{fill:var(--tone-bad);font-weight:700}',
    '.siws-ai .siws-ai-legend{display:flex;flex-wrap:wrap;gap:10px;margin-top:4px;font-size:11px;color:var(--ai-dim)}',
    '.siws-ai .siws-ai-legend i{display:inline-block;width:10px;height:10px;margin-right:4px;border-radius:3px;vertical-align:-1px}',
    '.siws-ai .siws-ai-table{max-height:280px;overflow:auto;border:1px solid var(--ai-line);border-radius:9px;overscroll-behavior:contain}',
    '.siws-ai .siws-ai-table table{width:100%;border-collapse:collapse;font-size:12px}',
    '.siws-ai .siws-ai-table th{position:sticky;top:0;z-index:1;padding:6px 8px;background:var(--ai-soft);color:var(--ai-dim);font-weight:650;text-align:left;white-space:nowrap}',
    '.siws-ai .siws-ai-table td{padding:5px 8px;border-top:1px solid var(--ai-line);white-space:nowrap}',
    '.siws-ai .siws-ai-table td:first-child{font-weight:600}',
    '.siws-ai .siws-ai-dot{display:inline-block;width:7px;height:7px;margin-right:6px;border-radius:4px;background:var(--tone,transparent);vertical-align:1px}',
    '.siws-ai .siws-ai-note{padding:7px 10px;border-radius:8px;border:1px solid var(--tone,var(--ai-line));background:var(--ai-card);font-size:12px;white-space:pre-wrap}',
    ':is(.siws-ai--twin,.siws-ai--dark) .siws-ai-table th{background:#1b2a3a}',
    '@media (prefers-reduced-motion:reduce){.siws-ai .siws-ai-pending i{animation:none;opacity:.7}',
    '.siws-ai .siws-ai-skeleton{animation:none}.siws-ai .siws-ai-bar-fill{transition:none}',
    '.siws-ai--twin .siws-ai-speech,.siws-ai .siws-ai-bubble,.siws-ai-char .arm,.siws-ai-char .head{transition:none}',
    '.siws-ai-char *{animation:none!important}}'
  ].join('');

  // ------------------------------------------------------------------ DOM

  var CHAT_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 18l-1 3 4-2h9a3 3 0 0 0 3-3V7a3 3 0 0 0-3-3H7a3 3 0 0 0-3 3v9a3 3 0 0 0 1 2z"/><path d="M8 10h8M8 14h5"/></svg>';
  var CLOSE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';

  var root, launch, panel, log, subtitle, input, send, resetButton, counter, speech, replayLine;

  // Yard guide (original 2D vector): hard hat, high-visibility vest over navy coveralls, gloves and boots. Head, arms and
  // legs are separate groups so the figure can wave, point, blink and talk; faces and the tablet per mood (st-*).
  // The panel header shows the head and chest (viewBox crop), the screen companion the whole figure.
  function guideSvg(viewBox) {
    return '<svg class="siws-ai-char" viewBox="' + viewBox + '" aria-hidden="true">' +
      '<ellipse cx="50" cy="164" rx="21" ry="3.6" fill="#00000059"/>' +
      '<g class="body">' +
      '<g class="leg leg-l"><rect x="38" y="106" width="10" height="46" rx="4.5" fill="#1d3a5f"/>' +
      '<path d="M37 150h12v9H33q-2.4 0-1.8-2.6l.9-3.4q.6-3 4.9-3z" fill="#2b2f36"/></g>' +
      '<g class="leg leg-r"><rect x="52" y="106" width="10" height="46" rx="4.5" fill="#1d3a5f"/>' +
      '<path d="M51 150h12q4.3 0 4.9 3l.9 3.4q.6 2.6-1.8 2.6H51z" fill="#2b2f36"/></g>' +
      '<g class="arm arm-l"><rect x="23" y="63" width="10" height="38" rx="5" fill="#1d3a5f"/><circle cx="28" cy="102" r="5.4" fill="#e3b341"/></g>' +
      '<g class="torso"><rect x="30" y="58" width="40" height="56" rx="13" fill="#1d3a5f"/>' +
      '<path d="M33 63q3-4 9-5l8 9 8-9q6 1 9 5v38q0 4-4 4H37q-4 0-4-4z" fill="#ff8a1f"/>' +
      '<path d="M33.5 83h33M33.5 94h33" stroke="#e8f0f2" stroke-width="3"/>' +
      '<rect x="54" y="69" width="9" height="5" rx="1" fill="#14b8b0"/>' +
      '<g class="st st-think"><rect x="35" y="72" width="30" height="22" rx="2.5" fill="#203040" stroke="#7fd6cf" stroke-width="1.4"/>' +
      '<path d="M39 78h18M39 83h13M39 88h16" stroke="#7fd6cf" stroke-width="1.3"/></g></g>' +
      '<g class="arm arm-r"><rect x="67" y="63" width="10" height="38" rx="5" fill="#1d3a5f"/><circle cx="72" cy="102" r="5.4" fill="#e3b341"/></g>' +
      '<g class="head">' +
      '<rect x="45" y="50" width="10" height="11" rx="3" fill="#e9b98f"/>' +
      '<circle cx="33" cy="40" r="3.8" fill="#e9b98f"/><circle cx="67" cy="40" r="3.8" fill="#e9b98f"/>' +
      '<ellipse cx="50" cy="39" rx="17" ry="18" fill="#f2c9a0"/>' +
      '<circle cx="40.5" cy="46" r="3.1" fill="#f29a8a" opacity=".45"/><circle cx="59.5" cy="46" r="3.1" fill="#f29a8a" opacity=".45"/>' +
      '<g class="eyes st st-open"><ellipse cx="43" cy="40" rx="2.4" ry="2.8" fill="#2b2b2b"/><ellipse cx="57" cy="40" rx="2.4" ry="2.8" fill="#2b2b2b"/>' +
      '<circle cx="43.9" cy="38.9" r=".85" fill="#fff"/><circle cx="57.9" cy="38.9" r=".85" fill="#fff"/></g>' +
      '<g class="st st-up"><ellipse cx="43.6" cy="37.6" rx="2.3" ry="2.6" fill="#2b2b2b"/><ellipse cx="57.6" cy="37.6" rx="2.3" ry="2.6" fill="#2b2b2b"/></g>' +
      '<path class="st st-happy" d="M39.8 41q3.2-3.8 6.4 0M53.8 41q3.2-3.8 6.4 0" stroke="#2b2b2b" stroke-width="1.9" fill="none" stroke-linecap="round"/>' +
      '<path class="st st-sad" d="M38.5 34.5l6.5-1.8M61.5 34.5l-6.5-1.8" stroke="#5a3a28" stroke-width="1.7" stroke-linecap="round"/>' +
      '<g class="mouth">' +
      '<path class="st st-smile" d="M44.5 47.5q5.5 4.6 11 0" stroke="#8a4b2a" stroke-width="1.9" fill="none" stroke-linecap="round"/>' +
      '<path class="st st-grin" d="M43.5 46.5q6.5 7.5 13 0z" fill="#fff" stroke="#8a4b2a" stroke-width="1.6" stroke-linejoin="round"/>' +
      '<path class="st st-flat" d="M46.5 48.5h7" stroke="#8a4b2a" stroke-width="1.9" stroke-linecap="round"/>' +
      '<path class="st st-frown" d="M45 50.5q5-3.6 10 0" stroke="#8a4b2a" stroke-width="1.9" fill="none" stroke-linecap="round"/></g>' +
      '<path d="M31 32C31 14.5 69 14.5 69 32z" fill="#f5c400"/><rect x="27" y="30" width="46" height="5.2" rx="2.6" fill="#d9a900"/>' +
      '<rect x="48" y="15.5" width="4" height="15" fill="#d9a900"/><rect x="42.5" y="21.5" width="15" height="5" rx="1.5" fill="#14b8b0"/>' +
      '</g></g></svg>';
  }

  var GUIDE_LINES = {
    idle: '무엇을 도와드릴까요? 위 버튼으로 자산이나 계획을 고르시면 바로 보여 드려요.',
    think: 'ERP에서 계획과 실적을 확인하고 있어요.',
    answer: '조회 결과예요. 출처에서 원본을 확인할 수 있어요.',
    choose: '비슷한 대상이 여러 개예요. 이동할 곳을 골라 주세요.',
    fail: '이번 요청은 처리하지 못했어요. 아래 이유를 확인해 주세요.'
  };

  // A short one-off motion on the panel guide or the companion (talk, wave, hop); none with reduced motion (CSS).
  function act(target, name, ms) {
    if (!target) return;
    target.classList.remove(name);
    void target.offsetWidth;   // restart
    target.classList.add(name);
    clearTimeout(target['_' + name]);
    target['_' + name] = setTimeout(function () { target.classList.remove(name); }, ms);
  }

  function setGuide(mode, line) {
    if (!companion || !panel) return;
    panel.setAttribute('data-guide', mode);
    var fallback = !twin && mode === 'idle' ? '무엇을 도와드릴까요? 위 버튼으로 계획이나 현황을 고르시면 바로 보여 드려요.' : GUIDE_LINES[mode];
    speech.textContent = line || fallback || GUIDE_LINES.idle;
    if (state.open) act(panel, mode === 'arrived' ? 'siws-ai-hop' : 'siws-ai-talk', 1500);
    if (buddy) buddy.setAttribute('data-guide', mode === 'answer' || mode === 'choose' ? 'idle' : mode);
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function button(className, text) {
    var node = el('button', className, text);
    node.type = 'button';
    return node;
  }

  // One press, one action. A plain click listener misses a press when the button moves or is rebuilt between
  // pointerdown and pointerup (the click then needs a second try). The pointer is captured on the button and the
  // action runs on release; the click that follows is ignored. Keyboard (Enter/Space) still comes in as a click.
  function press(node, run) {
    var down = null, handledAt = 0;
    node.addEventListener('pointerdown', function (event) {
      if (event.button !== 0 || !event.isPrimary) return;
      down = { id: event.pointerId, x: event.clientX, y: event.clientY };
      state.pressing = true;
      try { node.setPointerCapture(event.pointerId); } catch (e) { /* capture is a help, not a need */ }
    });
    function release(event, cancelled) {
      if (!down || event.pointerId !== down.id) return;
      var moved = Math.abs(event.clientX - down.x) + Math.abs(event.clientY - down.y);
      down = null;
      state.pressing = false;
      if (cancelled || moved > 24 || node.disabled) return;
      handledAt = Date.now();
      run(event);
    }
    node.addEventListener('pointerup', function (event) { release(event, false); });
    node.addEventListener('pointercancel', function (event) { release(event, true); });
    node.addEventListener('click', function (event) {
      if (Date.now() - handledAt < 700) { event.preventDefault(); return; }
      if (!node.disabled) run(event);
    });
  }

  function build() {
    var style = el('style');
    style.textContent = css;
    document.head.appendChild(style);

    root = el('div', 'siws-ai siws-ai--' + context + (companion && !twin ? ' siws-ai--light' : ''));
    root.hidden = true;
    // Pages with a dark work theme (ERP <html data-theme="dark">) reuse the Twin dark colours, not its layout.
    if (!twin) {
      var syncTheme = function () { root.classList.toggle('siws-ai--dark', document.documentElement.getAttribute('data-theme') === 'dark'); };
      syncTheme();
      new MutationObserver(syncTheme).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    }

    launch = button('siws-ai-launch');
    launch.innerHTML = CHAT_ICON;   // static markup only
    launch.appendChild(el('span', null, '도우미'));
    launch.setAttribute('aria-label', 'SIWS 도우미 열기');
    launch.setAttribute('aria-expanded', 'false');
    launch.title = 'ERP·디지털 트윈 조회 도우미';
    launch.hidden = !launcherWanted || companion;   // the companion is the way in
    press(launch, function () { open(); });

    panel = el('div', 'siws-ai-panel');
    panel.hidden = true;
    panel.id = 'siws-ai-panel';
    panel.tabIndex = -1;
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-label', 'SIWS 도우미');
    launch.setAttribute('aria-controls', panel.id);

    var head = el('div', 'siws-ai-head');
    var title = el('div', 'siws-ai-title');
    if (companion) {
      var guide = el('div', 'siws-ai-guide');
      guide.innerHTML = guideSvg('24 12 52 60');   // static markup only: head and chest
      guide.setAttribute('aria-hidden', 'true');
      head.appendChild(guide);
      if (twin) panel.setAttribute('aria-label', 'SIWS 야드 안내');
    }
    title.appendChild(el('b', null, twin ? 'SIWS 야드 안내' : 'SIWS 도우미'));
    subtitle = el('span', null, screen.label);
    title.appendChild(subtitle);
    if (companion) {
      speech = el('div', 'siws-ai-speech');
      speech.setAttribute('role', 'status');
      title.appendChild(speech);
    }
    resetButton = button('siws-ai-icon', '새 대화');
    resetButton.title = '대화 기록 지우기';
    press(resetButton, function () { reset(); if (!coarsePointer()) input.focus(); });
    var close = button('siws-ai-icon');
    close.innerHTML = CLOSE_ICON;
    close.setAttribute('aria-label', '도우미 닫기');
    close.title = '닫기 (Esc)';
    press(close, function () { closePanel(); });
    head.appendChild(title);
    head.appendChild(resetButton);
    head.appendChild(close);
    panel.appendChild(head);

    if (twin) {
      var basis = el('div', 'siws-ai-basis');
      replayLine = el('b', null, '이 화면 재생: 확인 중');
      basis.appendChild(replayLine);
      basis.appendChild(el('span', null, screen.basis));
      panel.appendChild(basis);
    } else if (screen.basis) panel.appendChild(el('div', 'siws-ai-basis', screen.basis));
    panel.appendChild(buildTabs());

    log = el('div', 'siws-ai-log');
    log.setAttribute('role', 'log');
    log.setAttribute('aria-live', 'polite');
    log.setAttribute('aria-relevant', 'additions');
    panel.appendChild(log);

    var form = el('form', 'siws-ai-form');
    form.noValidate = true;
    input = el('textarea');
    input.rows = 1;
    input.maxLength = MESSAGE_LIMIT;
    input.placeholder = '질문을 입력하세요';
    input.setAttribute('aria-label', '도우미에게 질문');
    input.setAttribute('enterkeyhint', 'send');
    input.addEventListener('input', onInput);
    send = el('button', 'siws-ai-send', '보내기');
    send.type = 'submit';
    form.appendChild(input);
    form.appendChild(send);
    form.addEventListener('submit', function (event) { event.preventDefault(); submit(); });
    panel.appendChild(form);

    var foot = el('div', 'siws-ai-foot');
    foot.appendChild(el('span', 'siws-ai-keys', 'Enter 보내기 · Shift+Enter 줄바꿈 · Esc 닫기'));
    counter = el('span', 'siws-ai-count');
    counter.setAttribute('aria-live', 'polite');
    foot.appendChild(counter);
    panel.appendChild(foot);

    root.appendChild(launch);
    root.appendChild(panel);
    if (companion) buildBuddy();
    document.body.appendChild(root);
    renderWelcome();
    setGuide('idle');
  }

  function onInput() {
    autosize();
    var n = input.value.length;
    counter.textContent = n > MESSAGE_LIMIT - 300 ? n + ' / ' + MESSAGE_LIMIT : '';
    counter.className = 'siws-ai-count' + (n >= MESSAGE_LIMIT - 50 ? ' siws-ai-count--near' : '');
  }

  function autosize() {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight + 2, 140) + 'px';
  }

  function renderWelcome() {
    if (state.pressing) { setTimeout(renderWelcome, 250); return; }
    if (twin) { renderTwinWelcome(); return; }
    markTab(null);
    log.textContent = '';
    var welcome = el('div', 'siws-ai-welcome');
    welcome.appendChild(el('b', null, '무엇을 찾아볼까요?'));
    welcome.appendChild(el('span', null, screen.intro));
    welcome.appendChild(el('p', null, '호선번호(SN…)나 블록번호를 넣으면 더 정확합니다. 대화는 이 페이지에만 남고 새로고침·로그아웃하면 지워집니다.'));
    var examples = el('div', 'siws-ai-examples');
    screen.topics.forEach(function (key) {
      var topic = TOPICS[key];
      var question = topic.ask(state.samples);
      var item = button('siws-ai-example');
      item.appendChild(el('small', null, topic.tag));
      item.appendChild(el('span', null, question || topic.template + '…'));
      item.disabled = state.busy;
      press(item, function () {
        if (question) { ask(question); return; }
        input.value = topic.template;   // no ID known: the user completes the number
        onInput();
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
      });
      examples.appendChild(item);
    });
    welcome.appendChild(examples);
    if (companion && buddyQuiet()) {
      var talk = button('siws-ai-quiet-toggle', '도우미 말풍선 다시 켜기');
      press(talk, function () { setBuddyQuiet(false); talk.remove(); });
      welcome.appendChild(talk);
    }
    log.appendChild(welcome);
  }

  function renderTwinWelcome() {
    log.textContent = '';
    markTab(null);
    var welcome = el('div', 'siws-ai-welcome');
    welcome.appendChild(el('b', null, '무엇부터 살펴볼까요?'));
    welcome.appendChild(el('span', null, '버튼으로 대상과 조건을 고르면 그 범위 안에서만 조회하고 카메라를 옮겨요. 재생 일자는 바꾸지 않습니다.'));
    welcome.appendChild(homeCards());
    welcome.appendChild(el('p', null, '결과는 ERP 원본을 차트와 표로 보여 드리고, 자유 질문은 로컬 모델이 답합니다. 대화는 이 페이지에만 남습니다.'));
    if (buddyQuiet()) {
      var talk = button('siws-ai-quiet-toggle', '안내원 말풍선 다시 켜기');
      press(talk, function () { setBuddyQuiet(false); talk.remove(); });
      welcome.appendChild(talk);
    }
    log.appendChild(welcome);
  }

  function addMessage(role, text) {
    var welcome = log.querySelector('.siws-ai-welcome');
    if (welcome) welcome.remove();
    var bubble = el('div', 'siws-ai-msg siws-ai-msg--' + role, text);
    log.appendChild(bubble);
    log.scrollTop = log.scrollHeight;
    return bubble;
  }

  // A long answer is read from its start: bring the top of the bubble into view rather than the end of the log.
  function reveal(bubble) {
    log.scrollTop = bubble.offsetHeight > log.clientHeight - 24 ? bubble.offsetTop - log.offsetTop - 8 : log.scrollHeight;
  }

  // Where a source opens: 'view' = an ERP view on this ERP page (hash deep link, handled in place),
  // 'here' = this very page, 'tab' = another page, opened in a new tab so this screen and the conversation stay.
  function linkKind(url) {
    var target;
    try { target = new URL(url, location.href); } catch (e) { return null; }
    if (target.origin !== location.origin) return null;
    var samePage = target.pathname === location.pathname && target.search === location.search;
    if (samePage && context === 'erp' && target.hash.length > 1) return 'view';
    if (samePage && !target.hash) return 'here';
    return 'tab';
  }

  function addSources(bubble, sources, heading, featureGrid) {
    if (!Array.isArray(sources) || !sources.length) return;
    var box = el('div', 'siws-ai-sources' + (featureGrid ? ' siws-ai-sources--features' : ''));
    if (heading || !featureGrid) box.appendChild(el('span', null, heading || '출처'));
    (featureGrid ? sources : sources.slice(0, 8)).forEach(function (source) {
      if (!source) return;
      var label = String(source.label || source.url || '출처').slice(0, 80);
      var url = typeof source.url === 'string' ? source.url : '';
      var kind = url.charAt(0) === '/' && url.charAt(1) !== '/' && url.charAt(1) !== '\\' ? linkKind(url) : null;
      var block = twin && kind ? sceneBlock(url) : '';
      if (block) {
        // Twin: a twin link to a block becomes a move in this scene (a button the user presses), not a new page.
        var show = button('siws-ai-source-move', '장면에서 ' + block + ' 보기');
        show.title = '이 화면의 카메라를 블록으로 옮깁니다 (재생 일자는 그대로)';
        press(show, function () { if (!state.busy) moveRequest(null, block); });
        box.appendChild(show);
        return;
      }
      if (!kind) {
        box.appendChild(el('em', null, label));
        return;
      }
      var link = el('a', null, kind === 'tab' ? label + ' ↗' : kind === 'here' ? label + ' (현재 화면)' : label);
      link.href = url;   // same-origin path only
      link.title = kind === 'tab' ? '새 탭에서 열기' : kind === 'view' ? 'ERP에서 이 화면 열기' : '도우미를 닫고 현재 화면 보기';
      link.addEventListener('click', function (event) { followSource(event, url, kind); });
      box.appendChild(link);
    });
    bubble.appendChild(box);
  }

  function sceneBlock(url) {
    try {
      var target = new URL(url, location.href);
      var block = target.pathname === location.pathname ? target.searchParams.get('block') || '' : '';
      return SN_BLOCK.test(block) || /^[A-Z0-9][A-Z0-9_-]{1,40}$/i.test(block) ? block.toUpperCase() : '';
    } catch (e) { return ''; }
  }

  function followSource(event, url, kind) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;   // browser's own new tab/window
    event.preventDefault();
    if (kind === 'tab') {
      // window.open keeps the opener, so the new tab starts with this tab's login (sessionStorage is copied).
      if (!window.open(url, '_blank')) location.href = url;
      return;
    }
    if (kind === 'here' || !docked()) closePanel(true);
    if (kind === 'view') location.hash = new URL(url, location.href).hash;   // the ERP opens the view on hashchange
  }

  function setBusy(busy) {
    state.busy = busy;
    send.disabled = busy;
    resetButton.disabled = busy;
    send.textContent = busy ? '답변 중' : '보내기';
    Array.prototype.forEach.call(log.querySelectorAll('.siws-ai-example'), function (item) { item.disabled = busy; });
  }

  // ------------------------------------------------------------------ requests

  function headers(json) {
    var h = { Accept: 'application/json' };
    if (json) h['Content-Type'] = 'application/json';
    if (state.token) h.Authorization = 'Bearer ' + state.token;
    return h;
  }

  function checkHealth() {
    clearTimeout(state.retryTimer);
    if (!window.isSecureContext || !state.token || state.checking) {
      applyAvailability();
      return;
    }

    state.checking = true;
    var token = state.token;
    fetch('/assistant/health', { headers: headers(false), credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) {
        if (!response.ok) throw new Error('health ' + response.status);
        return response.json();
      })
      .then(function (body) {
        if (token !== state.token) return;
        state.healthy = !!(body && body.ready === true);
        if (body && typeof body.model === 'string') state.model = body.model;
      })
      .catch(function () {
        if (token === state.token) state.healthy = false;
      })
      .then(function () {
        state.checking = false;
        if (token !== state.token) { checkHealth(); return; }
        state.checked = true;
        applyAvailability();
        if (!state.healthy && state.token) state.retryTimer = setTimeout(checkHealth, RETRY_HEALTH_MS);
      });
  }

  // Real IDs for the example questions, read with this login (the ERP read permission applies; a refusal keeps the
  // examples without an ID). Once per login, when the panel first opens.
  function loadSamples() {
    if (state.samplesFor === state.token) return;
    state.samplesFor = state.token;
    var token = state.token;
    function get(route) {
      return fetch('/api/' + route, { headers: headers(false), credentials: 'same-origin', cache: 'no-store' })
        .then(function (response) { return response.ok ? response.json() : null; })
        .catch(function () { return null; });
    }
    function pick(rows, key, pattern) {
      if (!Array.isArray(rows)) return '';
      for (var i = 0; i < rows.length; i++) {
        var value = rows[i] && rows[i][key];
        if (typeof value === 'string' && pattern.test(value)) return value.toUpperCase();
      }
      return '';
    }
    var wanted = screen.topics.join(' ');
    Promise.all([
      /hull/.test(wanted) ? get('hull_overview?size=30') : null,
      /block/i.test(wanted) ? get('erection_timeline?size=30') : null,
      /crane/.test(wanted) ? get('crane_activity') : null
    ]).then(function (replies) {
      if (token !== state.token) return;
      state.samples = {
        hull: pick(replies[0] && replies[0].rows, 'hull', SN_HULL),
        block: pick(replies[1] && replies[1].rows, 'block', SN_BLOCK),
        crane: pick(replies[2] && replies[2].cranes, 'id', CRANE_ID)
      };
      if (!state.busy && log.querySelector('.siws-ai-welcome')) renderWelcome();
    });
  }

  function status() {
    if (!window.isSecureContext) return 'unsupported';
    if (!state.token || (context === 'erp' && signedOut())) return 'login';
    if (state.healthy) return 'ready';
    return state.checking || !state.checked ? 'checking' : 'offline';
  }

  function available() {
    return status() === 'ready';
  }

  function applyAvailability() {
    if (!root) return;
    var on = available();
    root.hidden = !on;
    document.documentElement.classList.toggle('siws-ai-pad', on && context === 'erp' && !launch.hidden);
    if (!on && state.open) closePanel(true);
    subtitle.textContent = screen.label + (state.model ? ' · ' + state.model : '');
  }

  function ask(text) {
    if (state.busy) return;
    input.value = text;
    onInput();
    submit();
  }

  function submit() {
    var message = input.value.trim();
    if (!message || state.busy || !available()) return;
    input.value = '';
    onInput();
    var feature = findFeature(message);
    if (feature) {
      addMessage('user', message);
      showFeatures([feature]);
      return;
    }
    var target = twin ? moveTarget(message) : null;
    if (target !== null) moveRequest(message, target);
    else request(message);
  }

  function request(message) {
    setBusy(true);
    var generation = state.generation;
    var history = state.history.slice(-HISTORY_LIMIT);
    addMessage('user', message);
    var pending = addMessage('assistant', '');
    var dots = el('span', 'siws-ai-pending');
    dots.appendChild(el('i'));
    dots.appendChild(el('i'));
    dots.appendChild(el('i'));
    var waitText = document.createTextNode(' ERP 조회 후 답변 작성 중');
    dots.appendChild(waitText);
    pending.appendChild(dots);
    pending.setAttribute('aria-busy', 'true');
    setGuide('think');

    var started = Date.now();
    var ticker = setInterval(function () {
      var seconds = Math.round((Date.now() - started) / 1000);
      waitText.nodeValue = ' ERP 조회 후 답변 작성 중 · ' + seconds + '초' + (seconds >= 15 ? ' (로컬 모델은 30초 넘게 걸릴 수 있습니다)' : '');
    }, 1000);
    var controller = window.AbortController ? new AbortController() : null;
    var timer = setTimeout(function () { if (controller) controller.abort(); }, REQUEST_TIMEOUT_MS);
    fetch('/assistant/chat', {
      method: 'POST',
      headers: headers(true),
      credentials: 'same-origin',
      body: JSON.stringify({ message: message, history: history, context: context }),
      signal: controller ? controller.signal : undefined
    })
      .then(function (response) {
        return response.json().catch(function () { return null; }).then(function (body) {
          if (!response.ok) {
            var failure = new Error(errorText(response.status, body));
            failure.status = response.status;
            throw failure;
          }
          if (!body || typeof body.answer !== 'string') throw new Error('응답 형식이 올바르지 않습니다.');
          return body;
        });
      })
      .then(function (body) {
        if (generation !== state.generation) return;
        pending.removeAttribute('aria-busy');
        pending.textContent = body.answer || '(빈 답변)';
        var evidence = Array.isArray(body.views) ? body.views.filter(function (v) { return v && Array.isArray(v.blocks) && v.blocks.length; }) : [];
        if (evidence.length) {
          // The model's sentence first, then the lookup it was based on as charts and tables.
          pending.textContent = '';
          pending.className = 'siws-ai-msg siws-ai-msg--assistant siws-ai-card';
          pending.appendChild(el('p', 'siws-ai-card-text', body.answer || '(빈 답변)'));
          evidence.forEach(function (shown) {
            var section = el('div', 'siws-ai-card-body siws-ai-evidence');
            section.appendChild(el('span', 'siws-ai-evidence-title', '근거 데이터 · ' + str(shown.title)));
            renderBlocks(section, shown.blocks);
            pending.appendChild(section);
          });
        }
        addSources(pending, body.sources);
        if (typeof body.model === 'string' && body.model) {
          state.model = body.model;
          subtitle.textContent = screen.label + ' · ' + state.model;
        }
        setGuide('answer');
        state.history.push({ role: 'user', content: message });
        state.history.push({ role: 'assistant', content: (body.answer || '(빈 답변)').slice(0, 2500) });
        if (state.history.length > HISTORY_LIMIT * 2) state.history = state.history.slice(-HISTORY_LIMIT * 2);
        reveal(pending);
      })
      .catch(function (error) {
        if (generation !== state.generation) return;
        var code = error && error.status;
        var text = error && error.name === 'AbortError' ? '답변이 ' + Math.round(REQUEST_TIMEOUT_MS / 1000) + '초 안에 오지 않아 중단했습니다. 질문을 짧게 해서 다시 시도해 주세요.'
          : error instanceof TypeError ? '도우미 서버에 연결할 수 없습니다. 네트워크를 확인해 주세요.'
          : (error && error.message) || '알 수 없는 오류가 발생했습니다.';
        pending.removeAttribute('aria-busy');
        pending.className = 'siws-ai-msg siws-ai-msg--error';
        pending.textContent = text;
        setGuide('fail', '조회하지 못했어요. ' + text);
        if (code === 401) {
          pending.appendChild(document.createTextNode('\n' + (context === 'erp' ? '로그아웃한 뒤 다시 로그인해 주세요.' : '포털에서 다시 로그인해 주세요.')));
        } else if (code !== 403 && code !== 422) {
          // Retrying helps after a timeout, a busy model (429), a network or server error; not after a refusal.
          var retry = button('siws-ai-retry', '다시 시도');
          press(retry, function () {
            if (state.busy || generation !== state.generation) return;
            var user = pending.previousElementSibling;
            pending.remove();
            if (user && user.classList.contains('siws-ai-msg--user')) user.remove();
            request(message);
          });
          pending.appendChild(document.createElement('br'));
          pending.appendChild(retry);
        }
        if (code === 422 && !input.value) input.value = message;   // too long or malformed: hand the text back to edit
        reveal(pending);
      })
      .then(function () {
        clearTimeout(timer);
        clearInterval(ticker);
        if (generation !== state.generation) return;
        setBusy(false);
        onInput();
        if (state.open && !coarsePointer()) input.focus();   // phones: do not pop the keyboard over the answer
      });
  }

  function errorText(status, body) {
    var detail = body && body.detail;
    if (typeof detail === 'string' && detail) return detail;
    if (Array.isArray(detail) && detail.length) {
      var loc = detail[0] && Array.isArray(detail[0].loc) ? detail[0].loc : [];
      if (loc[loc.length - 1] === 'message') return '질문은 ' + MESSAGE_LIMIT + '자까지 입력할 수 있습니다.';
      return '요청 형식이 맞지 않습니다. "새 대화"로 다시 시도해 주세요.';
    }
    if (status === 401) return '로그인이 만료되었습니다.';
    if (status === 403) return '이 내용을 조회할 권한이 없습니다.';
    if (status === 429) return '다른 질문에 답변하는 중입니다. 잠시 후 다시 시도해 주세요.';
    if (status >= 500) return '도우미 서버 오류입니다 (' + status + '). 잠시 후 다시 시도해 주세요.';
    return '요청을 처리하지 못했습니다 (' + status + ').';
  }

  function reset() {
    state.generation++;
    state.history = [];
    if (log) renderWelcome();
    if (send) setBusy(false);
    setGuide('idle');
  }

  // ------------------------------------------------------------------ twin: scene bridge and camera moves

  // Explicit move requests only: a move verb, and no question about plans or status unless the verb is unmistakable.
  var MOVE_VERB = /(이동|옮겨|가\s*줘|가\s*주세요|가\s*자|보여\s*줘|보여\s*주세요|보여\s*줄래|줌\s*인|확대|클로즈업|비춰|비추어|포커스|찾아\s*가|데려\s*가)/;
  var STRONG_MOVE = /(이동|옮겨|가\s*줘|가\s*주세요|줌\s*인|확대|클로즈업|비춰|비추어|포커스|찾아\s*가|데려\s*가)/;
  var QUESTION_WORD = /(계획|일정|예정|실적|합격|현황|상태|몇|언제|재생|배치|목록|알려|요약|정보|어디|있어|됐어|\?)/;
  var ID_IN_TEXT = /SN\d{3,8}-[A-Z0-9][A-Z0-9_-]*|\b(?:LC|JC)-[A-Z0-9-]{2,32}\b|SN\d{3,8}/i;

  /** The name/ID to move to for an explicit move request, '' when the target is missing, null when not a move. */
  function moveTarget(text) {
    if (!MOVE_VERB.test(text) || (QUESTION_WORD.test(text) && !STRONG_MOVE.test(text))) return null;
    var id = text.match(ID_IN_TEXT);
    if (id) return id[0].toUpperCase();
    var head = text.split(MOVE_VERB)[0].replace(/(카메라|화면|시점)\s*(를|을|로|으로)?/g, ' ');
    for (var i = 0; i < 4; i++) {
      head = head.replace(/\s+$/, '').replace(/(으로|로|에게|에서|에|을|를|좀|쪽|까지|위치|근처|가까이|한번|한 번)$/, '');
    }
    return head.replace(/^(지금|바로|저기|여기)\s+/, '').trim().slice(0, 80);
  }

  var scene = window.SiwsTwinScene || (window.SiwsTwinScene = { queue: [] });
  var sceneSeq = 0, sceneWaiting = {};
  if (twin) {
    scene.onReply = function (json) {
      var reply;
      try { reply = JSON.parse(json); } catch (e) { return; }
      var waiter = reply && sceneWaiting[reply.id];
      if (waiter) waiter(reply);
    };
    scene.onReady = function () { if (state.open) refreshReplay(); };
  }

  // One request to the scene; onReply may be called more than once (open: moving, then arrived/failed) until done().
  function sceneCall(request, onReply, timeoutMs) {
    if (!scene.ready) { onReply({ state: 'notready' }); return; }
    var id = ++sceneSeq;
    var timer = 0;
    function done() { clearTimeout(timer); delete sceneWaiting[id]; }
    function arm(ms) { clearTimeout(timer); timer = setTimeout(function () { done(); onReply({ state: 'timeout' }, done); }, ms); }
    sceneWaiting[id] = function (reply) { onReply(reply, done, arm); };
    arm(timeoutMs || 4000);
    request.id = id;
    if (scene.queue.length > 8) scene.queue.splice(0, scene.queue.length - 8);
    scene.queue.push(JSON.stringify(request));
  }

  function refreshReplay() {
    if (!twin || !replayLine) return;
    sceneCall({ op: 'state' }, function (reply, done) {
      if (done) done();
      buddyObserve(reply);
      if (!reply || reply.state !== 'ok') {
        replayLine.textContent = reply && reply.state === 'notready' ? '이 화면 재생: 장면 준비 중' : '이 화면 재생: 확인할 수 없음';
        return;
      }
      var when = reply.date + (reply.playing ? ' · 재생 중' : ' · 일시정지');
      replayLine.textContent = reply.synced ? '이 화면: 공용 계획 재생을 따르는 중 (' + when + ')'
        : '이 화면 재생(이 브라우저): ' + (reply.mode === 'hull' && reply.hull ? reply.hull + ' 탑재 · ' : '야드 일정 · ') + when;
    }, 2500);
  }

  // Korean particle after a name: 을/를, 이/가, (으)로; names ending in a digit or letter get the safe double form.
  function josa(word, kind) {
    var code = word.charCodeAt(word.length - 1) - 0xac00;
    if (code < 0 || code > 11171) return kind === 'ro' ? '(으)로' : kind === 'eul' ? '을(를)' : '이(가)';
    var jong = code % 28;
    if (kind === 'ro') return jong === 0 || jong === 8 ? '로' : '으로';
    if (kind === 'eul') return jong ? '을' : '를';
    return jong ? '이' : '가';
  }

  function compact(value) { return String(value || '').replace(/[\s\-_·]/g, '').toLowerCase(); }

  function sceneCard(bubble, kind, text, note) {
    bubble.className = 'siws-ai-msg siws-ai-msg--assistant siws-ai-scene siws-ai-scene--' + kind;
    var line = bubble.querySelector('.siws-ai-scene-line');
    if (!line) {
      line = el('div', 'siws-ai-scene-line');
      line.appendChild(el('i'));
      line.appendChild(el('span'));
      bubble.insertBefore(line, bubble.firstChild);
    }
    line.lastChild.textContent = text;
    var small = bubble.querySelector('.siws-ai-scene > small');
    if (note) {
      if (!small) { small = el('small'); bubble.insertBefore(small, line.nextSibling); }
      small.textContent = note;
    } else if (small) small.remove();
    reveal(bubble);
  }

  function moveRequest(message, target) {
    var generation = state.generation;
    if (message) addMessage('user', message);   // null: a move button the user pressed
    var bubble = addMessage('assistant', '');
    if (!target) {
      sceneCard(bubble, 'failed', '어디로 이동할지 알려 주세요.', '예: "J안벽으로 이동해줘", "SN2051-B101 블록 보여줘", "골리앗 크레인에 줌인해줘"');
      setGuide('fail', '이동할 시설·크레인·블록 이름이나 ID를 함께 말씀해 주세요.');
      return;
    }
    setBusy(true);
    sceneCard(bubble, 'moving', '장면에서 ‘' + target + '’' + josa(target, 'eul') + ' 찾는 중…');
    setGuide('search', '장면에서 ‘' + target + '’' + josa(target, 'eul') + ' 찾고 있어요.');
    sceneCall({ op: 'find', query: target }, function (reply, done) {
      if (done) done();
      if (generation !== state.generation) return;
      setBusy(false);
      if (!reply || reply.state !== 'found') {
        var why = !reply || reply.state === 'none' ? '‘' + target + '’' + josa(target, 'eul') + ' 지금 장면에서 찾지 못했습니다.'
          : reply.state === 'notready' ? '야드 장면이 아직 준비되지 않았습니다. 장면이 뜬 뒤 다시 요청해 주세요.'
          : '장면이 응답하지 않습니다. 잠시 후 다시 요청해 주세요.';
        sceneCard(bubble, 'failed', why, reply && reply.state === 'none' ? '명칭이나 ID 일부로 다시 말해 보세요. 왼쪽 통합검색에서도 찾을 수 있습니다.' : reply && reply.reason);
        setGuide('fail', why);
        buddyNote(why);
        return;
      }
      var results = reply.results || [];
      var exact = results.filter(function (r) { return compact(r.title) === compact(target) || compact(r.id) === compact(target); });
      var only = results.length === 1 ? results[0] : exact.length === 1 ? exact[0] : null;
      if (only) {
        if (only.available) openCandidate(bubble, target, only, generation);
        else {
          sceneCard(bubble, 'failed', '‘' + (only.title || only.id) + '’' + josa(only.title || only.id, 'eul') + ' 지금 보여드릴 수 없습니다.', only.reason);
          setGuide('fail', '지금 화면에는 없는 대상이에요. 재생 일자는 그대로 둘게요.');
          buddyNote('‘' + (only.title || only.id) + '’' + josa(only.title || only.id, 'eul') + ' 지금 화면에서 보여드릴 수 없어요. ' + (only.reason || ''));
        }
        return;
      }
      renderChoices(bubble, target, exact.length > 1 ? exact : results, generation);
    }, 4000);
  }

  function renderChoices(bubble, target, results, generation) {
    sceneCard(bubble, 'choose', '‘' + target + '’ 후보가 ' + results.length + '개 있습니다. 이동할 대상을 고르세요.');
    setGuide('choose');
    if (!state.open) buddySay('‘' + target + '’ 후보가 ' + results.length + '개예요. 어느 곳으로 갈까요?', [{ label: '고르기', run: function () { open(); } }], true);
    var list = el('div', 'siws-ai-choices');
    results.forEach(function (candidate) {
      var item = button('siws-ai-choice');
      item.appendChild(el('span', null, candidate.title || candidate.id));
      item.appendChild(el('small', null, [candidate.kind, candidate.id !== candidate.title ? candidate.id : '', candidate.available ? '' : '화면에 없음']
        .filter(Boolean).join(' · ')));
      if (!candidate.available) item.setAttribute('aria-disabled', 'true');
      press(item, function () {
        if (generation !== state.generation || state.busy) return;
        if (!candidate.available) {
          sceneCard(bubble, 'choose', '‘' + (candidate.title || candidate.id) + '’' + josa(candidate.title || candidate.id, 'eul') + ' 지금 보여드릴 수 없습니다.', candidate.reason);
          setGuide('fail', '지금 화면에는 없는 대상이에요. 다른 후보를 골라 주세요.');
          return;
        }
        Array.prototype.forEach.call(list.children, function (other) { other.removeAttribute('aria-current'); });
        item.setAttribute('aria-current', 'true');
        openCandidate(bubble, target, candidate, generation);   // a move the user pressed
      });
      list.appendChild(item);
    });
    bubble.appendChild(list);
    reveal(bubble);
  }

  // The scene's last candidate list may have changed (another search, replay moved on): look the target up again and
  // open the same object by its category and ID.
  function openCandidate(bubble, target, candidate, generation) {
    var name = candidate.title || candidate.id;
    setBusy(true);
    sceneCard(bubble, bubble.querySelector('.siws-ai-choices') ? 'choose' : 'moving', '‘' + name + '’' + josa(name, 'ro') + ' 카메라를 옮기는 중…');
    setGuide('move', '‘' + name + '’' + josa(name, 'ro') + ' 카메라를 옮기고 있어요.');
    sceneCall({ op: 'find', query: candidate.id || target }, function (found, done) {
      if (done) done();
      var match = found && found.results ? found.results.filter(function (r) { return r.id === candidate.id && r.category === candidate.category; })[0] : null;
      if (generation !== state.generation) return;
      if (!match) { finishMove(bubble, false, name, found && found.state === 'notready' ? '야드 장면이 아직 준비되지 않았습니다.' : '대상을 다시 찾지 못했습니다. 재생이 진행되면서 사라졌을 수 있습니다.'); return; }
      if (!match.available) { finishMove(bubble, false, name, match.reason); return; }
      if (fullScreen()) closePanel(true);   // phones: the panel covers the scene, so step aside while the camera moves
      sceneCall({ op: 'open', pick: match.pick }, function (reply, finish, arm) {
        if (generation !== state.generation) { if (finish) finish(); return; }
        if (reply.state === 'moving') { if (arm) arm(9000); return; }
        if (finish) finish();
        finishMove(bubble, reply.state === 'arrived', name, reply.state === 'timeout' ? '카메라 이동이 확인되지 않았습니다.' : reply.reason);
      }, 4000);
    }, 4000);
  }

  // ------------------------------------------------------------------ twin: the companion guide

  var buddy = null, buddyBubble = null, buddyText = null, buddyActions = null;
  var buddyState = {
    lastSpoke: 0, lastInteract: 0, hideAt: 0, hover: false, tips: 0, tipIndex: 0,
    greeted: false, last: null, pending: null
  };
  var BUDDY_TIPS = [
    { text: '‘J안벽으로 이동해줘’처럼 말씀하시면 카메라를 그곳으로 옮겨 드려요.', try: 'J안벽으로 이동해줘' },
    { text: '이번 주 탑재 계획이 궁금하세요? 계획과 확정 실적을 나눠서 알려드려요.', ask: '이번 주 탑재 계획과 합격 실적 알려줘' },
    { text: '골리앗 크레인을 가까이 보고 싶으면 말씀만 하세요.', try: '골리앗 크레인에 줌인해줘' },
    { text: '이 화면 재생과 공용 계획 재생은 따로 움직여요. 공용 재생 상황도 물어볼 수 있어요.', ask: '공용 트윈 재생은 지금 몇 시 어떤 작업 중이야?' },
    { text: '오늘 도크와 안벽이 어떻게 배정됐는지 ERP에서 찾아 드릴게요.', ask: '오늘 도크 예약과 안벽 선석 배정 알려줘' }
  ];

  var BUDDY_TIPS_ERP = [
    { text: '이번 주 블록 탑재 계획과 합격 실적을 한 번에 정리해 드릴까요?', ask: '이번 주 탑재 계획과 합격 실적 알려줘' },
    { text: '오늘 도크와 안벽이 어떻게 배정됐는지 바로 찾아 드려요.', ask: '오늘 도크 예약과 안벽 선석 배정 알려줘' },
    { text: '지연 위험이 있는 호선이 궁금하면 말씀만 하세요.', ask: '지금 리스크가 높은 호선과 이유 알려줘' },
    { text: '크레인 작업 현황도 계획 모의 기준으로 알려드릴 수 있어요.', ask: '오늘 크레인 작업 현황 알려줘' },
    { text: '블록 번호를 말씀하시면 지금 위치와 탑재 상태를 찾아 드려요.', open: true }
  ];

  function reducedMotion() {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }

  function buddyQuiet() {
    try { return localStorage.getItem('siws-guide-quiet') === '1'; } catch (e) { return false; }
  }

  function setBuddyQuiet(quiet) {
    try { quiet ? localStorage.setItem('siws-guide-quiet', '1') : localStorage.removeItem('siws-guide-quiet'); } catch (e) { /* per-viewer only */ }
    if (quiet) buddyHush();
    else buddySay('다시 말을 걸게요. 언제든 저를 누르면 대화를 열 수 있어요.', null, true);
  }

  function buildBuddy() {
    buddy = el('div', 'siws-ai-buddy');
    var me = button('siws-ai-buddy-me');
    me.innerHTML = guideSvg('12 8 76 160');   // static markup only: the whole figure
    me.setAttribute('aria-label', twin ? 'SIWS 야드 안내원: 눌러서 대화 열기' : 'SIWS 도우미: 눌러서 대화 열기');
    me.title = twin ? '야드 안내원 (눌러서 대화)' : 'SIWS 도우미 (눌러서 대화)';
    press(me, function () { buddyHush(); open(); });
    buddyBubble = el('div', 'siws-ai-bubble');
    buddyBubble.hidden = true;
    buddyText = el('div');
    buddyActions = el('div', 'siws-ai-bubble-actions');
    var x = button('siws-ai-bubble-x', '×');
    x.setAttribute('aria-label', '말풍선 닫기');
    press(x, buddyHush);
    buddyBubble.appendChild(buddyText);
    buddyBubble.appendChild(buddyActions);
    buddyBubble.appendChild(x);
    buddyBubble.addEventListener('pointerenter', function () { buddyState.hover = true; });
    buddyBubble.addEventListener('pointerleave', function () { buddyState.hover = false; });
    buddy.appendChild(me);
    buddy.appendChild(buddyBubble);
    buddy.setAttribute('data-guide', 'idle');
    root.appendChild(buddy);
  }

  // A line in the bubble. reaction: the answer to something the user did (shown even when quiet, right away).
  function buddySay(text, actions, reaction) {
    if (!buddy || (!reaction && buddyQuiet())) return false;
    buddyText.textContent = text;
    buddyActions.textContent = '';
    (actions || []).concat(reaction ? [] : [{ label: '그만 말하기', quiet: true, run: function () { setBuddyQuiet(true); } }]).forEach(function (action) {
      var item = button(action.quiet ? 'siws-ai-bubble-quiet' : null, action.label);
      press(item, function () { buddyHush(); action.run(); });
      buddyActions.appendChild(item);
    });
    buddyBubble.hidden = false;
    act(buddy, 'siws-ai-talk', 1500);
    var mood = buddy.getAttribute('data-guide');
    if (mood === 'arrived') act(buddy, 'siws-ai-hop', 1000);
    // next frame: fade in (the hidden attribute removes it from layout first)
    requestAnimationFrame(function () { buddyBubble.classList.add('siws-ai-bubble--on'); });
    buddyState.lastSpoke = Date.now();
    buddyState.hideAt = Date.now() + (actions && actions.length ? 11000 : 7500);
    return true;
  }

  function buddyHush() {
    if (!buddyBubble) return;
    buddyBubble.classList.remove('siws-ai-bubble--on');
    buddyBubble.hidden = true;
    buddyState.hideAt = 0;
    var mood = buddy.getAttribute('data-guide');
    if (mood === 'arrived' || mood === 'fail') buddy.setAttribute('data-guide', 'idle');
  }

  // Scene state (every 4 s): note what changed, to be said when the user is not busy.
  function buddyObserve(reply) {
    if (!buddy) return;
    if (!reply || reply.state !== 'ok') return;
    var last = buddyState.last;
    buddyState.last = reply;
    if (!buddyState.greeted) {
      buddyState.greeted = true;
      buddyState.pending = { wave: true, text: '안녕하세요, 야드 안내원이에요! 저를 누르면 카메라 이동이나 ERP 계획 조회를 도와드려요.' };
      return;
    }
    if (!last) return;
    if (reply.lift && reply.lift !== last.lift) {
      var block = reply.lift;
      buddyState.pending = {
        lift: block,
        text: '골리앗 크레인이 ' + block + ' 블록을 ' + (reply.liftHooked ? '들어 올리고' : '인양하러 가고') + ' 있어요' + (reply.liftDock ? ' (' + reply.liftDock + ')' : '') + '.',
        actions: [{ label: '보러 가기', run: function () { liftRequest(block); } }]
      };
    } else if (reply.synced && !last.synced) {
      buddyState.pending = { text: '지금은 이 화면이 공용 계획 재생을 따라가고 있어요.' };
    } else if (reply.mode === 'hull' && reply.hull && reply.hull !== last.hull) {
      buddyState.pending = { text: reply.hull + ' 탑재 재생을 보고 계시네요. 블록 번호를 말씀하시면 그 블록으로 안내할게요.' };
    } else if (last.playing && !reply.playing) {
      buddyState.pending = { text: '재생을 멈추셨네요. 궁금한 곳 이름을 말씀하시면 바로 보여드릴게요.', actions: [{ label: '말 걸기', run: function () { open(); } }] };
    }
  }

  // Once a second: hide an expired bubble; when the user has been idle a while, say what is pending or a tip.
  function buddyTick() {
    if (!buddy) return;
    var loading = document.getElementById('loading');
    var ready = !loading || loading.classList.contains('done') || loading.classList.contains('failed');
    buddy.hidden = !ready;   // not over the loading screen
    buddyPad(ready && available() && !state.open);
    if (!ready || !available() || state.open || document.hidden) return;
    var now = Date.now();
    if (!twin && !buddyState.greeted) {
      // No scene state here: greet once the assistant is available, once per tab (not again on every page).
      buddyState.greeted = true;
      var greeted = false;
      try { greeted = sessionStorage.getItem('siws-guide-greeted') === '1'; sessionStorage.setItem('siws-guide-greeted', '1'); } catch (e) { /* per-tab only */ }
      if (greeted) buddyState.lastSpoke = Date.now();   // tips come after the usual quiet time on this page
      else buddyState.pending = { wave: true, text: context === 'erp'
        ? '안녕하세요, ERP 도우미예요! 저를 누르면 호선 진행, 블록 위치·탑재, 도크·안벽 계획을 찾아 드려요.'
        : '안녕하세요, SIWS 도우미예요! 저를 누르면 호선 진행, 블록 위치·탑재, 도크·안벽 계획을 ERP에서 찾아 드려요.' };
    }
    if (buddyState.hideAt && now > buddyState.hideAt && !buddyState.hover && !buddy.contains(document.activeElement)) buddyHush();
    var talking = !buddyBubble.hidden;
    var calm = now - buddyState.lastInteract > 10000;   // the user is not working the scene
    if (talking || !calm || !buddyState.greeted) return;   // the greeting (first scene state) comes first
    var since = now - buddyState.lastSpoke;
    var pause = !buddyState.lastSpoke ? 0 : buddyState.pending && buddyState.pending.lift ? 20000 : 45000;   // a live lift is worth saying sooner
    if (buddyState.pending && since > pause) {
      var line = buddyState.pending;
      buddyState.pending = null;
      if (line.lift && (!buddyState.last || buddyState.last.lift !== line.lift)) return;   // that lift is over: stay quiet
      if (buddySay(line.text, line.actions) && line.wave) act(buddy, 'siws-ai-wave', 2200);
      return;
    }
    if (since > 120000 && buddyState.tips < 6) {
      var tips = twin ? BUDDY_TIPS : BUDDY_TIPS_ERP;
      var tip = tips[buddyState.tipIndex++ % tips.length];
      buddyState.tips++;
      buddySay(tip.text, [tip.try ? { label: '해 보기', run: function () { open(); ask(tip.try); } }
        : tip.open ? { label: '말 걸기', run: function () { open(); } }
        : { label: '물어보기', run: function () { open(); ask(tip.ask); } }]);
      return;
    }
  }

  // ERP: the page keeps room under its content so the standing guide does not cover the last rows. Portal pages are
  // full-window layouts (map, control room): no padding there.
  function buddyPad(on) {
    if (context !== 'erp') return;
    document.documentElement.classList.toggle('siws-ai-pad-buddy', !!on);
  }

  function buddyNote(text) {
    if (!state.open) buddySay(text, [{ label: '대화 열기', run: function () { open(); } }], true);
  }

  // The companion's "보러 가기": frame the lift it mentioned (pressed by the user; the scene picks the current lift).
  function liftRequest(block) {
    if (state.busy) return;
    var generation = state.generation;
    var bubble = addMessage('assistant', '');
    setBusy(true);
    sceneCard(bubble, 'moving', block + ' 인양 현장으로 카메라를 옮기는 중…');
    setGuide('move', block + ' 인양 현장으로 가고 있어요.');
    sceneCall({ op: 'lift', query: block }, function (reply, finish, arm) {
      if (generation !== state.generation) { if (finish) finish(); return; }
      if (reply.state === 'moving') { if (arm) arm(9000); return; }
      if (finish) finish();
      finishMove(bubble, reply.state === 'arrived', (reply.title || block) + ' 인양 현장',
        reply.state === 'timeout' ? '카메라 이동이 확인되지 않았습니다.' : reply.state === 'notready' ? '야드 장면이 아직 준비되지 않았습니다.' : reply.reason, true);
    }, 4000);
  }

  function finishMove(bubble, arrived, name, reason, noDetail) {
    setBusy(false);
    if (arrived) {
      sceneCard(bubble, 'arrived', '‘' + name + '’에 도착했습니다.' + (noDetail ? '' : ' 하이라이트와 상세 정보를 열었습니다.'), '카메라만 옮겼습니다. 재생 일자와 재생 상태는 그대로입니다.');
      setGuide('arrived', '‘' + name + '’에 도착했어요.' + (noDetail ? '' : ' 하이라이트와 상세 정보를 확인해 보세요.'));
      if (!state.open) buddySay('‘' + name + '’에 도착했어요.' + (noDetail ? '' : ' 상세 정보를 열어 두었어요.'),
        [{ label: '대화 열기', run: function () { open(); } }], true);
    } else {
      sceneCard(bubble, 'failed', '‘' + name + '’' + josa(name, 'ro') + ' 이동하지 못했습니다.', reason || '');
      setGuide('fail', '이동하지 못했어요. ' + (reason || ''));
      if (!state.open) buddySay('‘' + name + '’' + josa(name, 'ro') + ' 이동하지 못했어요. 저를 누르면 이유를 볼 수 있어요.', null, true);
    }
  }

  // ------------------------------------------------------------------ console: guided flows the user steers with buttons
  // Each flow asks one thing at a time with option buttons; a pick runs a fixed read-only lookup (/assistant/chat with
  // `run`, no model) or a camera move the user pressed. Results come back as display blocks (KPI tiles, bars, a Gantt
  // chart, tables) drawn below with DOM and inline SVG; all text goes in with textContent.

  function icon(paths) {
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths + '</svg>';
  }

  var ICONS = {
    assets: icon('<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12v9M12 12L4 7.5"/>'),
    plans: icon('<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M8 3v4M16 3v4M4 10h16M8 14h4M8 17h7"/>'),
    brief: icon('<path d="M4 20V10M10 20V5M16 20v-7M21 20H3"/>'),
    ask: icon('<path d="M5 18l-1 3 4-2h9a3 3 0 0 0 3-3V7a3 3 0 0 0-3-3H7a3 3 0 0 0-3 3v9a3 3 0 0 0 1 2z"/><path d="M8 10h8M8 14h5"/>'),
    Hull: icon('<path d="M3 15l2 4h14l2-4z"/><path d="M6 15V10h9l3 5M9 10V6h3v4"/>'),
    Crane: icon('<path d="M6 21V4M6 4l13 2.5M6 8l4-4M16 6v7"/><path d="M14 13h4v2.5h-4zM3 21h6"/>'),
    Facility: icon('<path d="M3 20h18M5 20V9l7-4 7 4v11M9 20v-6h6v6"/>'),
    Vehicle: icon('<path d="M3 16V8h11v8M14 11h4l3 3v2h-7"/><circle cx="7" cy="18" r="2"/><circle cx="17" cy="18" r="2"/>'),
    Block: icon('<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12v9M12 12L4 7.5"/>'),
    erection: icon('<path d="M3 20h18M5 20v-5h6v5M13 20V9h6v11M8 15v-5h7"/>'),
    occupancy: icon('<path d="M4 6h9M8 12h11M5 18h8" stroke-width="3"/>'),
    hulls: icon('<path d="M3 12h4l2-5 4 10 2-5h6"/>'),
    cranes: icon('<path d="M6 21V4M6 4l13 2.5M6 8l4-4M16 6v7"/><path d="M14 13h4v2.5h-4zM3 21h6"/>'),
    replay: icon('<circle cx="12" cy="12" r="9"/><path d="M10 8.5v7l6-3.5z"/>')
  };

  var TABS = [
    { key: 'features', label: '기능 찾기', note: 'SIWS 화면과 ERP 메뉴 바로가기' },
    { key: 'assets', label: '야드 자산', note: '호선·크레인·도크·장비를 골라 바로 이동', twinOnly: true },
    { key: 'plans', label: '계획 데스크', note: '탑재·점유·크레인 계획을 차트로' },
    { key: 'brief', label: '현황 브리핑', note: '오늘의 리스크와 점유를 한눈에' },
    { key: 'ask', label: '자유 질문', note: '문장으로 묻고 근거 데이터와 함께 답변' }
  ];
  var ASSET_KINDS = [
    { key: 'Hull', label: '선박·호선', note: '건조 중인 호선과 대일정', unit: '척' },
    { key: 'Crane', label: '크레인', note: '골리앗·지브·갠트리', unit: '대' },
    { key: 'Facility', label: '도크·안벽·시설', note: '점유 일정과 위치', unit: '곳' },
    { key: 'Vehicle', label: '운반 장비', note: '트랜스포터·지게차', unit: '대' },
    { key: 'Block', label: '블록', note: '블록 번호로 찾기', unit: '개' }
  ];
  var PLAN_KINDS = [
    { key: 'erection', label: '블록 탑재 계획', note: '기준·전망일과 검사 실적' },
    { key: 'occupancy', label: '도크·안벽 점유', note: '예약·선석 배정 일정' },
    { key: 'hulls', label: '호선 대일정·리스크', note: '전 호선 진척과 위험' },
    { key: 'cranes', label: '크레인 작업 현황', note: '지브 크레인 계획 모의' },
    { key: 'replay', label: '공용 계획 재생', note: '서버 시뮬레이션 시각·작업' }
  ];
  var ASK_EXAMPLES = twin
    ? ['J안벽으로 이동해줘', '골리앗 크레인에 줌인해줘', '이번 주 탑재 계획과 합격 실적 알려줘', '지연 위험이 있는 호선과 진행 상황 알려줘']
    : ['지연 위험이 있는 호선과 진행 상황 알려줘', '이번 주 탑재 계획과 합격 실적 알려줘', '오늘 도크 예약과 안벽 선석 배정 알려줘'];
  var IDENT = /^[A-Za-z0-9_-]{1,48}$/;
  var RISK_TONE = { '위험': 'bad', '주의': 'warn', '정상': 'ok' };
  var tabBar = null;

  function buildTabs() {
    tabBar = el('div', 'siws-ai-tabs');
    tabBar.setAttribute('role', 'toolbar');
    tabBar.setAttribute('aria-label', '도우미 기능');
    TABS.forEach(function (tab) {
      if (tab.twinOnly && !twin) return;
      var item = button('siws-ai-tab');
      item.innerHTML = ICONS[tab.key] || ICONS.Facility;   // static markup only
      item.appendChild(el('span', null, tab.label));
      item.title = tab.note;
      item.setAttribute('data-tab', tab.key);
      press(item, function () { startFlow(tab.key); });
      tabBar.appendChild(item);
    });
    return tabBar;
  }

  function markTab(key) {
    if (!tabBar) return;
    Array.prototype.forEach.call(tabBar.children, function (item) {
      item.setAttribute('aria-current', item.getAttribute('data-tab') === key ? 'true' : 'false');
    });
  }

  function startFlow(key) {
    if (!available()) return;
    markTab(key);
    if (key === 'features') showFeatures(FEATURES);
    else if (key === 'assets' && twin) flowAssets();
    else if (key === 'plans') flowPlans();
    else if (key === 'brief') flowBrief();
    else flowAsk();
  }

  // The console home: one card per flow (twin welcome).
  function homeCards() {
    var grid = el('div', 'siws-ai-options siws-ai-options--home');
    TABS.forEach(function (tab) {
      if (tab.twinOnly && !twin) return;
      grid.appendChild(optionButton({ label: tab.label, note: tab.note, icon: ICONS[tab.key] || ICONS.Facility }, function () { startFlow(tab.key); }));
    });
    return grid;
  }

  // An assistant step: a short question and its note; options() adds the buttons.
  function stepCard(title, note) {
    var bubble = addMessage('assistant', '');
    bubble.className = 'siws-ai-msg siws-ai-msg--assistant siws-ai-step';
    bubble.appendChild(el('b', 'siws-ai-step-title', title));
    if (note) bubble.appendChild(el('span', 'siws-ai-step-note', note));
    reveal(bubble);
    return bubble;
  }

  function optionButton(item, run) {
    var node = button('siws-ai-option');
    if (item.icon) {
      var mark = el('span', 'siws-ai-option-icon');
      mark.innerHTML = item.icon;   // static markup only (ICONS)
      node.appendChild(mark);
    }
    var body = el('span', 'siws-ai-option-body');
    body.appendChild(el('span', 'siws-ai-option-label', item.label));
    if (item.note) body.appendChild(el('small', null, item.note));
    node.appendChild(body);
    if (item.badge) {
      var badge = el('em', 'siws-ai-option-badge', item.badge);
      if (item.tone) badge.setAttribute('data-tone', item.tone);
      node.appendChild(badge);
    }
    if (item.muted) node.setAttribute('data-muted', 'true');
    node.title = [item.label, item.note].filter(Boolean).join(' · ');
    press(node, run);
    return node;
  }

  // Option buttons in a step. A one-time choice locks the step (the pick stays marked); `repeat` lists (assets,
  // examples) stay pressable and mark the last pick.
  function options(bubble, items, onPick, className, repeat) {
    var list = el('div', className || 'siws-ai-options');
    items.forEach(function (item) {
      var node = optionButton(item, function () {
        if (list.getAttribute('data-locked') === 'true') return;
        if (!repeat) {
          list.setAttribute('data-locked', 'true');
          Array.prototype.forEach.call(list.children, function (other) { if (other !== node) other.disabled = true; });
        }
        Array.prototype.forEach.call(list.children, function (other) { other.removeAttribute('aria-pressed'); });
        node.setAttribute('aria-pressed', 'true');
        onPick(item);
      });
      list.appendChild(node);
    });
    bubble.appendChild(list);
    reveal(bubble);
    return list;
  }

  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function isoDay(d) { return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }
  function addDays(d, n) { var copy = new Date(d.getTime()); copy.setDate(copy.getDate() + n); return copy; }
  function clockNow() { var d = new Date(); return pad(d.getHours()) + ':' + pad(d.getMinutes()); }

  // ---- 야드 자산: category → the scene's list → camera move + the ERP card for that object

  function flowAssets() {
    var step = stepCard('어떤 야드 자산을 볼까요?', '고르면 장면에 있는 목록을 보여 드려요. 항목을 누르면 카메라가 이동하고 ERP 현황을 함께 띄웁니다.');
    options(step, ASSET_KINDS.map(function (kind) { return { label: kind.label, note: kind.note, icon: ICONS[kind.key], value: kind }; }),
      function (item) {
        addMessage('user', item.label);
        if (item.value.key === 'Block') blockFinder();
        else assetList(item.value);
      }, 'siws-ai-options siws-ai-options--grid');
  }

  function assetList(kind) {
    var generation = state.generation;
    var step = stepCard(kind.label + ' 목록을 장면에서 가져오는 중…');
    sceneCall({ op: 'list', query: kind.key }, function (reply, done) {
      if (done) done();
      if (generation !== state.generation) return;
      var results = reply && reply.state === 'found' && Array.isArray(reply.results) ? reply.results : [];
      var title = step.querySelector('.siws-ai-step-title');
      if (!results.length) {
        title.textContent = reply && reply.state === 'notready' ? '야드 장면이 아직 준비되지 않았어요.'
          : reply && reply.state === 'timeout' ? '장면이 응답하지 않아요.' : '장면에 ' + kind.label + ' 항목이 없어요.';
        step.appendChild(el('span', 'siws-ai-step-note', '잠시 후 위의 ‘야드 자산’을 다시 눌러 주세요.'));
        return;
      }
      var visible = results.filter(function (r) { return r.available; }).length;
      title.textContent = kind.label + ' ' + results.length + kind.unit;
      step.appendChild(el('span', 'siws-ai-step-note', '화면에 보이는 ' + visible + kind.unit + ' · 누르면 카메라가 이동하고 ERP 현황을 띄워요'));

      var filter = { kind: '', text: '' }, list = null;
      function apply() {
        Array.prototype.forEach.call(list.children, function (node, i) {
          var r = results[i];
          var hay = [r.title, r.id, r.kind, r.subtitle].join(' ').toLowerCase();
          node.hidden = !!(filter.kind && r.kind !== filter.kind) || !!(filter.text && hay.indexOf(filter.text) < 0);
        });
      }
      var kinds = [];
      results.forEach(function (r) { if (r.kind && kinds.indexOf(r.kind) < 0) kinds.push(r.kind); });
      if (kinds.length > 1) {
        var chips = el('div', 'siws-ai-filter');
        ['전체'].concat(kinds.slice(0, 8)).forEach(function (name, i) {
          var chip = button('siws-ai-chip', name);
          chip.setAttribute('aria-pressed', i === 0 ? 'true' : 'false');
          press(chip, function () {
            filter.kind = i === 0 ? '' : name;
            Array.prototype.forEach.call(chips.children, function (c) { c.setAttribute('aria-pressed', c === chip ? 'true' : 'false'); });
            apply();
          });
          chips.appendChild(chip);
        });
        step.appendChild(chips);
      }
      if (results.length > 8) {
        var row = el('div', 'siws-ai-inline');
        var search = el('input');
        search.type = 'search';
        search.maxLength = 40;
        search.placeholder = '이름·ID로 좁히기';
        search.setAttribute('aria-label', kind.label + ' 목록 좁히기');
        search.addEventListener('input', function () { filter.text = search.value.trim().toLowerCase(); apply(); });
        row.appendChild(search);
        step.appendChild(row);
      }
      list = options(step, results.map(function (r) {
        return { label: r.title || r.id, note: [r.kind, r.id && r.id !== r.title ? r.id : ''].filter(Boolean).join(' · '),
                 badge: r.available ? '' : '화면 밖', muted: !r.available, value: r };
      }), function (item) { pickAsset(kind, item.value); }, 'siws-ai-options siws-ai-options--list', true);
    }, 4000);
  }

  function pickAsset(kind, candidate) {
    var name = candidate.title || candidate.id;
    addMessage('user', name + ' 보기');
    var move = addMessage('assistant', '');
    if (!candidate.available) {
      sceneCard(move, 'failed', '‘' + name + '’' + josa(name, 'eul') + ' 지금 화면에서 보여드릴 수 없습니다.', candidate.reason);
    } else if (state.busy) {
      sceneCard(move, 'failed', '다른 이동이 진행 중이에요. 끝난 뒤 다시 눌러 주세요.');
    } else {
      openCandidate(move, candidate.id || name, candidate, state.generation);   // a move the user pressed
    }
    var brief = assetBrief(kind.key, candidate);
    if (brief) runTool(brief.tool, brief.args, name + ' · ' + brief.label, brief.next);
  }

  function hullNext(hull) {
    return [
      { label: '블록 탑재 계획', tool: 'erection_plan', args: { hull: hull }, title: hull + ' · 블록 탑재 계획' },
      { label: '도크·안벽 배정', tool: 'yard_occupancy', args: { hull: hull }, title: hull + ' · 도크·안벽 점유' }
    ];
  }

  // The ERP card for a picked object: what the read-only tools know about that ID.
  function assetBrief(key, candidate) {
    var id = String(candidate.id || '').toUpperCase();
    if (!IDENT.test(id)) return null;
    if (key === 'Hull' && SN_HULL.test(id)) return { tool: 'hull_status', args: { hull: id }, label: '대일정·리스크', next: hullNext(id) };
    if (key === 'Crane') return { tool: 'crane_status', args: { equipment: id }, label: '작업 현황' };
    if (key === 'Facility' && /도크|안벽|선석|피어/.test(String(candidate.kind || '') + String(candidate.title || '')))
      return { tool: 'facility_schedule', args: { facility: id }, label: '점유 일정' };
    if (key === 'Block' && SN_BLOCK.test(id)) return { tool: 'block_status', args: { block: id }, label: '위치·탑재', next: [
      { label: '5일 늦어지면?', tool: 'erection_delay_impact', args: { block: id, days: 5 }, title: id + ' · 5일 지연 시뮬레이션' }] };
    return null;
  }

  function blockFinder() {
    var step = stepCard('블록 번호를 입력하세요', '예: SN2051-B101. 일부만 넣으면 후보를 보여 드려요.');
    var form = el('form', 'siws-ai-inline');
    form.noValidate = true;
    var field = el('input');
    field.type = 'text';
    field.maxLength = 48;
    field.placeholder = 'SN2051-B101';
    field.setAttribute('aria-label', '블록 번호');
    field.setAttribute('autocapitalize', 'characters');
    var go = el('button', null, '찾기');
    go.type = 'submit';
    form.appendChild(field);
    form.appendChild(go);
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var value = field.value.trim().toUpperCase();
      if (!value || state.busy) return;
      addMessage('user', value + ' 블록 보기');
      moveRequest(null, value);   // the scene's own search: candidates or a direct move
      if (SN_BLOCK.test(value)) runTool('block_status', { block: value }, value + ' · 위치·탑재');
    });
    step.appendChild(form);
    if (!coarsePointer()) setTimeout(function () { field.focus(); }, 0);
  }

  // ---- 계획 데스크: plan → conditions → a lookup drawn as charts and tables

  function flowPlans() {
    var step = stepCard('어떤 계획을 볼까요?', '조건을 고르면 ERP에서 바로 조회해 그래프와 표로 보여 드려요. 모델 추론 없이 원본 데이터만 씁니다.');
    options(step, PLAN_KINDS.map(function (kind) { return { label: kind.label, note: kind.note, icon: ICONS[kind.key], value: kind.key }; }),
      function (item) {
        addMessage('user', item.label);
        var key = item.value;
        if (key === 'erection') {
          pickHull('어느 호선의 탑재 계획을 볼까요?', true, function (hull, hullLabel) {
            pickPeriod(hull, function (range, label) {
              var args = {};
              if (hull) args.hull = hull;
              Object.keys(range).forEach(function (k) { args[k] = range[k]; });
              runTool('erection_plan', args, hullLabel + ' · 블록 탑재 계획 · ' + label, hull ? hullNext(hull).slice(1) : null);
            });
          });
        } else if (key === 'occupancy') {
          pickDay(function (choice) {
            if (choice === 'hull') {
              pickHull('어느 호선의 도크·안벽 배정을 볼까요?', false, function (hull) {
                runTool('yard_occupancy', { hull: hull }, hull + ' · 도크·안벽 점유', [hullNext(hull)[0]]);
              });
            } else runTool('yard_occupancy', { day: choice.day }, choice.label + ' 도크·안벽 점유');
          });
        } else if (key === 'hulls') runTool('hull_status', {}, '전체 호선 · 대일정·리스크');
        else if (key === 'cranes') runTool('crane_status', {}, '레일 지브 크레인 · 작업 현황');
        else runTool('twin_replay', {}, '공용 계획 재생');
      }, 'siws-ai-options siws-ai-options--grid');
  }

  function loadHulls(then) {
    if (state.hulls && state.hullsFor === state.token) { then(state.hulls); return; }
    var token = state.token;
    fetch('/api/hull_overview?size=60', { headers: headers(false), credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) { return response.ok ? response.json() : null; })
      .catch(function () { return null; })
      .then(function (body) {
        var rows = body && Array.isArray(body.rows) ? body.rows : [];
        var hulls = rows.filter(function (r) { return r && typeof r.hull === 'string' && SN_HULL.test(r.hull); })
          .map(function (r) { return { id: r.hull.toUpperCase(), type: typeof r.vessel_type === 'string' ? r.vessel_type : '', risk: typeof r.risk === 'string' ? r.risk : '' }; });
        if (token === state.token && hulls.length) { state.hulls = hulls; state.hullsFor = token; }
        then(hulls);
      });
  }

  function pickHull(title, allowAll, then) {
    var step = stepCard(title, '호선 목록을 불러오는 중…');
    loadHulls(function (hulls) {
      var note = step.querySelector('.siws-ai-step-note');
      note.textContent = hulls.length ? 'ERP에 등록된 호선 ' + hulls.length + '척 · 리스크가 있는 호선은 표시해 두었어요'
        : '호선 목록을 읽지 못했어요(권한 또는 연결). 번호를 직접 입력해 주세요.';
      var items = (allowAll ? [{ label: '전체 호선', note: '모든 호선', value: '' }] : []).concat(hulls.slice(0, 40).map(function (h) {
        return { label: h.id, note: h.type, value: h.id, badge: h.risk && h.risk !== '정상' ? h.risk : '', tone: RISK_TONE[h.risk] };
      }));
      var list = options(step, items, function (item) { addMessage('user', item.label); then(item.value, item.label); }, 'siws-ai-options siws-ai-options--chips');
      if (!hulls.length) {
        var form = el('form', 'siws-ai-inline');
        form.noValidate = true;
        var field = el('input');
        field.type = 'text';
        field.maxLength = 12;
        field.placeholder = 'SN2051';
        field.setAttribute('aria-label', '호선 번호');
        var go = el('button', null, '선택');
        go.type = 'submit';
        form.appendChild(field);
        form.appendChild(go);
        form.addEventListener('submit', function (event) {
          event.preventDefault();
          var value = field.value.trim().toUpperCase();
          if (!SN_HULL.test(value) || list.getAttribute('data-locked') === 'true') return;
          list.setAttribute('data-locked', 'true');
          form.remove();
          addMessage('user', value);
          then(value, value);
        });
        step.appendChild(form);
      }
    });
  }

  function pickPeriod(hull, then) {
    var now = new Date();
    var monday = addDays(now, -((now.getDay() + 6) % 7));
    var items = [
      { label: '오늘', note: isoDay(now), value: { day: isoDay(now), days: 1 } },
      { label: '이번 주', note: isoDay(monday).slice(5) + ' ~ ' + isoDay(addDays(monday, 6)).slice(5), value: { day: isoDay(monday), days: 7 } },
      { label: '다음 주', note: isoDay(addDays(monday, 7)).slice(5) + ' ~ ' + isoDay(addDays(monday, 13)).slice(5), value: { day: isoDay(addDays(monday, 7)), days: 7 } },
      { label: '앞으로 2주', note: isoDay(now).slice(5) + '부터', value: { day: isoDay(now), days: 14 } }
    ];
    if (hull) items.push({ label: '전체 기간', note: '호선의 모든 계획', value: {} });
    var step = stepCard('기간을 고르세요', '탑재 계획은 전망일(forecast) 기준으로, 검사 실적은 탑재일 기준으로 찾아요.');
    options(step, items, function (item) { addMessage('user', item.label); then(item.value, item.label); }, 'siws-ai-options siws-ai-options--chips');
  }

  function pickDay(then) {
    var now = new Date();
    var step = stepCard('어느 날 기준으로 볼까요?', '그날 사용 중인 도크 예약과 선석 배정을 간트 차트로 보여 드려요.');
    options(step, [
      { label: '오늘', note: isoDay(now), value: { day: isoDay(now), label: '오늘' } },
      { label: '내일', note: isoDay(addDays(now, 1)), value: { day: isoDay(addDays(now, 1)), label: '내일' } },
      { label: '1주 뒤', note: isoDay(addDays(now, 7)), value: { day: isoDay(addDays(now, 7)), label: isoDay(addDays(now, 7)) } },
      { label: '호선별로 보기', note: '한 호선의 전체 일정', value: 'hull' }
    ], function (item) { addMessage('user', item.label); then(item.value); }, 'siws-ai-options siws-ai-options--chips');
  }

  // The navigation agent maps explicit screen requests to existing SIWS entry points.
  // A data question that does not match a screen name still goes through the usual chat.
  var FEATURES = [
    { label: '포털 홈', url: '/', aliases: ['포털', '포털홈', '홈'] },
    { label: '생산 관제', url: '/control', aliases: ['생산관제', '간트차트', '주간간트'] },
    { label: '장비 모니터링', url: '/equipment/', aliases: ['장비모니터링', '장비관제', '장비모니터'] },
    { label: '야드 셔틀', url: '/shuttle/', aliases: ['야드셔틀', '셔틀', '통근버스', '셔틀시간표', '배차시간표'] },
    { label: '조선소 디지털 트윈', url: '/twin/', aliases: ['조선소디지털트윈', '디지털트윈', '트윈', '3d야드'] },
    { label: '조선소 지도', url: '/map/', aliases: ['조선소지도', '야드지도', '시설지도'] },
    { label: '조선 공정 가이드', url: '/process-guide/', aliases: ['조선공정가이드', '공정가이드'] },
    { label: '생산관리 ERP', url: '/erp/', aliases: ['생산관리erp', 'erp'] },
    { label: 'ERP · 구매요청', route: 'purchase_requests', aliases: ['구매요청', '구매신청'] },
    { label: 'ERP · 발주', route: 'purchase_orders', aliases: ['발주', '구매발주'] },
    { label: 'ERP · 입고·검수', route: 'goods_receipts', aliases: ['입고', '자재입고', '입고검수'] },
    { label: 'ERP · 자재 출고', route: 'issues', aliases: ['출고', '자재출고'] },
    { label: 'ERP · 창고 재고', route: 'warehouse_stock', aliases: ['창고재고', '재고'] },
    { label: 'ERP · 작업지시', route: 'orders', aliases: ['작업지시', '생산작업지시'] },
    { label: 'ERP · 생산 실적·검사', route: 'production_results', aliases: ['생산실적', '실적검사', '작업실적'] },
    { label: 'ERP · 의장 작업 패키지', route: 'outfit_works', aliases: ['의장관리', '의장작업', '의장작업패키지'] },
    { label: 'ERP · 탑재 계획', route: 'erection_plans', aliases: ['탑재계획', '블록탑재계획'] },
    { label: 'ERP · 부적합(NCR)', route: 'ncrs', aliases: ['ncr', '부적합', '부적합관리'] },
    { label: 'ERP · 도크 점유 예약', route: 'dock_bookings', aliases: ['도크예약', '도크점유예약'] },
    { label: 'ERP · 선석 배정', route: 'berth_assignments', aliases: ['선석배정', '안벽배정'] }
  ];

  function findFeature(message) {
    var name = message.normalize('NFKC').toLowerCase().replace(/[\s!?.,·]/g, '')
      .replace(/^(?:기능찾기|메뉴찾기|메뉴|화면)[:：]?/, '')
      .replace(/(?:을|를|으로|로|은|는)?(?:어디에서(?:해요|해)?|어디서(?:해요|해)?|어디(?:야|있어|있나요)?|열어(?:줘|주세요)?|찾아(?:줘|주세요)?|이동(?:해줘|해주세요)?|보여(?:줘|주세요)?)$/, '')
      .replace(/(?:화면|메뉴|탭)$/, '');
    return FEATURES.find(function (feature) { return feature.aliases.includes(name); });
  }

  function showFeatures(features) {
    var single = features.length === 1;
    var step = stepCard(single ? features[0].label : '기능 찾기',
      single ? '바로가기를 눌러 해당 화면을 여세요.' : '화면을 고르거나 “입고 어디서 해?”처럼 물어보세요.');
    var direct = features.filter(function (feature) { return feature.url; });
    addSources(step, direct, '화면 바로가기', true);
    reveal(step);
    var erpFeatures = features.filter(function (feature) { return feature.route; });
    if (!erpFeatures.length) return;
    var generation = state.generation;
    fetch('/api/me', { headers: headers(false), cache: 'no-store' })
      .then(function (response) {
        if (!response.ok) throw new Error('permissions');
        return response.json();
      })
      .then(function (account) {
        if (generation !== state.generation || !step.isConnected) return;
        var allowed = Array.isArray(account.routes) ? account.routes : [];
        var links = erpFeatures.filter(function (feature) { return allowed.includes(feature.route); })
          .map(function (feature) { return { label: feature.label, url: '/erp/#open=' + feature.route }; });
        if (links.length && context === 'portal' && !single) {
          var menus = el('details', 'siws-ai-feature-menus');
          menus.appendChild(el('summary', null, 'ERP 세부 메뉴 (' + links.length + ')'));
          addSources(menus, links, null, true);
          step.appendChild(menus);
        } else if (links.length) {
          addSources(step, links, 'ERP 바로가기', true);
        } else {
          step.appendChild(el('span', 'siws-ai-step-note', single ? '이 계정에 해당 ERP 메뉴의 조회 권한이 없습니다.' : '이 계정에서 열 수 있는 ERP 메뉴가 없습니다.'));
        }
      })
      .catch(function () {
        if (generation !== state.generation || !step.isConnected) return;
        step.appendChild(el('span', 'siws-ai-step-note', 'ERP 메뉴 권한을 확인하지 못했습니다.'));
      });
  }

  // ---- 현황 브리핑 and 자유 질문

  function flowBrief() {
    var today = isoDay(new Date());
    stepCard('현황 브리핑 · ' + today, '호선 리스크, 오늘의 도크·안벽 점유, 크레인 작업을 한 번에 조회해요.');
    runTool('hull_status', {}, '호선 대일정·리스크');
    runTool('yard_occupancy', { day: today }, '오늘 도크·안벽 점유');
    runTool('crane_status', {}, '크레인 작업 현황');
  }

  function flowAsk() {
    var step = stepCard('자유롭게 물어보세요', '아래 입력창에 문장으로 쓰면 ERP를 조회해 답하고, 근거 데이터를 차트와 표로 붙여 드려요. 로컬 모델이라 30초 안팎 걸릴 수 있어요.');
    options(step, ASK_EXAMPLES.map(function (text) { return { label: text, value: text }; }), function (item) { ask(item.value); },
      'siws-ai-options siws-ai-options--chips', true);
    if (!coarsePointer()) input.focus();
  }

  // ---- a fixed lookup and its result card

  function runTool(tool, args, title, next) {
    var generation = state.generation;
    var card = addMessage('assistant', '');
    card.className = 'siws-ai-msg siws-ai-msg--assistant siws-ai-card';
    var head = el('div', 'siws-ai-card-head');
    head.appendChild(el('b', null, title));
    var tag = el('span', 'siws-ai-card-tag', 'ERP 조회 중');
    head.appendChild(tag);
    card.appendChild(head);
    var body = el('div', 'siws-ai-card-body');
    body.appendChild(el('div', 'siws-ai-skeleton'));
    card.appendChild(body);
    card.setAttribute('aria-busy', 'true');
    reveal(card);
    setGuide('think');
    function again() {
      if (generation !== state.generation) return;
      card.remove();
      runTool(tool, args, title, next);
    }
    var controller = window.AbortController ? new AbortController() : null;
    var timer = setTimeout(function () { if (controller) controller.abort(); }, 20000);
    fetch('/assistant/chat', {
      method: 'POST',
      headers: headers(true),
      credentials: 'same-origin',
      body: JSON.stringify({ message: title.slice(0, 200), history: [], context: context, run: { tool: tool, arguments: args || {} } }),
      signal: controller ? controller.signal : undefined
    })
      .then(function (response) {
        return response.json().catch(function () { return null; }).then(function (reply) {
          if (!response.ok) {
            var failure = new Error(errorText(response.status, reply));
            failure.status = response.status;
            throw failure;
          }
          if (!reply || !Array.isArray(reply.views)) throw new Error('응답 형식이 올바르지 않습니다.');
          return reply;
        });
      })
      .then(function (reply) {
        if (generation !== state.generation) return;
        body.textContent = '';
        tag.textContent = 'ERP 원본 · ' + clockNow();
        reply.views.forEach(function (shown) { renderBlocks(body, shown && shown.blocks); });
        if (reply.answer) body.appendChild(el('p', 'siws-ai-card-text', reply.answer));
        addSources(card, reply.sources);
        var actions = el('div', 'siws-ai-actions');
        (next || []).forEach(function (step) {
          var go = button('siws-ai-action', step.label);
          press(go, function () { addMessage('user', step.title || step.label); runTool(step.tool, step.args, step.title || step.label, step.next); });
          actions.appendChild(go);
        });
        var refresh = button('siws-ai-action siws-ai-action--quiet', '새로 고침');
        press(refresh, again);
        actions.appendChild(refresh);
        card.appendChild(actions);
        setGuide('answer', '‘' + title + '’ 결과예요. 표와 그래프는 ERP 원본 그대로예요.');
      })
      .catch(function (error) {
        if (generation !== state.generation) return;
        var text = error && error.name === 'AbortError' ? 'ERP 조회가 20초 안에 끝나지 않았습니다.'
          : error instanceof TypeError ? '도우미 서버에 연결할 수 없습니다. 네트워크를 확인해 주세요.'
          : (error && error.message) || '알 수 없는 오류가 발생했습니다.';
        body.textContent = '';
        tag.textContent = '조회 실패';
        tone(body.appendChild(el('div', 'siws-ai-note', text)), 'bad');
        if (!error || (error.status !== 401 && error.status !== 403 && error.status !== 422)) {
          var retry = button('siws-ai-retry', '다시 시도');
          press(retry, again);
          body.appendChild(retry);
        }
        setGuide('fail', '조회하지 못했어요. ' + text);
      })
      .then(function () {
        clearTimeout(timer);
        card.removeAttribute('aria-busy');
        if (generation !== state.generation) return;
        if (card === log.lastElementChild) reveal(card);
        // Phones close the panel while the camera moves: the guide says the card is ready, one press opens it.
        if (!state.open) buddySay('‘' + title + '’ 결과를 정리해 두었어요.', [{ label: '결과 보기', run: function () { open(); } }], true);
      });
  }

  // ------------------------------------------------------------------ display blocks (from the server's views.py)

  var SVG_NS = 'http://www.w3.org/2000/svg';

  function svgEl(tag, attrs) {
    var node = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs || {}).forEach(function (key) { node.setAttribute(key, String(attrs[key])); });
    return node;
  }

  function tone(node, value) {
    if (value && /^(ok|warn|bad|info|plan|done)$/.test(value)) node.setAttribute('data-tone', value);
    return node;
  }

  function str(value) { return value == null ? '' : String(value); }
  function clip(value, max) { return value.length > max ? value.slice(0, Math.max(1, max - 1)) + '…' : value; }

  function renderBlocks(container, blocks) {
    (Array.isArray(blocks) ? blocks : []).forEach(function (block) {
      if (!block || typeof block !== 'object') return;
      var node = block.type === 'kpis' ? kpiBlock(block) : block.type === 'bars' ? barBlock(block)
        : block.type === 'gantt' ? ganttBlock(block) : block.type === 'table' ? tableBlock(block)
        : block.type === 'note' ? tone(el('div', 'siws-ai-note', str(block.text)), block.tone) : null;
      if (node) container.appendChild(node);
    });
  }

  function titled(block, node) {
    var wrap = el('div', 'siws-ai-block');
    if (block.title) wrap.appendChild(el('span', 'siws-ai-block-title', str(block.title)));
    wrap.appendChild(node);
    return wrap;
  }

  function kpiBlock(block) {
    var grid = el('div', 'siws-ai-kpis');
    (block.items || []).slice(0, 8).forEach(function (item) {
      if (!item) return;
      var tile = tone(el('div', 'siws-ai-kpi'), item.tone);
      tile.appendChild(el('span', null, str(item.label)));
      tile.appendChild(el('b', null, str(item.value)));
      if (item.note) tile.appendChild(el('small', null, str(item.note)));
      grid.appendChild(tile);
    });
    return grid;
  }

  function barBlock(block) {
    var items = (block.items || []).filter(function (i) { return i && typeof i.value === 'number' && isFinite(i.value); });
    if (!items.length) return null;
    var shown = items.slice(0, 16);
    var top = Math.max.apply(null, shown.map(function (i) { return i.max || i.value; }).concat([1]));
    var grid = el('div', 'siws-ai-bars');
    grid.setAttribute('role', 'list');
    shown.forEach(function (item) {
      var whole = item.max > 0 ? item.max : top;
      var label = el('span', 'siws-ai-bar-label', str(item.label));
      label.title = str(item.label) + (item.note ? ' · ' + item.note : '');
      var track = el('div', 'siws-ai-bar-track');
      var fill = tone(el('div', 'siws-ai-bar-fill'), item.tone || 'info');
      fill.style.width = Math.max(0, Math.min(100, item.value * 100 / whole)) + '%';
      track.appendChild(fill);
      var value = el('span', 'siws-ai-bar-value', item.max > 0
        ? item.value + '/' + item.max + ' · ' + Math.round(item.value * 100 / item.max) + '%'
        : item.value + (block.unit ? ' ' + block.unit : ''));
      track.setAttribute('role', 'listitem');
      track.setAttribute('aria-label', str(item.label) + ' ' + value.textContent);
      grid.appendChild(label);
      grid.appendChild(track);
      grid.appendChild(value);
    });
    var wrap = titled(block, grid);
    if (items.length > shown.length) wrap.appendChild(el('div', 'siws-ai-block-foot', '외 ' + (items.length - shown.length) + '개'));
    return wrap;
  }

  function dayNumber(value) {
    var m = /^(\d{4})-(\d\d)-(\d\d)/.exec(str(value));
    return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) / 864e5 : NaN;
  }

  function dayLabel(n) {
    var d = new Date(n * 864e5);
    return (d.getUTCMonth() + 1) + '/' + d.getUTCDate();
  }

  // Gantt tones: ok = in use now, plan = coming (outlined), done = over (dimmed); same colours as the table dots.
  function ganttPaint(t) {
    var color = /^(ok|warn|bad|plan|done)$/.test(t) ? 'var(--tone-' + t + ')' : 'var(--tone-info)';
    return { color: color, opacity: t === 'plan' ? 0.35 : t === 'done' ? 0.55 : 0.9, stroke: t === 'plan' };
  }

  function ganttBlock(block) {
    var start = dayNumber(block.start), end = dayNumber(block.end), today = dayNumber(block.today);
    var rows = (block.rows || []).filter(function (r) { return r && Array.isArray(r.bars); });
    var shown = rows.slice(0, 14);
    if (isNaN(start) || isNaN(end) || end < start || !shown.length) return null;
    var W = 360, L = 96, R = 4, TOP = 26, ROW = 20, span = end - start + 1, H = TOP + shown.length * ROW + 2;
    function x(d) { return L + (d - start) / span * (W - L - R); }
    var svg = svgEl('svg', { viewBox: '0 0 ' + W + ' ' + H, role: 'img', preserveAspectRatio: 'xMinYMin meet' });
    svg.setAttribute('aria-label', str(block.title) + ': ' + shown.length + '개 위치, ' + block.start + '부터 ' + block.end + '까지');
    var step = [1, 2, 7, 14, 30, 61, 92, 183].filter(function (s) { return span / s <= 6; })[0] || 365;
    for (var d = start; d <= end; d += step) {
      if (x(d) > W - 24) break;   // no room for the date label at the right edge
      svg.appendChild(svgEl('line', { x1: x(d), x2: x(d), y1: TOP - 4, y2: H, 'class': 'siws-ai-gantt-grid' }));
      var tick = svgEl('text', { x: x(d) + 2, y: 10, 'font-size': 8.5 });
      tick.textContent = dayLabel(d);
      svg.appendChild(tick);
    }
    shown.forEach(function (row, i) {
      var y = TOP + i * ROW;
      if (i % 2 === 0) svg.appendChild(svgEl('rect', { x: 0, y: y, width: W, height: ROW, 'class': 'siws-ai-gantt-band' }));
      var label = svgEl('text', { x: 2, y: y + ROW / 2 + 3, 'font-size': 9, 'class': 'siws-ai-gantt-row' });
      label.textContent = clip(str(row.label), 15);
      svg.appendChild(label);
      row.bars.slice(0, 16).forEach(function (bar) {
        var s = dayNumber(bar.start), e = dayNumber(bar.end);
        if (isNaN(s)) return;
        if (isNaN(e) || e < s) e = s;
        if (e < start || s > end) return;
        var x0 = x(Math.max(s, start)), w = Math.max(2, x(Math.min(e, end) + 1) - x0);
        var paint = ganttPaint(bar.tone);
        var rect = svgEl('rect', { x: x0, y: y + 4, width: w, height: ROW - 8, rx: 3 });
        rect.style.fill = paint.color;
        rect.style.fillOpacity = paint.opacity;
        if (paint.stroke) { rect.style.stroke = paint.color; rect.style.strokeWidth = '1'; }
        var tip = svgEl('title');
        tip.textContent = str(bar.label) + ' · ' + str(bar.start) + ' ~ ' + str(bar.end);
        rect.appendChild(tip);
        svg.appendChild(rect);
        if (w > 24 && bar.label) {
          var text = svgEl('text', { x: x0 + 3, y: y + ROW / 2 + 3, 'font-size': 8.5, 'class': 'siws-ai-gantt-label' });
          text.textContent = clip(str(bar.label), Math.max(2, Math.floor(w / 5.4)));
          svg.appendChild(text);
        }
      });
    });
    if (!isNaN(today) && today >= start && today <= end) {
      var tx = x(today + 0.5);
      svg.appendChild(svgEl('line', { x1: tx, x2: tx, y1: TOP - 6, y2: H, 'class': 'siws-ai-gantt-today' }));
      var mark = svgEl('text', { x: tx + 2, y: TOP - 8, 'font-size': 8.5, 'class': 'siws-ai-gantt-now' });
      mark.textContent = '오늘';
      svg.appendChild(mark);
    }
    var box = el('div', 'siws-ai-gantt');
    box.appendChild(svg);
    var legend = el('div', 'siws-ai-legend');
    [['ok', '사용 중'], ['plan', '예정'], ['done', '종료']].forEach(function (pair) {
      var item = el('span');
      var swatch = el('i');
      var paint = ganttPaint(pair[0]);
      swatch.style.background = paint.color;
      swatch.style.opacity = String(Math.max(paint.opacity, 0.5));
      item.appendChild(swatch);
      item.appendChild(document.createTextNode(pair[1]));
      legend.appendChild(item);
    });
    box.appendChild(legend);
    var wrap = titled(block, box);
    if (rows.length > shown.length) wrap.appendChild(el('div', 'siws-ai-block-foot', '외 ' + (rows.length - shown.length) + '개 위치는 표에서 확인하세요'));
    return wrap;
  }

  function tableBlock(block) {
    var columns = (block.columns || []).filter(function (c) { return c && c.key; }).slice(0, 7);
    var rows = (block.rows || []).filter(function (r) { return r && typeof r === 'object'; });
    if (!columns.length || !rows.length) return null;
    var box = el('div', 'siws-ai-table');
    var table = el('table');
    var head = el('thead');
    var line = el('tr');
    function align(cell, column) {
      if (column.align === 'end') cell.style.textAlign = 'right';
      else if (column.align === 'center') cell.style.textAlign = 'center';
    }
    columns.forEach(function (column) {
      var th = el('th', null, str(column.label));
      th.scope = 'col';
      align(th, column);
      line.appendChild(th);
    });
    head.appendChild(line);
    table.appendChild(head);
    var body = el('tbody');
    rows.forEach(function (row, i) {
      var tr = el('tr');
      columns.forEach(function (column, j) {
        var td = el('td');
        if (j === 0 && Array.isArray(block.tones) && block.tones[i]) td.appendChild(tone(el('span', 'siws-ai-dot'), block.tones[i]));
        td.appendChild(document.createTextNode(str(row[column.key])));
        align(td, column);
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
    table.appendChild(body);
    box.appendChild(table);
    var wrap = titled(block, box);
    if (block.total > rows.length) wrap.appendChild(el('div', 'siws-ai-block-foot', '전체 ' + block.total + '건 중 ' + rows.length + '건 · 전체는 출처에서 확인하세요'));
    return wrap;
  }

  // ------------------------------------------------------------------ open / close / layout / keys

  function coarsePointer() {
    return !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
  }

  function fullScreen() {
    return !!(window.matchMedia && window.matchMedia('(max-width:640px),(max-height:500px)').matches);
  }

  // ERP on a wide screen: the panel sits beside the work area (the page makes room for it), so a view opened from a
  // source stays visible next to the conversation.
  function docked() {
    return context === 'erp' && state.open && window.innerWidth >= DOCK_MIN_WIDTH && !fullScreen();
  }

  function layout() {
    var header = document.querySelector('body > header');
    var top = 0;
    if (header && /fixed|sticky/.test(getComputedStyle(header).position)) top = Math.max(0, header.getBoundingClientRect().bottom);
    root.style.setProperty('--siws-ai-top', top + 'px');
    var view = window.visualViewport;
    if (view) {
      root.style.setProperty('--siws-ai-vh', Math.round(view.height) + 'px');
      root.style.setProperty('--siws-ai-vt', Math.round(view.offsetTop) + 'px');
    }
    document.documentElement.classList.toggle('siws-ai-docked', docked());
  }

  function open() {
    if (!root) return false;
    if (!available()) {
      if (state.token && !state.healthy) checkHealth();
      return false;
    }

    if (!state.open) {
      state.returnFocus = document.activeElement;
      state.open = true;
      panel.hidden = false;
      root.classList.add('siws-ai-open');
      launch.setAttribute('aria-expanded', 'true');
      layout();
      loadSamples();
      if (companion && !state.busy && log.querySelector('.siws-ai-welcome')) renderWelcome();   // quiet toggle, samples
      if (twin) {
        refreshReplay();
        clearInterval(state.replayTimer);
        state.replayTimer = setInterval(refreshReplay, 4000);
      }
    }

    setTimeout(function () {
      // Touch screens: focus the panel, not the input, so the keyboard comes up only when the input is tapped.
      if (coarsePointer()) panel.focus({ preventScroll: true });
      else input.focus();
      log.scrollTop = log.scrollHeight;
    }, 0);
    return true;
  }

  function closePanel(silent) {
    if (!root || !state.open) return;
    state.open = false;
    clearInterval(state.replayTimer);
    if (buddy) buddy.setAttribute('data-guide', 'idle');
    panel.hidden = true;
    root.classList.remove('siws-ai-open');
    launch.setAttribute('aria-expanded', 'false');
    layout();
    var back = state.returnFocus;
    state.returnFocus = null;
    if (panel.contains(document.activeElement)) document.activeElement.blur();
    if (silent) return;
    var canvas = document.getElementById('unity-canvas');
    if (context === 'twin' && canvas) canvas.focus();
    else if (back && back.focus && back !== document.body && document.contains(back)) back.focus();
    else if (launch && !launch.hidden) launch.focus();
    else if (buddy && !twin) buddy.querySelector('button').focus({ preventScroll: true });
  }

  // Keys typed in the panel never reach Unity (it listens on the window and swallows them) or the host page's own
  // shortcuts. This listener is registered before the Unity loader runs, so it comes first; the panel's own keys are
  // handled here.
  function onKey(event) {
    if (buddy && buddy.contains(event.target)) {
      event.stopImmediatePropagation();
      if (event.type !== 'keydown') return;
      if (event.key === 'Escape') { buddyHush(); var canvas = document.getElementById('unity-canvas'); if (canvas) canvas.focus(); }
      else if ((event.key === 'Enter' || event.key === ' ') && event.target.tagName === 'BUTTON') { event.preventDefault(); event.target.click(); }
      return;
    }
    if (!panel || !state.open || !panel.contains(event.target)) return;
    event.stopImmediatePropagation();
    if (event.type !== 'keydown') return;
    if (event.key === 'Escape') {
      if (event.isComposing) return;   // Esc that cancels an IME composition leaves the panel open
      event.preventDefault();
      closePanel();
    } else if (event.key === 'Enter' && event.target === input && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();   // Korean IME: the Enter that ends a composition does not send
      submit();
    } else if ((event.key === 'Enter' || event.key === ' ') && event.target.tagName === 'BUTTON') {
      event.preventDefault();   // the button's own key handling is skipped with the propagation
      event.target.click();
    } else if (event.key === 'Tab' && !docked()) {
      trapTab(event);   // an overlay keeps focus inside; the docked ERP panel lets Tab move on to the page
    }
  }

  function trapTab(event) {
    var items = Array.prototype.filter.call(panel.querySelectorAll('button, a[href], textarea, input'), function (node) {
      return !node.disabled && node.offsetParent !== null;
    });
    if (!items.length) return;
    var first = items[0], last = items[items.length - 1];
    if (event.shiftKey && (document.activeElement === first || document.activeElement === panel)) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  }

  ['keydown', 'keyup', 'keypress'].forEach(function (type) { window.addEventListener(type, onKey, true); });

  // The login can change in this tab without a storage event (same tab): poll the token cheaply.
  function watch() {
    var token = readToken();
    if (token !== state.token) {
      state.token = token;
      state.healthy = false;
      state.checked = false;
      state.model = '';
      state.samples = {};
      state.samplesFor = null;
      state.hulls = null;
      state.hullsFor = null;
      reset();
      checkHealth();
    } else if (root) {
      var shown = !root.hidden;
      if (shown !== available()) applyAvailability();
    }
  }

  window.SiwsAssistant = {
    open: open,
    close: function () { closePanel(); },
    toggle: function () { if (state.open) { closePanel(); return false; } return open(); },
    isOpen: function () { return state.open; },
    available: available,
    status: status
  };

  // A modal <dialog> (the ERP's record and trace views) sits in the browser's top layer and makes the rest of the page
  // inert, whatever its z-index: the launcher and the panel would be covered and ignore clicks. While one is open the
  // widget moves into it (fixed positioning still pins it to the viewport's bottom right) and back to <body> after.
  function followTopLayer() {
    if (!root) return;
    var modals = Array.prototype.filter.call(document.querySelectorAll('dialog[open]'), function (dialog) {
      try { return dialog.matches(':modal'); } catch (e) { return false; }
    });
    var host = modals.length ? modals[modals.length - 1] : document.body;
    if (root.parentNode === host || root.contains(host)) return;
    var focused = root.contains(document.activeElement) ? document.activeElement : null;
    host.appendChild(root);
    if (focused) focused.focus({ preventScroll: true });
  }

  function start() {
    build();
    if (window.MutationObserver) {
      new MutationObserver(followTopLayer).observe(document.documentElement, { subtree: true, attributes: true, attributeFilter: ['open'] });
    }
    checkHealth();
    setInterval(watch, 1500);
    if (twin) setInterval(function () { if (available() && !document.hidden && !state.open) refreshReplay(); }, 2000);
    if (companion) {
      setInterval(buddyTick, 1000);
      ['pointerdown', 'wheel', 'keydown', 'touchstart'].forEach(function (type) {
        window.addEventListener(type, function (event) {
          if (!buddy || !buddy.contains(event.target)) buddyState.lastInteract = Date.now();
        }, { capture: true, passive: true });
      });
    }
    window.addEventListener('storage', function (event) { if (event.key === 'shipyard-token') watch(); });
    window.addEventListener('resize', function () { if (state.open) layout(); });
    if (window.visualViewport) {
      window.visualViewport.addEventListener('resize', function () { if (state.open) layout(); });
      window.visualViewport.addEventListener('scroll', function () { if (state.open) layout(); });
    }
  }

  if (document.body) start();
  else document.addEventListener('DOMContentLoaded', start);
})();
