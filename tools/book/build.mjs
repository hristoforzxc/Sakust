// Build a file:// reader. The installed Node modules stay on the build machine.
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { posix, resolve } from 'node:path';
import { marked, Renderer } from 'marked';

const root = resolve(process.argv[2]);
const read = name => readFileSync(resolve(root, name), 'utf8').replaceAll('\r\n', '\n');
const asset = name => readFileSync(new URL(name, import.meta.url), 'utf8');
const index = read('src/course/README.md');
const chapters = readdirSync(resolve(root, 'src/course')).filter(n => /^\d\d-.*\.md$/.test(n)).sort();
const labels = new Map(Array.from(index.matchAll(/^\| \[(\d\d)\. (.+?)\]\((.+?\.md)\)/gm),
    ([, num, title, file]) => [file, { num, title: title.replaceAll('`', '') }]));
const pages = [
    ['intro', 'course/README.md', 'Оглавление'],
    ...chapters.map(file => ['ch' + labels.get(file).num, 'course/' + file, labels.get(file).title]),
    ['reference', 'docs/reference.ru.md', 'Справочник'],
    ['compare', 'docs/comparison.ru.md', 'Сравнение языков'],
    ['readme', 'README.md', 'README · English'],
    ['bench', 'benchmarks/README.md', 'Измерения · English'],
];
const ids = new Map(pages.map(([id, file]) => [file, id]));
const anchors = new Set(ids.values());
const references = new Set();
const solutions = new Set();
const escape = s => s.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const slug = s => s.toLowerCase().replace(/[^\p{L}\p{N}_ -]/gu, '').replaceAll(' ', '-');
const keywords = new Set('func pub import let var return if else while for in break continue struct enum match extern defer true false'.split(' '));
function highlight(text) {
    const tokens = /\/\/[^\n]*|"(?:[^"\\\n]|\\.)*"|\b[A-Za-z_]\w*\b|\b\d+(?:\.\d+)?\b|[\s\S]/g;
    return Array.from(text.matchAll(tokens), ([t]) => {
        const type = t.startsWith('//') ? 'comment' : t.startsWith('"') ? 'string' :
            keywords.has(t) ? 'keyword' : /^[A-Z]/.test(t) ? 'type' : /^\d/.test(t) ? 'number' : '';
        return type ? `<span class="${type}">${escape(t)}</span>` : escape(t);
    }).join('');
}

