// Turns the plain Markdown in ../docs into Starlight pages in src/content/docs (not in git).
// The files in ../docs stay the only copy: no frontmatter, links that work on GitHub.
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, posix } from 'node:path';
import { fileURLToPath } from 'node:url';
import { pages, REPO } from './pages.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const DOCS = join(HERE, '../docs');
const OUT = join(HERE, 'src/content/docs');
const CAROUSEL = '<!-- docs-site: phone carousel -->';

// GitHub's note boxes, drawn as the site's own.
const BOXES = { NOTE: 'note[🪵]', TIP: 'tip', IMPORTANT: 'note', WARNING: 'caution', CAUTION: 'danger' };
const boxes = (text) =>
  text.replace(/^> \[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\n((?:>.*(?:\n|$))+)/gm, (_, kind, lines) =>
    `:::${BOXES[kind]}\n${lines.replace(/^> ?/gm, '').trimEnd()}\n:::\n`);

const plain = (text) =>
  text.replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/[`*]/g, '').replace(/\s+/g, ' ').trim();

function describe(body) {
  const first = body.split(/\n\s*\n/).map((p) => p.trim()).find((p) => /^[A-Za-z*`[]/.test(p)) ?? '';
  const text = plain(first);
  return text.length <= 160 ? text : `${text.slice(0, 157).replace(/\s+\S*$/, '')}...`;
}

// A link to a published page becomes its address, a picture is copied along,
// anything else in the repository opens on GitHub.
export function link(target, published, isImage = false) {
  if (/^([a-z][a-z+.-]*:|\/|#)/i.test(target)) return target;
  const [path, hash] = target.split('#');
  const file = posix.normalize(posix.join('docs', path));
  const page = file.match(/^docs\/([^/]+)\.md$/)?.[1];
  if (page && published.includes(page)) return `/${page}/${hash ? `#${hash}` : ''}`;
  if (isImage) return `./${posix.relative('docs', file)}`;
  return `${REPO}/blob/main/${file}${hash ? `#${hash}` : ''}`;
}

// Runs `change` on the text outside code blocks and inline code.
function outsideCode(body, change) {
  let fence = '';
  const out = [];
  let text = [];
  const flush = () => {
    if (!text.length) return;
    const code = [];
    const held = text.join('\n').replace(/(`+)(?!`)[\s\S]*?[^`]\1(?!`)/g, (c) => `\u0000${code.push(c) - 1}\u0000`);
    out.push(change(held).replace(/\u0000(\d+)\u0000/g, (_, i) => code[i]));
    text = [];
  };
  for (const line of body.split('\n')) {
    const mark = line.match(/^\s*(`{3,}|~{3,})(.*)$/);
    if (fence) {
      out.push(line);
      if (mark && mark[1][0] === fence[0] && mark[1].length >= fence.length && !mark[2].trim()) fence = '';
    } else if (mark) {
      flush();
      fence = mark[1];
      out.push(line);
    } else text.push(line);
  }
  flush();
  return out.join('\n');
}

export function convert(page, source, published) {
  const heading = source.match(/^\s*# (.+)\n/);
  if (!heading) throw new Error(`docs/${page}.md must start with a "# Title" line`);
  const images = [];
  let body = outsideCode(source.slice(heading[0].length), (text) =>
    boxes(text).replace(/(!?)\[((?:[^\][]|\[[^\]]*\])*)\]\(([^)\s]+)\)/g, (_, bang, label, target) => {
      const to = link(target, published, bang === '!');
      if (bang && to.startsWith('./')) images.push(to.slice(2));
      return `${bang}[${label}](${to})`;
    }));
  const front = {
    title: plain(heading[1]),
    description: describe(body),
    editUrl: `${REPO}/edit/main/docs/${page}.md`,
  };
  const yaml = Object.entries(front).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join('\n');
  const mdx = body.includes(CAROUSEL);
  if (mdx) {
    body = `\nimport Carousel from '../../components/Carousel.astro';\n${body.replace(CAROUSEL, '<Carousel />')}`;
  }
  return { name: `${page}.${mdx ? 'mdx' : 'md'}`, text: `---\n${yaml}\n---\n${body}`, images };
}

export function sync() {
  rmSync(OUT, { recursive: true, force: true });
  mkdirSync(OUT, { recursive: true });
  for (const page of pages) {
    const source = join(DOCS, `${page}.md`);
    if (!existsSync(source)) throw new Error(`pages.mjs lists "${page}" but docs/${page}.md does not exist`);
    const { name, text, images } = convert(page, readFileSync(source, 'utf8'), pages);
    writeFileSync(join(OUT, name), text);
    for (const image of images) cpSync(join(DOCS, image), join(OUT, image));
  }
  const left = readdirSync(DOCS).filter((f) => f.endsWith('.md') && !pages.includes(f.slice(0, -3)));
  console.log(`docs: ${pages.length} pages.${left.length ? ` Not published (not in pages.mjs): ${left.join(', ')}` : ''}`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) sync();
