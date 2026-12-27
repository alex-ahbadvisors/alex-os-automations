// Tests for scripts/n8n-code/ar-parse-invoice.js. Synthetic data only, never client data.
// Run: node scripts/tests/test-ar-parse-invoice.js
const path = require('path');
const assert = require('assert');
const { arParseInvoice, arToIso } = require(path.join(__dirname, '..', 'n8n-code', 'ar-parse-invoice.js'));

let pass = 0;
function t(name, fn) { fn(); pass++; console.log('ok  ' + name); }

const BODY = '<p>Your invoice is ready!</p><p>Total $1,234.50</p><p>BALANCE DUE$1,234.50</p>' +
  '<p>Dear Example Co,</p><p>Please find attached my invoice for reimbursable expenses.</p>' +
  '<a href="https://connect.intuit.com/t/scs-v1-abc123?cta=viewinvoicenow&amp;locale=en_US">View details</a>' +
  '<p>Direct deposit transit routing number (ABA number): 000000000</p><p>DDA number: 00000-00000</p>';
const PDF = 'AHB Advisors LLC\nINVOICE\nBILL TO\nExample Co Billing\n1 Main St\nINVOICE # 9001\nDATE 12/03/2026\nDUE DATE 01/02/2027\nTERMS Net 30\nBALANCE DUE $1,234.50';

t('standard QuickBooks subject parses every field', () => {
  const r = arParseInvoice({ subject: 'New payment request from AHB Advisors LLC - invoice 9001', from: 'alex@ahbadvisors.com', bodyHtml: BODY, pdfText: PDF, pdfName: 'Invoice_9001_from_AHB_Advisors_LLC.pdf' });
  assert.strictEqual(r.skip, false);
  assert.strictEqual(r.invoiceNumber, '9001');
  assert.strictEqual(r.amount, 1234.5);
  assert.strictEqual(r.customer, 'Example Co Billing');
  assert.strictEqual(r.dueDate, '2027-01-02');
  assert.strictEqual(r.invoiceDate, '2026-12-03');
  assert.strictEqual(r.invoiceLink, 'https://connect.intuit.com/t/scs-v1-abc123?cta=viewinvoicenow&locale=en_US');
  assert.strictEqual(r.receivableType, 'reimbursable');
  assert.deepStrictEqual(r.missing, []);
});

t('custom subject with a trailing ticket tag still finds the number', () => {
  const r = arParseInvoice({ subject: 'Example (AHB Advisors LLC) - Milestone 2 - invoice 9002 [#P20-123]', from: 'alex@ahbadvisors.com', bodyHtml: '<p>Total $500.00</p>', pdfText: '' });
  assert.strictEqual(r.invoiceNumber, '9002');
  assert.strictEqual(r.amount, 500);
  assert.strictEqual(r.receivableType, 'fee');
  assert.deepStrictEqual(r.missing, ['customer', 'dueDate']);
});

t('number falls back to the PDF file name', () => {
  const r = arParseInvoice({ subject: 'Your invoice', from: 'quickbooks@notification.intuit.com', pdfName: 'Invoice_9003_from_AHB_Advisors_LLC.pdf' });
  assert.strictEqual(r.invoiceNumber, '9003');
});

t('client replies are skipped', () => {
  const r = arParseInvoice({ subject: 'Re: New payment request from AHB Advisors LLC - invoice 9001', from: 'alex@ahbadvisors.com' });
  assert.strictEqual(r.skip, true);
});

t('forged sender is skipped', () => {
  const r = arParseInvoice({ subject: 'New payment request - invoice 9004', from: 'someone@example.com', bodyHtml: BODY });
  assert.strictEqual(r.skip, true);
  assert.strictEqual(r.reason, 'sender is not QuickBooks/AHB');
});

t('no invoice number anywhere is skipped', () => {
  assert.strictEqual(arParseInvoice({ subject: 'Hello', from: 'alex@ahbadvisors.com' }).skip, true);
});

t('output never carries the email body or bank details', () => {
  const r = arParseInvoice({ subject: 'invoice 9001', from: 'alex@ahbadvisors.com', bodyHtml: BODY, pdfText: PDF });
  const s = JSON.stringify(r);
  assert.ok(!/routing|DDA|000000000/i.test(s), 'bank details leaked');
  assert.ok(!('body' in r) && !('bodyHtml' in r));
});

t('date helper pads and rejects junk', () => {
  assert.strictEqual(arToIso('1/2/2027'), '2027-01-02');
  assert.strictEqual(arToIso('soon'), '');
});

t('sent date is the invoice-date fallback', () => {
  const r = arParseInvoice({ subject: 'invoice 9005', from: 'alex@ahbadvisors.com', sentAt: '2026-11-10T20:45:00Z' });
  assert.strictEqual(r.invoiceDate, '2026-11-10');
});

console.log(pass + ' checks passed, 0 failed');
