#!/usr/bin/env python3
"""Build [F2] AR — QuickBooks Invoice -> ClickUp (n8n workflow YKpd3w8Q7usT90mH).

Trigger: a Missive rule on the QuickBooks invoice email (BCC to Alex) calls the
webhook with the conversation; a Manual trigger runs the backfill list instead.
The workflow re-reads the conversation from Missive, so a forged webhook call
can only point at a real invoice email already in Alex's Missive.
Deterministic, no LLM. Never copies the email body (it carries bank details).

Usage: python3 scripts/build-ar-workflow.py [--out ROOT]
"""
import argparse, json, os, re

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_REL = "n8n-workflows/r6-ar-quickbooks-invoice-clickup.json"

WORKFLOW_ID = "YKpd3w8Q7usT90mH"
NAME = "[F2] AR — QuickBooks Invoice → ClickUp"
WEBHOOK_PATH = "7c4e9a21-f2ar-4b6d-9e3a-arinvoices2701"
AR_LIST = "901112285837"
CLICKUP_CRED = {"clickUpOAuth2Api": {"id": "WiEsUqUCPM9Xds21", "name": "ClickUp Alex Oauth"}}
MISSIVE_CRED = {"httpBearerAuth": {"id": "naMGpImlvunQE8Zi", "name": "Missive"}}
ERROR_WORKFLOW = "R13PnWNc00iTwmk7"

F = {  # ClickUp custom fields on the Accounts Receivable list (read 2026-12-27)
    "invoice_number": "67f8b013-6462-401f-aea7-27ff36d0ff3b",
    "amount_due": "70137b89-8b56-46d1-a356-75db21fb8d1b",
    "client_name": "f4498975-cab8-49d9-b22a-3455b3b11161",
    "due_date": "2471a30f-cba5-4db7-b223-d9e36889ee91",
    "invoice_link": "c0d14f6c-05f4-4dd6-bf7f-c9bd9f885346",
    "invoice_status": "e510392e-ddba-4b16-ac65-3a7fb4b76f26",
    "receivable_type": "75a1570c-c3ed-4e40-9985-9fc50dcbec8e",
}
OPT = {
    "invoice_sent": "78d07afc-7d0a-4088-bbf2-c7bc7bc66f93",
    "fee": "fa454e60-f1ec-4c15-b780-fc4947d132a0",
    "reimbursable": "a4e6168a-0b29-415e-a7be-d9f902869ecf",
}

# Backfill: invoices sent since the last AR task (1100, 6/27). Missive conversation IDs.
BACKFILL = [
    ("1101", "6999e3c9-b326-40d2-a22e-aa727f0bfb31"),
    ("1102", "511e97f5-cd7f-47d7-87d3-a8cca144dac1"),  # People 2.0 thread; original QuickBooks message inside
    ("1103", "cb68582e-b922-4c87-9859-a40e09bd0399"),
    ("1104", "753979bc-45fc-4d97-b2f1-43786edbf016"),
    ("1105", "667822ed-0e88-4fe4-809f-26d012beab37"),
    ("1106", "283d3c84-f596-443c-a098-975aa5c1b060"),
    ("1107", "321f68f8-193e-4792-8d5e-dd4873294c71"),
]


def parser_source():
    src = open(os.path.join(REPO, "scripts", "n8n-code", "ar-parse-invoice.js")).read()
    m = re.search(r"// BEGIN-PARSER\n(.*)// END-PARSER", src, re.S)
    return m.group(1)


def node(name, typ, ver, pos, params, creds=None, **kw):
    n = {"parameters": params, "name": name, "type": typ, "typeVersion": ver,
         "position": pos, "id": "f2ar-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")}
    if creds:
        n["credentials"] = creds
    n.update(kw)
    return n


def code(name, pos, js, per_item=True):
    p = {"jsCode": js}
    if per_item:
        p["mode"] = "runOnceForEachItem"
    return node(name, "n8n-nodes-base.code", 2, pos, p)


