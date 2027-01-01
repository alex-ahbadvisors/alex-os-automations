// [C9] Pick New Messages: travel conversations whose subject looks like a booking or a
// change, and not handled yet. Two ways in: the one conversation the Missive rule sent
// (Missive Travel Rule), or the daily catch-up search (Missive Search), which also keeps
// to the last few days. Both go through the same sender and subject checks.
// A conversation is keyed by id + last activity, so a later email in the same thread
// (a schedule change) is handled again. The message itself is remembered too (Mark Done),
// so the catch-up never repeats an email the rule already handled.
const store = c9Store();
store.c9Done = store.c9Done || {};
const now = Date.now();
const since = now - C9_LOOKBACK_DAYS * 86400000;
const seen = {};
const out = [];
function take(c, domain, authors, subject, stamp) {
  if (!C9_SUBJECT_RE.test(subject)) return;
  if (C9_DOMAIN_SUBJECT[domain] && !C9_DOMAIN_SUBJECT[domain].test(subject)) return;
  if (authors.length && !authors.some(c9SenderOk)) return;
  const key = c.id + ':' + stamp;
  if (store.c9Done[key]) return;
  out.push({ json: { conversationId: c.id, subject, key, url: 'https://mail.missiveapp.com/#inbox/conversations/' + c.id } });
}
const addr = list => (Array.isArray(list) ? list : []).map(a => String((a && a.address) || '').toLowerCase()).filter(Boolean);
const hook = c9Safe('Missive Travel Rule');
if (hook.length) {
  const body = hook[0].body || {};
  const c = body.conversation || {}, m = body.message || body.latest_message || {};   // a rule sends `message` (run 100133)
  // The id goes into a Missive URL, so only a plain id is accepted.
  if (/^[0-9a-f-]{20,60}$/i.test(String(c.id || ''))) {
    const from = String(((m.from_field) || {}).address || '').toLowerCase();
    const authors = from ? [from] : addr(c.authors);
    const domain = authors.map(c9DomainOf).find(Boolean) || '';
    // A known sender only: "ends with ba.com" in a rule would also match alibaba.com.
    if (domain) take(c, domain, authors, String(m.subject || c.latest_message_subject || c.subject || ''), String(m.id || c.last_activity_at || ''));
  }
  return out;
}
const senders = c9Safe('Travel Senders');
c9Safe('Missive Search').forEach((resp, i) => {
  const domain = String((senders[i] || {}).domain || '');
  for (const c of (resp && Array.isArray(resp.conversations) ? resp.conversations : [])) {
    if (!c || !c.id || seen[c.id]) continue;
    seen[c.id] = true;
    if (!(Number(c.last_activity_at || 0) * 1000 >= since)) continue;
    take(c, domain, addr(c.authors), String(c.latest_message_subject || c.subject || ''), String(c.last_activity_at || ''));
  }
});
return out;
