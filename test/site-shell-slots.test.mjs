// Built-in /wolt/<name>/_/ pages keep site.json theme tokens & safe web fonts,
// never fetch or innerHTML raw header_html / footer_html slots, and reject CSS
// token breakouts or unsafe fonts_href URLs.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import { Node } from './fake-dom.mjs';

const SHELL_JS = readFileSync(new URL('../public/static/wolt-shell/shell.js', import.meta.url), 'utf8');
const WOLT_HTML = readFileSync(new URL('../public/static/wolt-shell/wolt.html', import.meta.url), 'utf8');
const WOLT_INLINE_JS = /<script>\s*([\s\S]*?)\s*<\/script>\s*<\/body>/.exec(WOLT_HTML)[1];

function element(tag) {
  const n = new Node(tag);
  const set = n.setAttribute.bind(n);
  n.setAttribute = (name, value) => {
    if (name === 'class') n.className = value;
    set(name, value);
  };
  n.attachShadow = () => {
    n.shadowRoot = new Node('shadow-root');
    return n.shadowRoot;
  };
  n.toggleAttribute = name => {
    if (name in n.attributes) delete n.attributes[name];
    else n.attributes[name] = '';
  };
  n.hasAttribute = name => name in n.attributes;
  return n;
}

function makeManifest(site = {}) {
  return {
    v: 1,
    wolt: { name: 'pal', type: 'beaver', role: 'builder' },
    site,
    tree: [{ title: 'Home', path: 'index.html' }],
    base: '/wolt/pal/site/',
    builtin: '/wolt/pal/_/',
  };
}

function mountShell(pathname, site) {
  const fetched = [];
  const head = element('head');
  const body = element('body');
  const document = {
    head,
    body,
    currentScript: { src: '/static/wolt-shell/shell.js?v=1-1' },
    createElement: element,
    querySelector: sel => {
      if (sel === 'link[data-wolt-shell-fonts]') {
        return head.children.find(c => 'data-wolt-shell-fonts' in c.attributes) || null;
      }
      return null;
    },
    addEventListener: () => {},
  };
  const window = { __WOLT_SHELL__: makeManifest(site) };
  const context = {
    window,
    document,
    URL,
    encodeURIComponent,
    location: { pathname },
    fetch: async url => {
      fetched.push(url);
      return { ok: true, text: async () => '<img src=x onerror=alert(1)>' };
    },
  };
  vm.runInNewContext(SHELL_JS, context);
  const host = body.children.find(c => c.attributes.id === 'wolt-shell-host');
  return { host, head, body, fetched };
}

function runBuiltinPage(pathname, site) {
  const props = {};
  const head = element('head');
  const app = element('main');
  const document = {
    title: '',
    head,
    documentElement: {
      style: { setProperty: (k, v) => { props[k] = v; } },
    },
    getElementById: id => (id === 'app' ? app : null),
    querySelector: () => ({ src: '/static/wolt-shell/shell.js' }),
    createElement: element,
  };
  const window = { __WOLT_SHELL__: makeManifest(site) };
  vm.runInNewContext(WOLT_INLINE_JS, {
    window,
    document,
    URL,
    location: { pathname },
    fetch: async () => ({ json: async () => ({ identity: '# Pal', context: '', context_window: 80, context_lines: 0, learnings: '', learnings_window: 40, learnings_lines: 0, archive: [] }) }),
  });
  return { props, head, app };
}

const tick = () => new Promise(resolve => setImmediate(resolve));

test('built-in /_/ pages never fetch or inject header_html or footer_html slots', async () => {
  for (const path of ['/wolt/pal/_/', '/wolt/pal/_/memory', '/wolt/pal/_/settings']) {
    const { host, fetched } = mountShell(path, {
      header_html: 'header.html',
      footer_html: 'footer.html',
    });
    await tick();
    assert.deepEqual(fetched, [], `unexpected slot fetch on ${path}`);
    assert.equal(host.shadowRoot.querySelectorAll('slot').length, 0, `unexpected .slot on ${path}`);
  }
});

test('regular wolt site pages still render header_html and footer_html slots', async () => {
  const { host, fetched } = mountShell('/wolt/pal/site/index.html', {
    header_html: 'header.html',
    footer_html: 'footer.html',
  });
  await tick();
  assert.deepEqual(fetched, ['/wolt/pal/site/header.html', '/wolt/pal/site/footer.html']);
  const slots = host.shadowRoot.querySelectorAll('slot');
  assert.equal(slots.length, 2);
});

test('built-in /_/ pages keep valid theme tokens and https fonts_href', () => {
  const site = {
    title: 'Dark Lodge',
    tokens: {
      accent: '#34d399',
      bg: '#0b0f17',
      ink: '#f1f5f9',
      display_font: '"Preahvihear", Georgia, serif',
    },
    fonts_href: 'https://fonts.googleapis.com/css2?family=Preahvihear&display=swap',
    header_html: '<script>alert(1)</script>',
  };

  const { host, head } = mountShell('/wolt/pal/_/settings', site);
  const styleText = host.shadowRoot.children.find(c => c.tagName === 'STYLE').textContent;
  assert.match(styleText, /--s-accent:#34d399;/);
  assert.match(styleText, /--s-bg:#0b0f17;/);
  assert.equal(head.children[0].attributes.href, site.fonts_href);

  const page = runBuiltinPage('/wolt/pal/_/settings', site);
  assert.equal(page.props['--s-accent'], '#34d399');
  assert.equal(page.props['--s-bg'], '#0b0f17');
  assert.equal(page.head.children[0].href, site.fonts_href);
  assert.doesNotMatch(page.app.innerHTML, /<script>alert\(1\)<\/script>/);
  assert.match(page.app.innerHTML, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
});

test('hostile CSS token breakouts and unsafe fonts_href values are rejected', () => {
  const hostile = {
    tokens: {
      accent: 'red;} .drawer{background:url(https://evil.example/leak)} :host{--x:1',
      bg: '</style><script>alert(1)</script>',
      ink: 'url(https://evil.example/p.png)',
      line: '@import "https://evil.example/a.css"',
    },
    fonts_href: 'javascript:alert(1)',
  };

  const { host, head } = mountShell('/wolt/pal/_/', hostile);
  const styleText = host.shadowRoot.children.find(c => c.tagName === 'STYLE').textContent;
  assert.doesNotMatch(styleText, /evil\.example|<\/style>|@import/);
  assert.match(styleText, /--s-accent:#C4531E;/);
  assert.match(styleText, /--s-bg:#F6F2EA;/);
  assert.equal(head.children.filter(c => c.tagName === 'LINK').length, 0);

  for (const badHref of [
    'javascript:alert(1)',
    'data:text/css,body{display:none}',
    '//evil.example/font.css',
    'http://insecure.example/font.css',
    'https://user:pass@evil.example/font.css',
  ]) {
    const page = runBuiltinPage('/wolt/pal/_/', { tokens: hostile.tokens, fonts_href: badHref });
    assert.deepEqual(page.props, {});
    assert.equal(page.head.children.length, 0, badHref);
  }
});
