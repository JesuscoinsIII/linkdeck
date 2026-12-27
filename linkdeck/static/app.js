// Shared behaviour for every page.
//
//   <button data-post="/url" data-out="id">   POST, show the JSON reply's `output` in #id
//   <button data-get="/url"  data-out="id">   same with GET
//   data-text="id"                            send {text: value of #id} as the JSON body
//
// Replies are JSON: {ok: true|false, output: "text for the person"}.

async function linkdeckCall(url, method, body) {
  const opts = {method, headers: {Accept: 'application/json'}};
  if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  try {
    const r = await fetch(url, opts);
    if (r.status === 401) { location.href = '/login?next=' + encodeURIComponent(location.pathname); return {ok: false, output: 'Sign in first.'}; }
    return await r.json();
  } catch (e) {
    return {ok: false, output: 'No answer from the computer: ' + e.message};
  }
}

document.addEventListener('click', async ev => {
  const btn = ev.target.closest('[data-post],[data-get]');
  if (!btn || btn.disabled) return;
  const out = document.getElementById(btn.dataset.out);
  const method = btn.dataset.post ? 'POST' : 'GET';
  let body;
  if (btn.dataset.text) body = {text: document.getElementById(btn.dataset.text).value};
  btn.disabled = true; btn.classList.add('busy');
  if (out) { out.hidden = false; out.className = out.className.replace(/ ?(is-ok|is-bad)/g, ''); out.textContent = 'Working…'; }
  const j = await linkdeckCall(btn.dataset.post || btn.dataset.get, method, body);
  if (out) { out.textContent = j.output || (j.ok ? 'Done.' : 'Failed.'); out.classList.add(j.ok ? 'is-ok' : 'is-bad'); }
  btn.disabled = false; btn.classList.remove('busy');
});
