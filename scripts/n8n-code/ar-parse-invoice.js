// AR invoice parser for [F2] AR (QuickBooks invoice email -> ClickUp).
// Deterministic; no LLM. Embedded into the n8n Code node by
// scripts/build-ar-workflow.py (everything between the BEGIN/END markers).
// Never returns the email body: QuickBooks invoice emails carry bank details.

// BEGIN-PARSER
function arToIso(mdy) {
  const m = String(mdy || '').match(/(\d{1,2})\/(\d{1,2})\/(\d{4})/);
  if (!m) return '';
  return m[3] + '-' + m[1].padStart(2, '0') + '-' + m[2].padStart(2, '0');
}

function arMoney(s) {
  if (!s) return null;
  const n = Number(String(s).replace(/[$,\s]/g, ''));
  return Number.isFinite(n) ? n : null;
}

function arStripHtml(html) {
  return String(html || '')
    .replace(/<br\s*\/?>/gi, '\n').replace(/<\/(p|div|tr|li|h\d)>/gi, '\n')
    .replace(/<a\s[^>]*href="([^"]+)"[^>]*>/gi, ' $1 ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&#36;/g, '$')
    .replace(/[ \t]+/g, ' ');
}

const AR_SENDERS = ['alex@ahbadvisors.com', 'quickbooks@notification.intuit.com'];

function arParseInvoice(input) {
  const subject = String(input.subject || '').trim();
  const from = String(input.from || '').toLowerCase().trim();
  const body = arStripHtml(input.bodyHtml || input.body || '');
  const pdf = String(input.pdfText || '');
  const pdfName = String(input.pdfName || '');

  if (/^(re|fwd?|aw)\s*:/i.test(subject)) return { skip: true, reason: 'reply or forward' };
  if (!AR_SENDERS.includes(from)) return { skip: true, reason: 'sender is not QuickBooks/AHB' };

  let invoiceNumber = '';
  let m = subject.match(/invoice\s*#?\s*(\d{3,})/i);
  if (m) invoiceNumber = m[1];
  if (!invoiceNumber) { m = pdfName.match(/Invoice_(\d{3,})_from/i); if (m) invoiceNumber = m[1]; }
  if (!invoiceNumber) { m = pdf.match(/INVOICE\s*(?:NO\.?|#)\s*(\d{3,})/i); if (m) invoiceNumber = m[1]; }
  if (!invoiceNumber) return { skip: true, reason: 'no invoice number' };

  let amount = null;
  m = body.match(/BALANCE DUE\s*\$?\s*([\d,]+\.\d{2})/i) || pdf.match(/BALANCE DUE\s*\$?\s*([\d,]+\.\d{2})/i)
    || body.match(/Total\s*\$\s*([\d,]+\.\d{2})/i) || pdf.match(/TOTAL\s*\$?\s*([\d,]+\.\d{2})/i);
  if (m) amount = arMoney(m[1]);

  let customer = '';
  m = pdf.match(/BILL TO\s*\n?\s*([^\n]+)/i);
  if (m) customer = m[1].trim();
  if (!customer) { m = body.match(/Dear\s+([^,\n]{2,80}),/); if (m) customer = m[1].trim(); }

  let dueDate = '';
  m = pdf.match(/DUE DATE\s*:?\s*(\d{1,2}\/\d{1,2}\/\d{4})/i);
  if (m) dueDate = arToIso(m[1]);

  let invoiceDate = '';
  m = pdf.match(/(?<!DUE )\bDATE\s*:?\s*(\d{1,2}\/\d{1,2}\/\d{4})/i);
  if (m) invoiceDate = arToIso(m[1]);
  if (!invoiceDate && input.sentAt) invoiceDate = String(input.sentAt).slice(0, 10);

  let invoiceLink = '';
  m = body.match(/(https:\/\/connect\.intuit\.com\/[^\s)|"<>]+)/i);
  if (m) invoiceLink = m[1];

  const reimbursable = /reimburs/i.test(body) || /reimburs/i.test(pdf);

  return {
    skip: false,
    invoiceNumber,
    amount,
    customer,
    dueDate,
    invoiceDate,
    invoiceLink,
    receivableType: reimbursable ? 'reimbursable' : 'fee',
    missing: ['amount', 'customer', 'dueDate'].filter(k => !({ amount, customer, dueDate })[k]),
  };
}
// END-PARSER

if (typeof module !== 'undefined') module.exports = { arParseInvoice, arStripHtml, arToIso };
