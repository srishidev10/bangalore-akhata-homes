// "Check this home": answers go in localStorage and papers in IndexedDB.
// Nothing here is sent anywhere; both stay in this browser.
(() => {
  const TYPES = ['application/pdf', 'image/jpeg', 'image/png', 'image/webp'];
  const MAX = 20 * 1024 * 1024;
  // Checks that should stop a purchase until they are resolved.
  const STOP = new Set(['khata', 'oc', 'loan', 'deeds', 'ec', 'plan', 'bank']);
  const items = [...document.querySelectorAll('#ask li')].map(li => ({
    key: li.dataset.k, text: li.textContent, group: li.closest('ul').previousElementSibling.textContent,
  }));

  const read = () => { try { return JSON.parse(localStorage.getItem('checks')) || {}; } catch { return {}; } };
  const write = all => { try { localStorage.setItem('checks', JSON.stringify(all)); return true; } catch { return false; } };

  const db = () => new Promise((ok, no) => {
    const r = indexedDB.open('home-papers', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('files', { keyPath: 'id', autoIncrement: true }).createIndex('home', 'home');
    r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error);
  });
  const run = async (mode, work) => {
    const d = await db();
    try {
      return await new Promise((ok, no) => {
        const t = d.transaction('files', mode), q = work(t.objectStore('files'));
        t.oncomplete = () => ok(q.result); t.onerror = t.onabort = () => no(t.error);
      });
    } finally { d.close(); }
  };
  const filesOf = home => run('readonly', s => s.index('home').getAll(home));

  const box = document.createElement('dialog');
  box.id = 'check';
  document.body.append(box);
  // The event can arrive after the panel was opened again; leave the new one alone.
  box.addEventListener('close', () => { if (!box.open) { box.replaceChildren(); draw(); } });

  const shut = () => { box.close(); draw(); };
  const button = (label, fn) => { const b = el('button', label); b.type = 'button'; b.onclick = fn; return b; };
  const title = h => `${h.bhk}BHK · ₹${h.latest?.price_lakh || h.price_lakh}L · ${h.society ? h.society + ', ' : ''}${h.area}`;

  function verdict(a) {
    const bad = items.filter(i => a[i.key]?.s === 'bad'), ok = items.filter(i => a[i.key]?.s === 'ok');
    const stop = bad.filter(i => STOP.has(i.key)), open = items.filter(i => STOP.has(i.key) && !a[i.key]?.s);
    const line = stop.length ? `Do not pay yet: ${stop.length} serious problem${stop.length > 1 ? 's' : ''}.`
      : open.length ? `Not ready: ${open.length} key check${open.length > 1 ? 's' : ''} still to do.`
      : bad.length ? 'Key checks are fine, but some problems need an answer.' : 'Key checks are fine. Have a lawyer confirm them.';
    return { line, bad, ok, stop, left: items.length - bad.length - ok.length };
  }

  function summary(h, a, files) {
    const v = verdict(a), row = i => `- ${i.text}${a[i.key]?.n ? ` (note: ${a[i.key].n})` : ''}`;
    const part = (name, list) => list.length ? `\n${name}:\n${list.map(row).join('\n')}\n` : '';
    return `Please check this Bangalore home for me before I buy it.\n${title(h)}\nListing: ${h.url}\n`
      + `Listing says: khata ${h.khata}; occupancy certificate ${h.oc}; water ${h.water}; ${h.sqft} sq ft\n${v.line}\n`
      + part('Problems', v.bad) + part('Looks fine', v.ok) + part('Not checked yet', items.filter(i => !a[i.key]?.s))
      + (files.length ? `\nPapers I have: ${files.map(f => f.name).join(', ')}\n` : '');
  }

  window.checkProgress = id => {
    const a = read()[id];
    if (!a) return '';
    const v = verdict(a), done = v.ok.length + v.bad.length;
    return done ? ` (${done}/${items.length}${v.bad.length ? `, ${v.bad.length} problem${v.bad.length > 1 ? 's' : ''}` : ''})` : '';
  };

  window.openCheck = async h => {
    const answers = read()[h.id] || {};
    const save = () => {
      const all = read();
      if (Object.keys(answers).length) all[h.id] = answers; else delete all[h.id];
      if (!write(all)) msg.textContent = 'This browser is blocking storage, so your answers will not be kept.';
      const v = verdict(answers);
      result.textContent = `${v.line} ${v.ok.length} fine, ${v.bad.length} problems, ${v.left} left.`;
      result.className = 'warn';
    };
    const result = el('p'), msg = el('p', '', 'bad'), list = el('ul'), body = el('div');
    result.setAttribute('role', 'status');
    let group = '';
    for (const i of items) {
      if (i.group !== group) body.append(el('h3', group = i.group));
      const row = el('div', null, 'ck'), pick = el('select'), note = el('input');
      for (const [v, t] of [['', 'Not checked'], ['ok', 'Fine'], ['bad', 'Problem']]) { const o = el('option', t); o.value = v; pick.append(o); }
      pick.value = answers[i.key]?.s || ''; pick.setAttribute('aria-label', i.text);
      note.placeholder = 'Note'; note.maxLength = 200; note.value = answers[i.key]?.n || ''; note.setAttribute('aria-label', 'Note: ' + i.text);
      const set = () => {
        const n = note.value.trim();
        if (pick.value || n) answers[i.key] = { s: pick.value, n }; else delete answers[i.key];
        row.dataset.s = pick.value; save();
      };
      pick.onchange = note.onchange = set; row.dataset.s = pick.value;
      row.append(el('p', i.text + (STOP.has(i.key) ? ' (key check)' : '')), pick, note); body.append(row);
    }

    let files = [];
    const showFiles = async () => {
      try { files = await filesOf(h.id); } catch { msg.textContent = 'This browser cannot store files here (private window?).'; }
      list.replaceChildren(...files.map(f => {
        const li = el('li', f.name + ' ');
        li.append(button('Open', () => {
          const u = URL.createObjectURL(new Blob([f.data], { type: TYPES.includes(f.type) ? f.type : 'application/octet-stream' }));
          window.open(u, '_blank', 'noopener'); setTimeout(() => URL.revokeObjectURL(u), 60000);
        }), ' ', button('Delete', async () => {
          if (confirm(`Delete ${f.name} from this browser?`)) { await run('readwrite', s => s.delete(f.id)); showFiles(); }
        }));
        return li;
      }));
    };
    const input = el('input'); input.type = 'file'; input.multiple = true; input.accept = TYPES.join(','); input.id = 'papers';
    input.onchange = async () => {
      const skipped = []; msg.textContent = '';
      for (const f of input.files) {
        if (!TYPES.includes(f.type) || f.size > MAX) { skipped.push(f.name); continue; }
        try { const data = await f.arrayBuffer(); await run('readwrite', s => s.add({ home: h.id, name: f.name, type: f.type, data })); }
        catch { skipped.push(f.name); }
      }
      if (skipped.length) msg.textContent = `Not added: ${skipped.join(', ')}. Use PDF or photos under 20 MB.`;
      input.value = ''; showFiles();
    };
    const label = el('label', 'Add papers (PDF or photo): '); label.append(input);

    const copy = button('Copy summary for Claude', async () => {
      const text = summary(h, answers, files);
      try { await navigator.clipboard.writeText(text); copy.textContent = 'Copied'; setTimeout(() => copy.textContent = 'Copy summary for Claude', 2000); }
      catch { const t = el('textarea'); t.value = text; t.rows = 8; copy.after(t); t.select(); }
    });
    const clear = button('Clear answers', () => {
      if (!confirm('Clear all answers for this home? Papers are kept.')) return;
      for (const k in answers) delete answers[k];
      save(); shut();
    });
    const actions = el('p', null, 'acts'); actions.append(copy, clear, button('Close', shut));

    box.replaceChildren(el('h2', title(h)), result, actions, msg, el('h3', 'Papers'), label, list,
      el('p', 'Papers and answers stay in this browser. They are not uploaded, and nothing is checked automatically. For a proper review, paste the summary into your Claude chat and attach the papers there, with Aadhaar, PAN and bank numbers hidden.', 'mut'), body);
    save(); msg.textContent = msg.textContent || ''; box.showModal(); box.scrollTop = 0; showFiles();
  };
})();
