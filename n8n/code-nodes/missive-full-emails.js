// [C5] [C6] Read Full Emails. Missive's conversation list returns only a short preview of each
// email (about 140 characters); the full body comes from Get a Message. This puts the full
// text, without HTML, where the preview was, so every later step reads the whole email.
// Newest first, as Missive sends them. Long emails are shortened, older ones more.
const got = (($input.first() || {}).json || {}).messages;
const full = Array.isArray(got) ? got : (got && got.id ? [got] : []);   // one id returns an object, several an array
function plain(html) {
  return String(html || '')
    .replace(/<!--[\s\S]*?-->/g, ' ').replace(/<(style|script|head|title)\b[\s\S]*?<\/\1>/gi, ' ')
    .replace(/<br\s*\/?>/gi, '\n').replace(/<\/(p|div|tr|li|h\d|blockquote)>/gi, '\n').replace(/<[a-z!\/][^>]*>/gi, ' ')
    .replace(/&nbsp;/gi, ' ').replace(/&lt;/gi, '<').replace(/&gt;/gi, '>').replace(/&quot;/gi, '"')
    .replace(/&#(\d+);/g, (x, d) => { try { return String.fromCodePoint(Number(d)); } catch (e) { return ' '; } })
    .replace(/&#x([0-9a-f]+);/gi, (x, h) => { try { return String.fromCodePoint(parseInt(h, 16)); } catch (e) { return ' '; } })
    .replace(/&amp;/gi, '&')
    .replace(/[\u034f\u200b-\u200d\u00ad\ufeff]/g, '').replace(/[ \t\u00a0]+/g, ' ').replace(/ *\n */g, '\n').replace(/\n{3,}/g, '\n\n').trim();
}
const messages = full.slice().sort((a, b) => Number(b.delivered_at || 0) - Number(a.delivered_at || 0)).map((m, i) => {
  const text = plain(m.body) || String(m.preview || '');
  const cap = i === 0 ? 8000 : 2000;
  return Object.assign({}, m, { body: '', preview: text.length > cap ? text.slice(0, cap) + '\n[the rest of this email is left out]' : text });
});
return [{ json: { messages }, pairedItem: { item: 0 } }];
