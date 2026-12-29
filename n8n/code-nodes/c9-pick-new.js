// [C9] Pick New Messages: conversations from a travel sender, active in the last few
// days, whose subject looks like a booking or a change, and not handled yet.
// A conversation is keyed by id + last activity, so a later email in the same thread
// (a schedule change) is handled again; the same activity never twice.
const store = c9Store();
store.c9Done = store.c9Done || {};
const now = Date.now();
const since = now - C9_LOOKBACK_DAYS * 86400000;
const seen = {};
const out = [];
const senders = c9Safe('Travel Senders');
c9Safe('Missive Search').forEach((resp, i) => {
  const domain = String((senders[i] || {}).domain || '');
  for (const c of (resp && Array.isArray(resp.conversations) ? resp.conversations : [])) {
    if (!c || !c.id || seen[c.id]) continue;
    seen[c.id] = true;
    const activity = Number(c.last_activity_at || 0) * 1000;
    if (!(activity >= since)) continue;
    const subject = String(c.latest_message_subject || c.subject || '');
    if (!C9_SUBJECT_RE.test(subject)) continue;
    if (C9_DOMAIN_SUBJECT[domain] && !C9_DOMAIN_SUBJECT[domain].test(subject)) continue;
    const authors = Array.isArray(c.authors) ? c.authors.map(a => String((a && a.address) || '').toLowerCase()).filter(Boolean) : [];
    if (authors.length && !authors.some(c9SenderOk)) continue;
    const key = c.id + ':' + (c.last_activity_at || '');
    if (store.c9Done[key]) continue;
    out.push({ json: { conversationId: c.id, subject, key, url: 'https://mail.missiveapp.com/#inbox/conversations/' + c.id } });
  }
});
return out;
