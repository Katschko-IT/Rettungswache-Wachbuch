#!/usr/bin/env node
// Bedienung des Wachenterminals nur mit dem Finger: Bildschirmtastatur,
// Datumsauswahl, Leerlauf, Doppeltipp, Dialoge, Sackgassen und Serverausfall.
// Läuft gegen denselben Server und dieselben Musterdaten wie run-axe.js.
//
//   BASE_URL   default http://127.0.0.1:8765
//   SEED_JSON  Datei von tests/a11y/seed.py (Terminal- und Display-Geheimnis)
//   TERMINAL_CODE, DEMO_PASSWORD wie in run-axe.js
//
// Exit-Code 1, sobald eine Prüfung fehlschlägt.
'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const BASE = (process.env.BASE_URL || 'http://127.0.0.1:8765').replace(/\/$/, '');
const SEED = JSON.parse(fs.readFileSync(process.env.SEED_JSON, 'utf8'));
const CODE = process.env.TERMINAL_CODE || '1234';
const PASSWORD = process.env.DEMO_PASSWORD || 'Demo-Passwort-12345';
// Die Bildschirmtastatur richtet sich nach der Browserkennung eines Linux-Kiosks.
const KIOSK = {
  userAgent: 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36',
  hasTouch: true,
  locale: 'de-DE',
  timezoneId: 'Europe/Berlin',
  viewport: { width: 1280, height: 720 },
};

const SCREENS = [[1366, 768], [1920, 1080]];
const SIZES = ['80', '90', '100', '110', '125', '140', '160', '180'];
// Wortlaut wie in core/lockscreen.py.
const CREDITS = JSON.parse(fs.readFileSync(path.join(__dirname, '../../core/lockscreen_credits.json'), 'utf8'))
  .map((entry) => `${entry.artist} · ${entry.license} · Wikimedia Commons`);

async function setSize(page, size) {
  await page.context().addCookies([{ name: 'wb_terminal_size', value: size, url: BASE }]);
}

async function tapKey(page, key) {
  const box = await page.locator(`#osk-root .osk-key[data-key="${key}"]`).first().boundingBox();
  assert.ok(box, `Taste ${key} fehlt`);
  await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
}

async function type(page, selector, text) {
  await page.locator(selector).first().tap();
  await page.locator('#osk-root').waitFor({ state: 'visible' });
  for (const key of text) await tapKey(page, key === ' ' ? '{space}' : key);
}

async function enterCode(page) {
  if (await page.locator('[data-unlock-panel]').isHidden()) await page.locator('[data-unlock-open]').tap();
  for (const digit of CODE) await page.locator(`[data-pin-key="${digit}"]`).tap();
}

let registered; // Der Start-Link ist auf zehn Aufrufe je Minute begrenzt.

async function openTerminal(browser, extra = {}) {
  if (!registered) {
    const setup = await browser.newContext(KIOSK);
    await (await setup.newPage()).goto(`${BASE}/terminal/start/${SEED.terminal}/`);
    registered = await setup.storageState();
    await setup.close();
  }
  const context = await browser.newContext({ ...KIOSK, storageState: registered, ...extra });
  const page = await context.newPage();
  page.errors = [];
  page.on('pageerror', (error) => page.errors.push(error.message));
  await page.goto(`${BASE}/terminal/`);
  return page;
}

async function unlocked(browser, extra) {
  const page = await openTerminal(browser, extra);
  await enterCode(page);
  await page.waitForURL('**/terminal/alltag/');
  return page;
}

async function personal(browser, user, extra) {
  const page = await openTerminal(browser, extra);
  await page.getByRole('button', { name: 'Mit eigenem Konto anmelden' }).tap();
  await page.waitForURL('**/anmelden/');
  await page.fill('#id_username', user);
  await page.fill('#id_password', PASSWORD);
  await page.locator('main form button[type=submit]').first().tap();
  await page.waitForURL('**/uebersicht/');
  return page;
}