def build():
    backfill_js = (
        "// Backfill: invoices sent since the last AR task (1100, 6/27).\n"
        "// Dedup below makes a re-run safe.\n"
        "const ids = " + json.dumps([{"invoice": i, "conversationId": c} for i, c in BACKFILL], indent=1) + ";\n"
        "return ids.map(x => ({ json: { conversationId: x.conversationId, source: 'backfill' } }));"
    )
    normalize_js = (
        "// Accept a Missive rule webhook or a backfill item. Only the conversation ID is trusted;\n"
        "// everything else is re-read from Missive.\n"
        "const j = $json || {};\n"
        "const id = j.conversationId || (j.body && j.body.conversation && j.body.conversation.id) || '';\n"
        "return { json: { conversationId: String(id), source: j.source || 'missive-rule' } };"
    )
    pick_js = (
        "// Pick the QuickBooks invoice message and its invoice PDF. Never passes the body on\n"
        "// except to the parser.\n"
        "const ctx = $('Normalize Trigger').item.json;\n"
        "const msgs = ($json.messages || []);\n"
        "const SENDERS = ['alex@ahbadvisors.com', 'quickbooks@notification.intuit.com'];\n"
        "let pick = null, pdf = null;\n"
        "for (const m of msgs) {\n"
        "  const from = String((m.from_field && m.from_field.address) || '').toLowerCase();\n"
        "  const subj = String(m.subject || '');\n"
        "  if (!SENDERS.includes(from) || !/invoice/i.test(subj) || /^(re|fwd?)\\s*:/i.test(subj)) continue;\n"
        "  const atts = m.attachments || [];\n"
        "  const inv = atts.find(a => /^Invoice_\\d+_from_/i.test(a.filename || '')) ||\n"
        "              atts.find(a => /\\.pdf$/i.test(a.filename || '') && !/wir|debit|ach/i.test(a.filename || ''));\n"
        "  pick = m; pdf = inv || null; break;\n"
        "}\n"
        "if (!pick) return { json: { ok: false, reason: 'no QuickBooks invoice message', conversationId: ctx.conversationId } };\n"
        "return { json: {\n"
        "  ok: Boolean(pdf && pdf.url), reason: pdf ? '' : 'no invoice PDF',\n"
        "  conversationId: ctx.conversationId,\n"
        "  conversationUrl: 'https://mail.missiveapp.com/#inbox/conversations/' + ctx.conversationId,\n"
        "  subject: pick.subject || '', from: (pick.from_field && pick.from_field.address) || '',\n"
        "  sentAt: pick.delivered_at ? new Date(pick.delivered_at * 1000).toISOString() : '',\n"
        "  bodyHtml: pick.body || '', pdfUrl: pdf ? pdf.url : '', pdfName: pdf ? pdf.filename : ''\n"
        "} };"
    )
    parse_js = (
        parser_source() +
        "\nconst c = $('Pick Invoice Message').item.json;\n"
        "const r = arParseInvoice({ subject: c.subject, from: c.from, bodyHtml: c.bodyHtml,\n"
        "  pdfText: $json.text || '', pdfName: c.pdfName, sentAt: c.sentAt });\n"
        "// The body stops here: only parsed fields go on.\n"
        "return { json: Object.assign({ conversationId: c.conversationId, conversationUrl: c.conversationUrl,\n"
        "  pdfUrl: c.pdfUrl, pdfName: c.pdfName }, r) };"
    )
    decide_js = (
        "// Dedup on the Invoice Number field (exact match; ClickUp's filter is 'contains').\n"
        "const p = $('Parse Invoice').item.json;\n"
        "const tasks = ($json.tasks || []);\n"
        "const FIELD = '" + F["invoice_number"] + "';\n"
        "const hit = tasks.find(t => (t.custom_fields || []).some(f => f.id === FIELD && String(f.value || '').trim() === p.invoiceNumber));\n"
        "return { json: Object.assign({}, p, { exists: Boolean(hit), existingTaskId: hit ? hit.id : '' }) };"
    )
    fields_expr = (
        "={{ JSON.stringify([\n"
        "  { id: '" + F["invoice_number"] + "', value: $json.invoiceNumber },\n"
        "  { id: '" + F["invoice_status"] + "', value: '" + OPT["invoice_sent"] + "' },\n"
        "  { id: '" + F["receivable_type"] + "', value: $json.receivableType === 'reimbursable' ? '" + OPT["reimbursable"] + "' : '" + OPT["fee"] + "' }\n"
        "].concat($json.amount !== null && $json.amount !== undefined ? [{ id: '" + F["amount_due"] + "', value: $json.amount }] : [])\n"
        " .concat($json.customer ? [{ id: '" + F["client_name"] + "', value: $json.customer }] : [])\n"
        " .concat($json.dueDate ? [{ id: '" + F["due_date"] + "', value: DateTime.fromISO($json.dueDate, { zone: 'America/New_York' }).toMillis() }] : [])\n"
        " .concat($json.invoiceLink ? [{ id: '" + F["invoice_link"] + "', value: $json.invoiceLink }] : [])) }}"
    )
    content_expr = (
        "=Invoice {{ $json.invoiceNumber }}{{ $json.customer ? ' for ' + $json.customer : '' }}\n"
        "Amount due: {{ $json.amount !== null ? '$' + Number($json.amount).toLocaleString('en-US', { minimumFractionDigits: 2 }) : 'not found, check the PDF' }}\n"
        "Due date: {{ $json.dueDate || 'not found, check the PDF' }}\n"
        "Missive: {{ $json.conversationUrl }}\n"
        "{{ $json.missing.length ? 'Fields not found automatically: ' + $json.missing.join(', ') : '' }}"
    )

    nodes = [
        node("Missive Rule Webhook", "n8n-nodes-base.webhook", 2.1, [0, 0],
             {"httpMethod": "POST", "path": WEBHOOK_PATH, "options": {}}, webhookId=WEBHOOK_PATH),
        node("Run Backfill", "n8n-nodes-base.manualTrigger", 1, [0, 220], {}),
        code("Backfill List", [220, 220], backfill_js, per_item=False),
        code("Normalize Trigger", [440, 100], normalize_js),
        node("Missive Get Messages", "n8n-nodes-base.httpRequest", 4.3, [660, 100],
             {"url": "=https://public.missiveapp.com/v1/conversations/{{ $json.conversationId }}/messages?limit=10",
              "authentication": "genericCredentialType", "genericAuthType": "httpBearerAuth", "options": {}},
             MISSIVE_CRED),
        code("Pick Invoice Message", [880, 100], pick_js),
        node("Has Invoice PDF?", "n8n-nodes-base.if", 2.2, [1100, 100],
             {"conditions": {"options": {"caseSensitive": True, "typeValidation": "loose", "version": 2},
                             "conditions": [{"id": "ok", "leftValue": "={{ $json.ok }}", "rightValue": True,
                                             "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                             "combinator": "and"}, "options": {}}),
        node("Skip: Not an Invoice", "n8n-nodes-base.noOp", 1, [1320, 260], {}),
        node("Download Invoice PDF", "n8n-nodes-base.httpRequest", 4.3, [1320, 60],
             {"url": "={{ $json.pdfUrl }}",
              "options": {"response": {"response": {"responseFormat": "file"}}}}),
        node("Extract PDF Text", "n8n-nodes-base.extractFromFile", 1.1, [1540, 60],
             {"operation": "pdf", "options": {}}),
        code("Parse Invoice", [1760, 60], parse_js),
        node("Parsed?", "n8n-nodes-base.if", 2.2, [1980, 60],
             {"conditions": {"options": {"caseSensitive": True, "typeValidation": "loose", "version": 2},
                             "conditions": [{"id": "skip", "leftValue": "={{ $json.skip }}", "rightValue": False,
                                             "operator": {"type": "boolean", "operation": "false", "singleValue": True}}],
                             "combinator": "and"}, "options": {}}),
        node("Skip: Unparsed", "n8n-nodes-base.noOp", 1, [2200, 220], {}),
        node("Lookup Existing AR Task", "n8n-nodes-base.httpRequest", 4.3, [2200, 20],
             {"url": "=https://api.clickup.com/api/v2/list/" + AR_LIST + "/task?include_closed=true&custom_fields={{ encodeURIComponent(JSON.stringify([{ field_id: '" + F["invoice_number"] + "', operator: '=', value: $json.invoiceNumber }])) }}",
              "authentication": "predefinedCredentialType", "nodeCredentialType": "clickUpOAuth2Api", "options": {}},
             CLICKUP_CRED),
        code("Decide", [2420, 20], decide_js),
        node("New Invoice?", "n8n-nodes-base.if", 2.2, [2640, 20],
             {"conditions": {"options": {"caseSensitive": True, "typeValidation": "loose", "version": 2},
                             "conditions": [{"id": "new", "leftValue": "={{ $json.exists }}", "rightValue": False,
                                             "operator": {"type": "boolean", "operation": "false", "singleValue": True}}],
                             "combinator": "and"}, "options": {}}),
        node("Skip: Already Tracked", "n8n-nodes-base.noOp", 1, [2860, 180], {}),
        node("Create AR Task", "n8n-nodes-base.clickUp", 1, [2860, -20],
             {"authentication": "oAuth2", "team": "9011763462", "space": "90113618058", "folderless": True,
              "list": AR_LIST,
              "name": "=[{{ $json.invoiceDate }}] - {{ $json.invoiceNumber }}{{ $json.customer ? ' - ' + $json.customer : '' }}",
              "additionalFields": {"content": content_expr, "customFieldsJson": fields_expr}},
             CLICKUP_CRED),
        node("Re-download PDF", "n8n-nodes-base.httpRequest", 4.3, [3080, -20],
             {"url": "={{ $('Decide').item.json.pdfUrl }}",
              "options": {"response": {"response": {"responseFormat": "file"}}}}),
        # The ClickUp node has no attachment resource; upload through the API.
        node("Attach PDF to Task", "n8n-nodes-base.httpRequest", 4.3, [3300, -20],
             {"method": "POST",
              "url": "=https://api.clickup.com/api/v2/task/{{ $('Create AR Task').item.json.id }}/attachment",
              "authentication": "predefinedCredentialType", "nodeCredentialType": "clickUpOAuth2Api",
              "sendBody": True, "contentType": "multipart-form-data",
              "bodyParameters": {"parameters": [{"parameterType": "formBinaryData", "name": "attachment",
                                                  "inputDataFieldName": "data"}]},
              "options": {}},
             CLICKUP_CRED),
    ]

    def link(a, b, out=0):
        conns.setdefault(a, {"main": []})
        while len(conns[a]["main"]) <= out:
            conns[a]["main"].append([])
        conns[a]["main"][out].append({"node": b, "type": "main", "index": 0})

    conns = {}
    link("Missive Rule Webhook", "Normalize Trigger")
    link("Run Backfill", "Backfill List")
    link("Backfill List", "Normalize Trigger")
    link("Normalize Trigger", "Missive Get Messages")
    link("Missive Get Messages", "Pick Invoice Message")
    link("Pick Invoice Message", "Has Invoice PDF?")
    link("Has Invoice PDF?", "Download Invoice PDF", 0)
    link("Has Invoice PDF?", "Skip: Not an Invoice", 1)
    link("Download Invoice PDF", "Extract PDF Text")
    link("Extract PDF Text", "Parse Invoice")
    link("Parse Invoice", "Parsed?")
    link("Parsed?", "Lookup Existing AR Task", 0)
    link("Parsed?", "Skip: Unparsed", 1)
    link("Lookup Existing AR Task", "Decide")
    link("Decide", "New Invoice?")
    link("New Invoice?", "Create AR Task", 0)
    link("New Invoice?", "Skip: Already Tracked", 1)
    link("Create AR Task", "Re-download PDF")
    link("Re-download PDF", "Attach PDF to Task")

    return {
        "id": WORKFLOW_ID, "name": NAME, "active": False, "nodes": nodes, "connections": conns,
        "settings": {"executionOrder": "v1", "errorWorkflow": ERROR_WORKFLOW,
                     "timezone": "America/New_York", "callerPolicy": "workflowsFromSameOwner"},
        "pinData": {}, "tags": [{"id": "L1wo431MCPrwlBMG", "name": "export"}],
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=REPO)
    a = ap.parse_args()
    path = os.path.join(a.out, OUT_REL)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(build(), f, indent=2, ensure_ascii=False)
        f.write("\n")
    print("wrote " + path)
