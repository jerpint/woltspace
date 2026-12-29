// Built-in /wolt/<name>/_/ pages take their built-in status and active tab from
// the server-stamped manifest (builtin_tab), never raw location.pathname — so
// percent-encoded paths (/wolt/pal/%5F/, /wolt/pal/%5f/settings, /wolt/p%61l/_/settings)
// never fetch or innerHTML raw header_html / footer_html slots and highlight the
// right tab while keeping the wolt's site.json theme.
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

function makeManifest(site = {}, builtinTab = undefined) {
  const m = {
    v: 1,
    wolt: { name: 'pal', type: 'beaver', role: 'builder' },
    site,
    tree: [{ title: 'Home', path: 'index.html' }],
    base: '/wolt/pal/site/',
    builtin: '/wolt/pal/_/',
  };
  if (builtinTab) m.builtin_tab = builtinTab;
  return m;
}

function mountShell(pathname, site, builtinTab) {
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
  const window = { __WOLT_SHELL__: makeManifest(site, builtinTab) };
  vm.runInNewContext(SHELL_JS, {
    window,
    document,
    encodeURIComponent,
    location: { pathname },
    fetch: async url => {
      fetched.push(url);
      return { ok: true, text: async () => '<img src=x onerror=alert(1)>' };
    },
  });
  const host = body.children.find(c => c.attributes.id === 'wolt-shell-host');
  return { host, head, body, fetched };
}

function runBuiltinPage(pathname, site, builtinTab) {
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
  const window = { __WOLT_SHELL__: makeManifest(site, builtinTab) };
  vm.runInNewContext(WOLT_INLINE_JS, {
    window,
    document,
    location: { pathname },
    fetch: async () => ({ json: async () => ({ identity: '# Pal', context: '', context_window: 80, context_lines: 0, learnings: '', learnings_window: 40, learnings_lines: 0, archive: [] }) }),
  });
  return { props, head, app, document };
}

const tick = () => new Promise(resolve => setImmediate(resolve));

test('built-in /_/ pages never fetch slots and mark the right tab even on %5F and %61 paths', async () => {
  const cases = [
    ['/wolt/pal/_/', 'about', 'About'],
    ['/wolt/pal/%5F/', 'about', 'About'],
    ['/wolt/pal/%5f/settings', 'settings', 'Settings'],
    ['/wolt/p%61l/_/settings', 'settings', 'Settings'],
    ['/wolt/p%61l/%5F/memory', 'memory', 'Memory'],
  ];
  for (const [path, tab, label] of cases) {
    const { host, fetched } = mountShell(path, {
      header_html: 'header.html',
      footer_html: 'footer.html',
    }, tab);
    await tick();
    assert.deepEqual(fetched, [], `unexpected slot fetch on ${path}`);
    assert.equal(host.shadowRoot.querySelectorAll('slot').length, 0, `unexpected .slot on ${path}`);
    const activeBuiltins = host.shadowRoot
      .querySelectorAll('builtin')
      .filter(a => a.classList.contains('active'));
    assert.equal(activeBuiltins.length, 1, path);
    assert.equal(activeBuiltins[0].textContent, label, path);
  }
});

test('regular wolt site pages (no builtin_tab) still render header_html and footer_html slots', async () => {
  const { host, fetched } = mountShell('/wolt/pal/site/index.html', {
    header_html: 'header.html',
    footer_html: 'footer.html',
  });
  await tick();
  assert.deepEqual(fetched, ['/wolt/pal/site/header.html', '/wolt/pal/site/footer.html']);
  assert.equal(host.shadowRoot.querySelectorAll('slot').length, 2);
});

test('a wolt site has no Inbox button: one menu pill, and the shell loads no other script', () => {
  const { host, head, body } = mountShell('/wolt/pal/site/index.html', {});
  assert.deepEqual(body.children.map(c => c.attributes.id), ['wolt-shell-host']);
  assert.equal(host.shadowRoot.querySelectorAll('pill').length, 1);
  assert.doesNotMatch(host.shadowRoot.textContent, /inbox/i);
  assert.equal(head.children.length, 0);
});

test('built-in wolt.html uses server builtin_tab and keeps theme on percent-encoded URLs', () => {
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

  for (const path of ['/wolt/pal/%5f/settings', '/wolt/p%61l/_/settings']) {
    const page = runBuiltinPage(path, site, 'settings');
    assert.equal(page.document.title, 'Dark Lodge - settings', path);
    assert.equal(page.props['--s-accent'], '#34d399');
    assert.equal(page.props['--s-bg'], '#0b0f17');
    assert.equal(page.head.children[0].href, site.fonts_href);
    assert.doesNotMatch(page.app.innerHTML, /<script>alert\(1\)<\/script>/);
    assert.match(page.app.innerHTML, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  }
});
