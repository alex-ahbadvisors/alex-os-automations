// [C9] Build Extraction Input: the newest message in the thread from a travel sender,
// as plain text for the extractor.
const conv = c9First('Each Travel Email');
// Get a Message returns one email as an object, several as an array.
const got = (($input.first() || {}).json || {}).messages;
const msgs = Array.isArray(got) ? got : (got && got.id ? [got] : []);
const fromTravel = m => {
  const a = String(((m && m.from_field) || {}).address || '').toLowerCase();
  return C9_DOMAINS.some(d => a.endsWith('@' + d) || a.endsWith('.' + d));
};
const sorted = msgs.slice().sort((a, b) => Number(b.delivered_at || 0) - Number(a.delivered_at || 0));
const m = sorted.find(x => fromTravel(x) && c9SenderOk(((x.from_field) || {}).address)) || sorted.find(fromTravel) || sorted[0] || {};
const text = ('Subject: ' + String(m.subject || conv.subject || '') + '\nFrom: ' + String(((m.from_field) || {}).address || '') +
  '\nSent: ' + (m.delivered_at ? new Date(Number(m.delivered_at) * 1000).toISOString() : '') + '\n\n' +
  c9StripHtml(m.body || m.preview || '')).slice(0, 15000);
return [{ json: { conversationId: conv.conversationId || '', key: conv.key || '', url: conv.url || '', messageId: m.id || '',
  alreadyDone: !!(m.id && (c9Store().c9DoneMsgs || {})[m.id]),
  subject: String(m.subject || conv.subject || ''), text, hasMessage: !!m.id,
  from: String(((m.from_field) || {}).address || '').toLowerCase(),
  senderOk: c9SenderOk(((m.from_field) || {}).address),
  sentIso: m.delivered_at ? new Date(Number(m.delivered_at) * 1000).toISOString() : new Date().toISOString() } }];
