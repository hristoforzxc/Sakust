// The course website and the offline reader share the same source examples.
const keywords = new Set('func pub import let var return if else while for in break continue struct enum match extern defer true false'.split(' '));

export function highlight(text, escape, prefix = '') {
    const code = /\/\/[^\r\n]*|\/\*|\bf"|""".*?(?:"""|$)|"(?:[^"\\\r\n]|\\[^\r\n])*"?|[A-Za-z_]\w*|\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?|./suy;
    const literal = /(?:[^{}"\\\r\n]|\\[^\r\n]|\{\{|\}\})+|./suy;
    // One entry per f-string. null denotes literal text, a number counts
    // braces inside its current expression (Map and struct literals).
    const frames = [];
    let html = '';
    for (let i = 0; i < text.length;) {
        const top = frames.length - 1;
        const pattern = frames[top] === null ? literal : code;
        pattern.lastIndex = i;
        let token = pattern.exec(text)[0];
        let type = '';
        if (token === '\n' || token === '\r') {
            frames.length = 0;
        } else if (pattern === literal) {
            if (token === '{') {
                frames[top] = 0;
                type = 'keyword';
            } else {
                if (token === '"') frames.pop();
                type = 'string';
            }
        } else if (token === 'f"') {
            frames.push(null);
            type = 'string';
        } else if (frames.length && token === '{') {
            frames[top]++;
        } else if (frames.length && token === '}') {
            if (frames[top] === 0) {
                frames[top] = null;
                type = 'keyword';
            } else {
                frames[top]--;
            }
        } else if (token === '/*') {
            const rest = frames.length ? /[^\r\n]*?(?:\*\/|(?=[\r\n]|$))/y : /[\s\S]*?(?:\*\/|$)/y;
            rest.lastIndex = i + 2;
            token += rest.exec(text)[0];
            type = 'comment';
        } else {
            type = token.startsWith('//') ? 'comment' : token.startsWith('"') ? 'string' :
                keywords.has(token) ? 'keyword' : /^[A-Z]/.test(token) ? 'type' : /^\d/.test(token) ? 'number' : '';
        }
        html += type ? '<span class="' + prefix + type + '">' + escape(token) + '</span>' : escape(token);
        i += token.length;
    }
    return html;
}
