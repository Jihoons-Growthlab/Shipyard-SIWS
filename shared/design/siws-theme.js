/*
 * SIWS theme — light / dark / follow the system, chosen per viewer and shared by every web screen.
 * Served as /design/siws-theme.js by Portal and ERP. Load it in <head> right after /design/siws.css, without
 * defer/async, so <html data-theme="light|dark"> is set before the first paint. Spec: docs/design-system/README.md.
 *
 * - The choice lives in localStorage "shipyard-theme" ("light" | "dark" | "system"; default light) and follows
 *   other tabs and OS changes. siws.css holds the dark token values under :root[data-theme="dark"].
 * - Once the page has a global header (body > header), a theme menu is added next to the account area:
 *   <div class="siws-header-end"> [details.siws-theme] [the page's own account element] </div>.
 * - Pages that draw with script colours listen for the "siws-themechange" event (detail.theme = "light"|"dark").
 * API: window.SiwsTheme = { choice() -> string, theme() -> "light"|"dark", set(choice) }.
 */
(function () {
  'use strict';
  if (window.SiwsTheme) return;

  var KEY = 'shipyard-theme';
  var NAMES = { light: '라이트', dark: '다크', system: '시스템' };
  var LABELS = { light: '라이트', dark: '다크', system: '시스템 설정 따르기' };
  var ACCOUNT = '.hoon-account, .siws-session, #session-bar, #viewer, #header-account';
  var media = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  var menu = null;

  function choice() {
    var value = null;
    try { value = window.localStorage.getItem(KEY); } catch (error) { /* private mode: default */ }
    return NAMES[value] ? value : 'light';
  }
  function resolve(value) {
    return value === 'dark' || (value === 'system' && media && media.matches) ? 'dark' : 'light';
  }
  function apply(value) {
    value = NAMES[value] ? value : choice();
    var theme = resolve(value);
    var root = document.documentElement;
    var changed = root.getAttribute('data-theme') !== theme;
    root.setAttribute('data-theme', theme);
    sync(value);
    if (changed) {
      try { document.dispatchEvent(new CustomEvent('siws-themechange', { detail: { theme: theme, choice: value } })); }
      catch (error) { /* very old browsers: no event */ }
    }
  }
  function set(value) {
    if (!NAMES[value]) return;
    try { window.localStorage.setItem(KEY, value); } catch (error) { /* this page only */ }
    apply(value);
  }

  var SUN = '<svg class="siws-theme-light" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
  var MOON = '<svg class="siws-theme-dark" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/></svg>';

  function sync(value) {
    if (!menu) return;
    menu.querySelector('.siws-theme-name').textContent = NAMES[value];
    menu.querySelector('summary').setAttribute('aria-label', '화면 테마: ' + LABELS[value]);
    var buttons = menu.querySelectorAll('[data-theme-choice]');
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].setAttribute('aria-pressed', String(buttons[i].getAttribute('data-theme-choice') === value));
    }
  }

  function mount() {
    var header = document.querySelector('body > header');
    if (!header || header.querySelector('.siws-theme')) return;
    var account = null;
    for (var i = 0; i < header.children.length; i++) {
      if (header.children[i].matches(ACCOUNT)) { account = header.children[i]; break; }
    }
    var end = document.createElement('div');
    end.className = 'siws-header-end';
    header.insertBefore(end, account);   // null → appended at the end

    menu = document.createElement('details');
    menu.className = 'siws-theme';
    var summary = document.createElement('summary');
    summary.className = 'siws-session-action';
    summary.innerHTML = SUN + MOON + '<span class="siws-theme-name"></span>';   // static markup only
    var panel = document.createElement('div');
    panel.className = 'siws-account-panel siws-theme-panel';
    panel.setAttribute('role', 'group');
    panel.setAttribute('aria-label', '화면 테마 선택');
    var title = document.createElement('p');
    title.textContent = '화면 테마';
    panel.appendChild(title);
    ['light', 'dark', 'system'].forEach(function (value) {
      var button = document.createElement('button');
      button.type = 'button';
      button.setAttribute('data-theme-choice', value);
      button.textContent = LABELS[value];
      button.addEventListener('click', function () { set(value); menu.open = false; summary.focus(); });
      panel.appendChild(button);
    });
    menu.appendChild(summary);
    menu.appendChild(panel);
    end.appendChild(menu);
    if (account) end.appendChild(account);

    document.addEventListener('click', function (event) {
      if (menu.open && !menu.contains(event.target)) menu.open = false;
    });
    menu.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && menu.open) { menu.open = false; summary.focus(); }
    });
    sync(choice());
  }

  apply(choice());
  if (media) {
    var follow = function () { if (choice() === 'system') apply('system'); };
    if (media.addEventListener) media.addEventListener('change', follow); else if (media.addListener) media.addListener(follow);
  }
  window.addEventListener('storage', function (event) { if (event.key === KEY) apply(choice()); });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();

  window.SiwsTheme = {
    choice: choice,
    theme: function () { return document.documentElement.getAttribute('data-theme') || 'light'; },
    set: set
  };
})();
