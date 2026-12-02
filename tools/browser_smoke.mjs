// Invoked by browser_smoke.py with an isolated Chrome profile and temporary account.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { setTimeout as delay } from 'node:timers/promises';

const config = JSON.parse(readFileSync(0, 'utf8'));
const targets = await (await fetch('http://127.0.0.1:' + config.port + '/json/list')).json();
const target = targets.find(item => item.type === 'page');
assert(target, 'Chrome에 테스트 탭이 없습니다.');
const socket = new WebSocket(target.webSocketDebuggerUrl);
const pending = new Map();
let nextId = 0;
socket.onmessage = event => {
    const message = JSON.parse(event.data);
    if (!pending.has(message.id)) return;
    const finish = pending.get(message.id);
    pending.delete(message.id);
    finish(message);
};
await new Promise((resolve, reject) => {
    socket.onopen = resolve;
    socket.onerror = reject;
});

async function cdp(method, params = {}) {
    const id = ++nextId;
    const result = await new Promise(resolve => {
        pending.set(id, resolve);
        socket.send(JSON.stringify({ id, method, params }));
    });
    assert(!result.error, 'Chrome 호출 실패: ' + method);
    return result.result;
}

async function evaluate(expression) {
    const result = await cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    assert(!result.exceptionDetails, '테스트 화면에서 스크립트 실행 실패');
    return result.result.value;
}

async function waitFor(expression, label) {
    const deadline = Date.now() + 7000;
    while (Date.now() < deadline) {
        if (await evaluate(expression).catch(() => false)) return;
        await delay(100);
    }
    assert.fail(label + ' 시간 초과');
}

async function navigate(path) {
    const target = new URL(path, config.base);
    await cdp('Page.navigate', { url: target.href });
    await waitFor('location.pathname === ' + JSON.stringify(target.pathname) + ' && document.readyState === "complete"', path);
}

async function login(account) {
    await navigate('/');
    await waitFor('!!document.querySelector("#login")?.getClientRects().length', '로그인 폼');
    await evaluate(`(() => {
        const form = document.querySelector('#login');
        form.elements.account.value = ${JSON.stringify(account)};
        form.elements.password.value = ${JSON.stringify(config.password)};
        form.requestSubmit();
    })()`);
    await waitFor(`!!sessionStorage.getItem('shipyard-token') && !!document.querySelector('#apps a[href="/erp/"]')?.getClientRects().length`, '포털 로그인');
}

const apiStatus = path => evaluate(`fetch(${JSON.stringify(path)}, {
    headers: {Authorization: 'Bearer ' + sessionStorage.getItem('shipyard-token')}
}).then(response => response.status)`);

async function mobileViewport() {
    await cdp('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    await waitFor('innerWidth === 390', '모바일 뷰포트');
    assert(await evaluate('document.documentElement.scrollWidth <= 392'), '390px 화면 전체가 가로로 넘칩니다.');
}

try {
    await cdp('Page.enable');
    await cdp('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
    await login('smoke-production');
    const control = await evaluate(`document.querySelector('#apps a[href="/control"]')?.getAttribute('href')`);
    assert.equal(control, '/control', '포털 홈에서 생산 관제를 열 수 없습니다.');
    await navigate(control + '#hull=H101&week=' + config.week + '&block=B101');
    await waitFor('document.querySelector("#detail h2")?.textContent === "B101"', '관제 블록 상세');
    assert.equal(await apiStatus('/api/erection_schedule'), 200, '생산 계정 탑재 일정 조회 실패');
    console.log('PASS 포털 로그인 → 홈 → 생산 관제 블록 상세');

    if (config.scenario === 'whatif') {
        await mobileViewport();
        await evaluate(`document.querySelector('#detail').scrollIntoView({block: 'start', behavior: 'instant'})`);
        assert(await evaluate(`document.querySelector('#detail h2').getBoundingClientRect().top >=
            document.querySelector('header').getBoundingClientRect().bottom`), '모바일 고정 헤더가 블록 상세 제목을 가립니다.');
        console.log('PASS 390px 관제 블록 상세 제목 표시');
        const href = await evaluate(`document.querySelector('#detail a[href^="/whatif#"]')?.getAttribute('href')`);
        assert(href, '블록 상세에서 시뮬레이션으로 이어지는 링크가 없습니다.');
        await navigate(href);
        await waitFor('document.querySelector("#delay-block")?.value === "B101"', '블록 전달');
        await evaluate('document.querySelector("#form-delay").requestSubmit(); document.querySelector("#run").click()');
        await waitFor('document.querySelector("#result-body")?.hidden === false', '시뮬레이션 결과');
        await evaluate('document.querySelector("#items li button").click()');
        assert(await evaluate('document.querySelector("#result-body").hidden && !new URLSearchParams(location.hash.slice(1)).has("delay")'),
               '마지막 조건 삭제 후 이전 결과 또는 공유 주소가 남았습니다.');
        console.log('PASS 관제 → 지연 가정 → 마지막 조건과 결과 정리');
        await mobileViewport();
    }

    await navigate('/');
    await evaluate('sessionStorage.removeItem("shipyard-token")');
    await cdp('Page.reload');
    await login('smoke-view');
    assert.equal(await apiStatus('/api/orders'), 200, '조회 계정의 작업지시 조회 실패');
    assert.equal(await apiStatus('/api/crane_assignments'), 403, '조회 계정에 크레인 배정이 노출됐습니다.');
    if (config.scenario === 'whatif') {
        assert.equal(await apiStatus('/api/erection_whatif?delay=B101:2'), 403, '시뮬레이션 권한 검사가 작동하지 않습니다.');
    }
    await navigate('/erp/#open=orders');
    await waitFor('document.body.innerText.includes("작업지시 (")', '조회 계정의 작업지시 목록');
    const menus = await evaluate(`[...document.querySelectorAll('#tabs .nav-items button')].map(b => b.textContent.trim())`);
    assert(menus.some(name => name.includes('작업지시·실적')), '조회 계정 ERP 메뉴에 작업지시·실적이 없습니다.');
    assert(!menus.some(name => name.includes('크레인')), '조회 계정 ERP 메뉴에 크레인 메뉴가 보입니다.');
    await mobileViewport();
    console.log('PASS 조회 계정 메뉴·API 제한 확인 · ERP 작업지시 390px');
} catch (error) {
    console.error('FAIL ' + error.message);
    process.exitCode = 1;
} finally {
    socket.close();
}
