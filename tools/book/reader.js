const byId = id => document.getElementById(id);
const pages = [...document.querySelectorAll('article')];
const query = byId('query');
const menu = byId('menu');
const hits = byId('hits');
const nav = document.querySelector('nav');
const mobile = matchMedia('(max-width: 54rem)');
const sections = [];
for (const page of pages) {
    let section;
    for (const node of page.children) {
        if (/^H[1-6]$/.test(node.tagName)) {
            section = {name: page.dataset.label, id: node.id, text: ''};
            sections.push(section);
        }
        if (!section || node.tagName === 'FOOTER') continue;
        section.text += (node.querySelector('pre') || node).textContent.replace(/\s+/g, ' ') + ' ';
    }
}

function panel(open) {
    document.body.classList.toggle('open', open && mobile.matches);
    menu.setAttribute('aria-expanded', String(open && mobile.matches));
    byId('content').inert = open && mobile.matches;
}

function route() {
    let key;
    try { key = decodeURIComponent(location.hash.slice(1)); } catch { key = ''; }
    const target = byId(key);
    const page = target?.closest('article') || pages[0];
    for (const article of pages) article.hidden = article !== page;
    for (const link of nav.querySelectorAll('a')) {
        if (link.hash === '#' + page.id) link.setAttribute('aria-current', 'page');
        else link.removeAttribute('aria-current');
    }
    document.title = page.dataset.label + ' · Sakust';
    panel(false);
    const active = nav.querySelector('[aria-current]');
    if (!nav.hidden && !mobile.matches) active.scrollIntoView({block: 'nearest'});
    if (target && target !== page && target.closest('article')) target.scrollIntoView();
    else window.scrollTo(0, 0);
    if (location.hash) {
        const heading = target?.closest('article') && target !== page ? target : page.querySelector('h1');
        heading.tabIndex = -1;
        heading.focus({preventScroll: true});
    }
}

function search() {
    const term = query.value.trim().toLowerCase();
    hits.replaceChildren();
    nav.hidden = !!term;
    hits.hidden = !term;
    byId('side').scrollTop = 0;
    byId('count').textContent = '';
    if (!term) return;
    let n = 0;
    for (const {id, name, text} of sections) {
        const i = text.toLowerCase().indexOf(term);
        if (i < 0) continue;
        const link = document.createElement('a');
        link.href = '#' + id;
        link.append(name);
        const line = document.createElement('span');
        const match = document.createElement('mark');
        match.textContent = text.slice(i, i + term.length);
        line.append(i > 35 ? '…' + text.slice(i - 35, i) : text.slice(0, i), match,
            text.slice(i + term.length, i + term.length + 62), text.length > i + term.length + 62 ? '…' : '');
        link.append(line);
        hits.append(link);
        n++;
    }
    byId('count').textContent = n ? `Найдено разделов: ${n}` : 'Совпадений нет. Попробуй другое слово.';
}

menu.onclick = () => {
    const open = !document.body.classList.contains('open') || !hits.hidden;
    query.value = '';
    search();
    panel(open);
    if (open) nav.querySelector('[aria-current]').scrollIntoView({block: 'nearest'});
};
mobile.onchange = () => panel(false);
query.onfocus = () => panel(true);
query.oninput = () => { panel(true); search(); };
document.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
        query.value = '';
        search();
        panel(false);
        if (mobile.matches) menu.focus();
    } else if (event.key === 'Enter' && event.target === query && hits.firstChild) {
        hits.firstChild.click();
    }
});
document.addEventListener('click', async event => {
    // Chrome may navigate away from a file:// page for a sibling .sak file,
    // even with the download attribute. Save the verified example itself.
    const source = event.target.closest('figcaption a[download]');
    if (source && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        event.preventDefault();
        const saved = document.createElement('a');
        const code = source.closest('figure').querySelector('code').textContent;
        saved.href = URL.createObjectURL(new Blob([code], {type: 'application/octet-stream'}));
        saved.download = source.getAttribute('href').split('/').pop();
        saved.click();
        setTimeout(() => URL.revokeObjectURL(saved.href), 10000);
        return;
    }
    const link = event.target.closest('a[href^="#"]');
    if (link && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        if (link.classList.contains('skip')) {
            event.preventDefault();
            panel(false);
            byId('content').focus({preventScroll: true});
            return;
        }
        if (link.hash === location.hash) { event.preventDefault(); route(); }
    }
    const button = event.target.closest('figcaption button');
    if (!button) return;
    const code = button.closest('figure').querySelector('code');
    try {
        await navigator.clipboard.writeText(code.textContent);
        button.textContent = 'Скопировано';
    } catch {
        window.getSelection().selectAllChildren(code);
        button.textContent = 'Выделено · Ctrl+C';
    }
    setTimeout(() => { button.textContent = 'Копировать'; }, 2200);
});
window.addEventListener('hashchange', route);
route();