const checks = {
  async 'Weg zum eigenen Konto vom Sperrbildschirm und aus dem Alltagsmodus'(browser) {
    const page = await unlocked(browser);
    await page.getByRole('button', { name: 'Mit eigenem Konto anmelden' }).tap();
    await page.waitForURL('**/anmelden/');
    await page.getByRole('button', { name: 'Passwort anzeigen' }).tap();
    assert.equal(await page.getAttribute('#id_password', 'type'), 'text');
    await page.getByRole('button', { name: 'Zum Sperrbildschirm' }).tap();
    await page.waitForURL('**/terminal/');
    // Die Sitzung des Dienstkontos ist beendet.
    await page.goto(`${BASE}/terminal/alltag/`);
    assert.equal(new URL(page.url()).pathname, '/terminal/');
    return page;
  },

  async 'Bedienung meldet sich beim Server, Ruhe nicht'(browser) {
    const page = await unlocked(browser);
    await page.clock.install();
    await page.goto(`${BASE}/uebergaben/neu/`);
    let pings = 0;
    page.on('request', (request) => { if (request.url().endsWith('/terminal/aktiv/')) pings += 1; });
    const seconds = Number(await page.getAttribute('[data-idle-logout]', 'data-idle-logout'));
    const pause = seconds * 400;
    await page.clock.runFor(pause);
    assert.equal(pings, 0, 'ohne Bedienung darf nichts gesendet werden');
    await type(page, '[name=title]', 'test');
    await page.clock.runFor(pause);
    assert.ok(pings >= 1 && pings <= 2, `Meldungen: ${pings}`);
    // Meldet der Server „abgelaufen“, geht es zum Sperrbildschirm.
    await page.route('**/terminal/aktiv/', (route) => route.fulfill({ status: 401, body: '{}' }));
    await tapKey(page, 'a');
    await page.clock.runFor(pause);
    await page.waitForURL((url) => !url.pathname.startsWith('/uebergaben/'));
    return page;
  },

  async 'Dezimalzahlen mit Komma und Löschtaste'(browser) {
    const page = await personal(browser, 'demo-admin');
    await page.goto(`${BASE}/kaffeekasse/kasse/einkauf/`);
    const value = () => page.inputValue('#id_amount_eur');
    await type(page, '#id_amount_eur', '12,50');
    assert.equal(await value(), '12.50');
    assert.equal(await page.locator('.osk-typed').textContent(), '12,50');
    for (let i = 0; i < 3; i += 1) await tapKey(page, '{bksp}');
    assert.equal(await value(), '12');
    await tapKey(page, ',');
    await tapKey(page, '7');
    assert.equal(await value(), '12.7');
    for (let i = 0; i < 4; i += 1) await tapKey(page, '{bksp}');
    assert.equal(await value(), '');
    for (const key of '0,05') await tapKey(page, key);
    assert.equal(await value(), '0.05');
    return page;
  },

  async 'Tastatur schreibt in modale Dialoge und Modals'(browser) {
    const page = await unlocked(browser);
    await page.evaluate(() => {
      const dialog = document.createElement('dialog');
      dialog.id = 'probe';
      dialog.innerHTML = '<label>Text <input id="probe-text"></label>';
      document.body.appendChild(dialog);
      dialog.showModal();
    });
    await type(page, '#probe-text', 'hallo');
    assert.equal(await page.inputValue('#probe-text'), 'hallo');
    await page.evaluate(() => document.getElementById('probe').close());
    await page.waitForFunction(() => document.getElementById('osk-root').parentNode === document.body);
    // Danach funktioniert sie auf der Seite weiter.
    await page.goto(`${BASE}/uebergaben/neu/`);
    await type(page, '[name=title]', 'da');
    assert.equal(await page.inputValue('[name=title]'), 'da');
    return page;
  },

  async 'Termin ohne Tastatur eintragen'(browser) {
    const page = await unlocked(browser);
    await page.goto(`${BASE}/maengel/neu/`);
    await page.locator('#id_due_at').tap();
    const tap = (action) => page.locator(`#osk-root [data-date="${action}"]`).tap();
    assert.deepEqual(
      await page.locator('#osk-root .osk-date-value').allTextContents(),
      ['Tag', 'Monat', 'Jahr', 'Stunde', 'Minute']
    );
    await tap('in:1');
    await tap('day:1');
    await tap('hour:-1');
    await tap('minute:1');
    assert.match(await page.inputValue('#id_due_at'), /^\d{4}-\d\d-\d\dT\d\d:\d\d$/);
    const keys = await page.locator('#osk-root [data-date]').evaluateAll(
      (all) => all.map((key) => key.getBoundingClientRect()).filter((box) => box.height < 44 || box.width < 44).length
    );
    assert.equal(keys, 0, 'Tasten der Datumsauswahl sind zu klein');
    await tap('clear');
    assert.equal(await page.inputValue('#id_due_at'), '');
    return page;
  },

  async 'Doppeltipp legt nur eine Übergabe an'(browser) {
    const page = await unlocked(browser);
    await page.goto(`${BASE}/uebergaben/neu/`);
    const title = `doppelt ${Date.now()}`;
    await page.selectOption('[name=category]', { index: 1 });
    await page.fill('[name=title]', title);
    await page.fill('[name=details]', 'Flasche tauschen');
    let posts = 0;
    page.on('request', (request) => { if (request.method() === 'POST') posts += 1; });
    await page.route('**/uebergaben/neu/', async (route) => {
      await new Promise((resolve) => { setTimeout(resolve, 600); });
      await route.continue();
    });
    const button = page.getByRole('button', { name: 'Übergabe anlegen' });
    await button.scrollIntoViewIfNeeded();
    const box = await button.boundingBox();
    const at = [box.x + box.width / 2, box.y + box.height / 2];
    await page.touchscreen.tap(...at);
    await page.touchscreen.tap(...at);
    await page.waitForURL(/\/uebergaben\/\d+\//);
    assert.equal(posts, 1);
    return page;
  },

  async 'Fremde Adressen und neue Fenster sind keine Sackgasse'(browser) {
    const page = await unlocked(browser);
    await page.goto(`${BASE}/datenschutz/`);
    assert.equal(await page.locator('footer a[href^="http"]').count(), 0);
    await page.locator('main a[href^="https://"]').first().tap();
    await page.locator('#terminal-viewer').waitFor({ state: 'visible' });
    assert.match(await page.locator('[data-viewer-address]').textContent(), /^https:/);
    await page.locator('[data-viewer-close]').tap();
    assert.equal(new URL(page.url()).pathname, '/datenschutz/');
    await page.evaluate(() => {
      const link = document.createElement('a');
      link.href = document.querySelector('.brand-logo').src;
      link.target = '_blank';
      link.id = 'probe-link';
      link.textContent = 'Bild';
      document.querySelector('main').prepend(link);
    });
    await page.locator('#probe-link').tap();
    await page.locator('[data-viewer-image]').waitFor({ state: 'visible' });
    assert.equal(page.context().pages().length, 1);
    return page;
  },

  async 'Hohe Textfelder bleiben zwischen Leiste und Tastatur sichtbar'(browser) {
    const page = await unlocked(browser, { viewport: { width: 1093, height: 614 } });
    await page.goto(`${BASE}/maengel/neu/`);
    await type(page, '#id_description', 'zeile eins');
    const gap = await page.evaluate(() => {
      const field = document.getElementById('id_description').getBoundingClientRect();
      const bar = document.querySelector('.terminal-session-bar').getBoundingClientRect();
      const keys = document.getElementById('osk-root').getBoundingClientRect();
      return { top: field.top - bar.bottom, bottom: keys.top - field.bottom };
    });
    assert.ok(gap.top >= 0 && gap.bottom >= 0, JSON.stringify(gap));
    return page;
  },

  async 'Darstellungsgröße bleibt nach dem Sperren und verdeckt nichts'(browser) {
    const page = await unlocked(browser, { viewport: { width: 1366, height: 768 } });
    const size = () => page.getAttribute('html', 'data-terminal-size');
    const inView = async (selector) => {
      const outside = await page.locator(selector).evaluateAll((all) => all.filter((el) => el.getClientRects().length).filter((el) => {
        const box = el.getBoundingClientRect();
        const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
        return box.left < 0 || box.top < 0 || box.right > innerWidth || box.bottom > innerHeight || !el.contains(top);
      }).map((el) => el.textContent.trim()));
      assert.equal(outside.length, 0, `${outside.join(', ')} bei ${await size()} % verdeckt oder außerhalb`);
    };
    for (const wanted of ['110', '125', '140', '160', '180']) {
      await page.getByRole('button', { name: 'Darstellung größer' }).tap();
      assert.equal(await size(), wanted);
      await inView('.terminal-size button, .terminal-session-bar .button');
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${wanted} % zu breit`);
    }
    // Auch mit der Warnung vor dem Sperren: Dann steht ein Knopf mehr in der Leiste.
    await page.evaluate(() => document.querySelectorAll('[data-idle-warning], [data-idle-extend]').forEach((el) => { el.hidden = false; }));
    await inView('.terminal-session-bar .button');
    await page.getByRole('button', { name: 'Sperren' }).tap();
    await page.waitForURL('**/terminal/');
    assert.equal(await size(), '180');
    await inView('.terminal-size button, .terminal-lock-actions button');
    await page.locator('[data-unlock-open]').tap();
    await inView('.terminal-keypad button, .terminal-unlock-cancel');
    await page.locator('[data-unlock-close]').tap();
    await page.getByRole('button', { name: 'Darstellung kleiner' }).tap();
    assert.equal(await size(), '160');
    assert.ok(await page.locator('[data-unlock-panel]').isHidden(), 'A− darf den Ziffernblock nicht öffnen');
    await enterCode(page);
    await page.waitForURL('**/terminal/alltag/');
    assert.equal(await size(), '160');
    return page;
  },

  async 'Zahlen- und Datumsfelder bleiben bei jeder Größe über den Tasten sichtbar'(browser) {
    const page = await personal(browser, 'demo-admin');
    const problems = [];
    for (const [width, height] of SCREENS) {
      await page.setViewportSize({ width, height });
      for (const size of SIZES) {
        await setSize(page, size);
        for (const [path, field] of [['/kaffeekasse/kasse/einkauf/', '#id_amount_eur'], ['/maengel/neu/', '#id_due_at']]) {
          await page.goto(BASE + path);
          await page.locator(field).tap();
          await page.locator('#osk-root').waitFor({ state: 'visible' });
          const gap = await page.evaluate((selector) => {
            const box = document.querySelector(selector).getBoundingClientRect();
            const bar = document.querySelector('.terminal-session-bar').getBoundingClientRect();
            const root = document.getElementById('osk-root');
            const keys = [...root.querySelectorAll('button')].map((key) => key.getBoundingClientRect());
            return {
              top: Math.round(box.top - bar.bottom),
              bottom: Math.round(root.getBoundingClientRect().top - box.bottom),
              small: keys.filter((key) => key.width < 48 || key.height < 48).length,
              outside: keys.filter((key) => key.left < 0 || key.right > innerWidth || key.bottom > innerHeight).length,
            };
          }, field);
          if (gap.top < 0 || gap.bottom < 0 || gap.small || gap.outside) {
            problems.push(`${width}x${height} ${size} % ${field} ${JSON.stringify(gap)}`);
          }
        }
      }
    }
    assert.equal(problems.length, 0, problems.join('; '));
    return page;
  },

  async 'Jeder Bildnachweis ist bei jeder Größe ganz lesbar'(browser) {
    const page = await openTerminal(browser);
    const problems = [];
    for (const [width, height] of SCREENS) {
      await page.setViewportSize({ width, height });
      for (const size of SIZES) {
        await setSize(page, size);
        await page.goto(`${BASE}/terminal/`);
        for (const credit of CREDITS) {
          const covered = await page.evaluate((text) => {
            const el = document.querySelector('.lock-credit');
            el.textContent = `Foto: ${text}`;
            const range = document.createRange();
            range.selectNodeContents(el);
            const others = [...document.querySelectorAll(
              '.terminal-size, .terminal-lock-actions > *, .terminal-app-qr, .lock-time > *, .lock-card, .lock-chip'
            )].map((other) => [other.className || other.tagName, other.getBoundingClientRect()]);
            return [...range.getClientRects()].flatMap((line) => {
              const hits = others.filter(([, box]) => box.width && line.left < box.right && line.right > box.left &&
                line.top < box.bottom && line.bottom > box.top).map(([name]) => name);
              if (line.left < 0 || line.top < 0 || line.right > innerWidth || line.bottom > innerHeight) hits.push('Rand');
              return hits;
            });
          }, credit);
          if (covered.length) problems.push(`${width}x${height} ${size} % „${credit}“: ${[...new Set(covered)].join(', ')}`);
        }
      }
    }
    assert.equal(problems.length, 0, `${problems.length} verdeckt: ${problems.slice(0, 8).join('; ')}`);
    return page;
  },

  async 'Aufgabe: Ausgeblendete Felder halten nichts auf, lange Wörter passen aufs Handy'(browser) {
    const page = await personal(browser, 'demo-admin');
    const due = '2026-03-10';
    await page.goto(`${BASE}/aufgaben/neu/`);
    await page.fill('[name=title]', 'Desinfektionsmittelspenderfüllstandskontrolle Rettungswache');
    await page.fill('[name=repeat_interval]', '');
    await page.selectOption('[name=repeat]', 'once');
    assert.ok(await page.locator('[name=repeat_interval]').isDisabled());
    await page.selectOption('[name=repeat]', 'daily');
    assert.ok(await page.locator('[name=repeat_interval]').isEnabled());
    await page.selectOption('[name=repeat]', 'once');
    await page.fill('[name=due_date]', due);
    await page.getByRole('button', { name: 'Speichern' }).tap();
    await page.waitForURL('**/aufgaben/verwaltung/');
    for (const width of [320, 390]) {
      await page.setViewportSize({ width, height: 800 });
      for (const path of [`/aufgaben/monat/?monat=${due}`, `/aufgaben/?tag=${due}`]) {
        await page.goto(BASE + path);
        const wide = await page.locator('main .task-row').evaluateAll(
          (rows) => rows.filter((row) => row.scrollWidth > row.clientWidth || row.getBoundingClientRect().right > innerWidth).length
        );
        assert.equal(wide, 0, `${path} bei ${width} px zu breit`);
      }
    }
    return page;
  },

  async 'Wochenplan: Fokus und Tagessprung liegen nie hinter den stehenden Leisten'(browser) {
    const page = await unlocked(browser);
    const problems = [];
    for (const [width, height] of [...SCREENS, [1280, 800]]) {
      await page.setViewportSize({ width, height });
      for (const size of SIZES) {
        await setSize(page, size);
        await page.goto(`${BASE}/aufgaben/woche/`);
        const hidden = await page.evaluate(() => {
          const buttons = [...document.querySelectorAll('.week-check button')].filter((el) => el.getClientRects().length);
          return buttons.reverse().filter((el) => {
            el.focus();
            const box = el.getBoundingClientRect();
            return !el.contains(document.elementFromPoint(box.left + box.width / 2, box.top + 4));
          }).length;
        });
        if (hidden) problems.push(`${width}x${height} ${size} %: ${hidden} Knöpfe verdeckt`);
        const jump = page.locator('.week-jump a').nth(3);
        if (!(await jump.isVisible())) continue;
        await jump.tap();
        const gap = await page.evaluate(() => document.querySelector(`${location.hash} h2`).getBoundingClientRect().top -
          document.querySelector('.terminal-session-bar').getBoundingClientRect().bottom);
        if (gap < 0) problems.push(`${width}x${height} ${size} %: Tag ${Math.round(-gap)} px verdeckt`);
      }
    }
    assert.equal(problems.length, 0, problems.join('; '));
    return page;
  },

  async 'Serverausfall beim Wachen-Code'(browser) {
    const page = await openTerminal(browser);
    await page.route('**/terminal/', (route) => (route.request().method() === 'POST' ? route.abort() : route.continue()));
    await page.route('**/healthz/', (route) => route.abort());
    await enterCode(page);
    const status = page.locator('.terminal-unlock-error');
    await page.waitForFunction(() => /antwortet gerade nicht/.test(document.querySelector('.terminal-unlock-error').textContent));
    assert.equal(new URL(page.url()).pathname, '/terminal/');
    await page.unroute('**/healthz/');
    await page.unroute('**/terminal/');
    await page.waitForFunction(() => /wieder da/.test(document.querySelector('.terminal-unlock-error').textContent));
    assert.ok(await status.isVisible());
    await enterCode(page);
    await page.waitForURL('**/terminal/alltag/');
    return page;
  },

  async 'Widerrufenes Display zeigt keine alten Daten'(browser) {
    const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
    const page = await context.newPage();
    await page.route('**/display/stream/', (route) => route.fulfill({ status: 204 }));
    await page.clock.install();
    await page.goto(`${BASE}/display/start/${SEED.display}/`);
    await page.locator('[data-display-grid]').waitFor();
    await page.route('**/display/data/', (route) => route.abort());
    await page.clock.runFor(4 * 60 * 1000);
    await page.getByText(/keine Verbindung zum Server/).waitFor({ state: 'visible' });
    await page.unroute('**/display/data/');
    await page.route('**/display/data/', (route) => route.fulfill({ status: 403, json: {} }));
    await page.clock.runFor(61 * 1000);
    await page.getByText(/wurde abgemeldet/).waitFor({ state: 'visible' });
    assert.equal(await page.locator('[data-display-grid]').count(), 0);
    return page;
  },
};

(async () => {
  const browser = await chromium.launch();
  let failed = 0;
  const only = process.argv[2];
  for (const [name, check] of Object.entries(checks)) {
    if (only && !name.includes(only)) continue;
    try {
      const page = await check(browser);
      assert.deepEqual(page.errors || [], [], 'JavaScript-Fehler');
      console.log(`ok      ${name}`);
    } catch (error) {
      failed += 1;
      console.log(`FEHLER  ${name}\n        ${error.message.split('\n').slice(0, 6).join('\n        ')}`);
    } finally {
      await Promise.all(browser.contexts().map((context) => context.close()));
    }
  }
  await browser.close();
  process.exit(failed ? 1 : 0);
})();