function render([id, file, title], position) {
    let number = 0;
    const renderer = new Renderer();
    renderer.html = ({text}) => text.startsWith('<!--') ? '' : escape(text);
    renderer.heading = function ({tokens, depth, text}) {
        const base = `${id}--${slug(text)}`;
        let name = base;
        for (let i = 1; anchors.has(name); i++) name = `${base}-${i}`;
        anchors.add(name);
        return `<h${depth} id="${name}">${this.parser.parseInline(tokens)}</h${depth}>\n`;
    };
    renderer.link = function (token) {
        const text = this.parser.parseInline(token.tokens);
        if (/^https?:\/\//.test(token.href)) {
            return `<a href="${escape(token.href)}" target="_blank" rel="noopener noreferrer" title="Внешний сайт">${text} ↗</a>`;
        }
        const [url, hash] = token.href.split('#');
        const target = url ? posix.join(posix.dirname(file), url) : file;
        if (target.startsWith('../') || !existsSync(resolve(root, 'src', target))) {
            throw Error(`${file}: invalid link ${token.href}`);
        }
        if (!ids.has(target)) return `<a href="src/${escape(target)}">${text}</a>`;
        const key = ids.get(target) + (hash ? '--' + hash : '');
        references.add(key);
        return `<a href="#${escape(key)}">${text}</a>`;
    };
    renderer.image = function ({href, title, text}) {
        const target = posix.join(posix.dirname(file), href);
        if (/^https?:\/\//.test(href) || target.startsWith('../') || !existsSync(resolve(root, 'src', target))) {
            throw Error(`${file}: invalid image ${href}`);
        }
        const caption = title ? ` title="${escape(title)}"` : '';
        return `<img class="doc-img" src="src/${escape(target)}" alt="${escape(text || '')}"${caption}>`;
    };
    renderer.code = function ({text, lang}) {
        const sakust = lang === 'sakust';
        let label = escape(lang === 'text' ? 'Вывод' : lang || 'Текст');
        if (sakust && id.startsWith('ch')) {
            const name = `${posix.basename(file, '.md')}-${++number}.sak`;
            if (read(`solutions/${name}`) !== text + '\n') throw Error(`Solution differs: ${name}`);
            solutions.add(name);
            label = `<a download href="solutions/${name}">${name} ↓</a>`;
        }
        return `<figure><figcaption>${label}<button type="button">Копировать</button></figcaption>` +
            `<pre tabindex="0"><code class="language-${escape(lang || 'text')}">${sakust ? highlight(text) : escape(text)}\n</code></pre></figure>`;
    };
    renderer.table = function (token) {
        return `<div tabindex="0" class="table">${Renderer.prototype.table.call(this, token)}</div>`;
    };
    const html = marked.parse(read('src/' + file), {renderer, async: false});
    const neighbor = offset => {
        const next = pages[position + offset];
        if (!next) return '';
        return `<a href="#${next[0]}" rel="${offset > 0 ? 'next' : 'prev'}">` +
               `${offset > 0 ? 'Далее →' : '← Назад'}<br>${escape(next[2])}</a>`;
    };
    return `<article id="${id}" data-label="${escape(title)}" ${position ? 'hidden' : ''}>
        <div class="meta"><span>${id.startsWith('ch') ? 'Глава ' + position + ' / ' + chapters.length : 'Sakust · Документация'}</span>
        <a href="src/${file}">Исходный Markdown</a></div>${html}
        <footer>${neighbor(-1)}${neighbor(1)}</footer></article>`;
}

const articles = pages.map(render).join('\n');
for (const ref of references) if (!anchors.has(ref)) throw Error(`Unknown heading: ${ref}`);
if (solutions.size !== readdirSync(resolve(root, 'solutions')).filter(n => n.endsWith('.sak')).length) {
    throw Error('Unlinked solution files');
}
const academy = existsSync(resolve(root, 'academy/index.html'))
    ? '<a href="academy/index.html">Практикум и тренажёр →</a>' : '';
const nav = pages.map(([id, , title], i) => {
    const section = i === 1 ? 'Курс' : id === 'reference' ? 'Материалы' : '';
    const number = id.startsWith('ch') ? `<span>${id.slice(2)}</span>` : '';
    return (section ? `<h2>${section}</h2>` : '') + `<a href="#${id}">${number}${escape(title)}</a>`;
}).join('');
const version = read('src/sakust/_version.py').match(/__version__ = "([\d.]+)"/)[1];
writeFileSync(resolve(root, 'index.html'), `<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sakust · Курс</title><link rel="icon" type="image/svg+xml" href="src/assets/sakust-avatar.svg"><style>${asset('reader.css')}</style></head><body>
<a class="skip" href="#content">К тексту</a>
<header><a href="#intro" class="brand"><img src="src/assets/sakust-avatar.svg" alt="" width="34" height="34"> Sakust <small>${version}</small></a>
<button id="menu" aria-controls="side" aria-expanded="false">Главы</button>
<input id="query" type="search" aria-label="Поиск по книге" placeholder="Поиск по книге" autocomplete="off">
<span class="stats">Глав: ${chapters.length} · Решений: ${solutions.size}</span></header>
<aside id="side"><nav aria-label="Разделы книги">${academy}${nav}</nav><div id="hits" hidden></div><p role="status" id="count"></p></aside>
<main id="content" tabindex="-1">${articles}</main>
<script>${asset('reader.js')}</script></body></html>`);
console.log(`PASS offline book: ${pages.length} pages, ${solutions.size} checked solutions, ${references.size} internal destinations`);
