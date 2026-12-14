import io
import re
from datetime import datetime
from typing import List, Optional
import pandas as pd
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.responses import HTMLResponse, Response
from fpdf import FPDF
from pypdf import PdfReader

app = FastAPI(title="VeriBooks UAE - Pre-Audit & Tax Readiness Engine")

LAST_AUDIT_REPORT = None

STATUTORY_PILLARS = [
    ("1. Corporate & Legal", ["license", "moa", "aoa", "incorporation", "ubo", "ejari", "passport", "emirates_id", "share"]),
    ("2. Core Accounting & Ledgers", ["trial_balance", "general_ledger", "ledger", "balance_sheet", "pnl", "financial_statement", "journal"]),
    ("3. Banking & Cash Records", ["bank", "statement", "reconciliation", "enbd", "adib", "mashreq", "wio", "petty_cash"]),
    ("4. UAE Tax & FTA Compliance", ["trn", "vat", "vat201", "ct201", "corporate_tax", "fta", "qfzp"]),
    ("5. Sales, Purchases & Assets", ["invoice", "sales", "purchase", "receivable", "payable", "bayan", "customs", "asset", "inventory"]),
    ("6. Payroll & HR (WPS / MOHRE)", ["wps", "sif", "payroll", "salary", "mohre", "gratuity", "employee"]),
    ("7. Audit Closing & Confirmations", ["confirmation", "representation", "closing", "audit_letter"])
]

def evaluate_statutory_readiness(filenames: List[str]):
    lower_names = [fn.lower() for fn in filenames]
    results = []
    covered = 0
    for pillar, keywords in STATUTORY_PILLARS:
        matched = [fn for fn, ln in zip(filenames, lower_names) if any(k in ln for k in keywords)]
        status = "PROVIDED" if matched else "MISSING"
        if matched:
            covered += 1
        results.append({
            "pillar": pillar,
            "status": status,
            "matched_files": ", ".join(matched) if matched else "Not uploaded in batch"
        })
    score = round((covered / len(STATUTORY_PILLARS)) * 100)
    return results, score

def run_audit_rules(gl: pd.DataFrame, bank: Optional[pd.DataFrame] = None):
    findings = []
    rev_mask = gl["account_type"].astype(str).str.lower() == "revenue"
    total_revenue = round(float(gl.loc[rev_mask, "credit_aed"].sum() - gl.loc[rev_mask, "debit_aed"].sum()), 2)

    if total_revenue > 375000:
        findings.append({
            "rule_id": "UAE-TAX-01",
            "severity": "MEDIUM",
            "category": "UAE VAT & 9% Corporate Tax Threshold",
            "exposure_aed": 0.0,
            "details": f"Audited revenue (AED {total_revenue:,.2f}) exceeds the AED 375,000 mandatory UAE VAT registration & 0% Corporate Tax threshold. Ensure FTA Corporate Tax registration and quarterly VAT filing readiness."
        })

    if "vat_aed" in gl.columns and "supplier_trn" in gl.columns:
        vat_claims = gl[gl["vat_aed"] > 0]
        for _, row in vat_claims.iterrows():
            trn = str(row.get("supplier_trn", "")).strip()
            digits = "".join(ch for ch in trn if ch.isdigit())
            if not (len(digits) == 15 and digits.startswith("10")):
                findings.append({
                    "rule_id": "FTA-TRN-02",
                    "severity": "HIGH",
                    "category": "Invalid / Missing Supplier TRN",
                    "exposure_aed": round(float(row["vat_aed"]), 2),
                    "details": f"{row.get('entry_id', 'ENTRY')} ({row.get('vendor_or_party', 'Unknown')}): Claimed AED {row['vat_aed']:,.2f} input VAT without a valid 15-digit UAE TRN ('{trn}'). Disallowed under UAE FTA rules."
                })

            net_amt = max(float(row.get("debit_aed", 0)), float(row.get("credit_aed", 0)))
            expected_vat = round(net_amt * 0.05, 2)
            actual_vat = round(float(row["vat_aed"]), 2)
            if abs(actual_vat - expected_vat) > 0.50:
                findings.append({
                    "rule_id": "FTA-VAT-03",
                    "severity": "HIGH",
                    "category": "5% UAE VAT Math Mismatch",
                    "exposure_aed": round(abs(actual_vat - expected_vat), 2),
                    "details": f"{row.get('entry_id', 'ENTRY')} ({row.get('vendor_or_party', 'Unknown')}): Recorded VAT AED {actual_vat:,.2f} vs expected 5% VAT AED {expected_vat:,.2f} (Variance: AED {abs(actual_vat - expected_vat):,.2f})."
                })

    if {"vendor_or_party", "debit_aed", "date"}.issubset(gl.columns):
        exp = gl[gl["debit_aed"] > 0].copy()
        dups = exp[exp.duplicated(subset=["vendor_or_party", "debit_aed"], keep="first")]
        for _, row in dups.iterrows():
            findings.append({
                "rule_id": "CTRL-DUP-04",
                "severity": "HIGH",
                "category": "Duplicate Vendor Disbursement",
                "exposure_aed": round(float(row["debit_aed"]), 2),
                "details": f"{row.get('entry_id', 'ENTRY')} ({row['vendor_or_party']}): Potential duplicate payment of AED {row['debit_aed']:,.2f} posted on {row['date']}."
            })

        grouped = exp.groupby(["vendor_or_party", "date"])["debit_aed"].agg(["count", "sum", "max"]).reset_index()
        splits = grouped[(grouped["count"] >= 2) & (grouped["max"] < 5000) & (grouped["sum"] >= 5000)]
        for _, row in splits.iterrows():
            findings.append({
                "rule_id": "CTRL-SPL-05",
                "severity": "MEDIUM",
                "category": "Split-Invoice Approval Bypass",
                "exposure_aed": round(float(row["sum"]), 2),
                "details": f"{row['vendor_or_party']} on {row['date']}: {int(row['count'])} split bills totaling AED {row['sum']:,.2f} just under the AED 5,000 approval limit."
            })

        for _, row in exp.iterrows():
            try:
                dt = pd.to_datetime(row["date"])
                if dt.weekday() == 6 and float(row["debit_aed"]) >= 10000 and float(row["debit_aed"]) % 1000 == 0:
                    findings.append({
                        "rule_id": "FRD-WKD-06",
                        "severity": "HIGH",
                        "category": "Weekend Round-Number Manual Entry",
                        "exposure_aed": round(float(row["debit_aed"]), 2),
                        "details": f"{row.get('entry_id', 'ENTRY')} ({row['vendor_or_party']}): Round-sum AED {row['debit_aed']:,.2f} posted on Sunday by {row.get('posted_by', 'Manual')}."
                    })
            except Exception:
                pass

    if bank is not None and "account_name" in gl.columns and {"credit_aed", "debit_aed"}.issubset(bank.columns):
        cash_mask = gl["account_name"].astype(str).str.contains("Cash|Bank", case=False, na=False)
        gl_cash = round(float(gl.loc[cash_mask, "debit_aed"].sum() - gl.loc[cash_mask, "credit_aed"].sum()), 2)
        bank_net = round(float(bank["credit_aed"].sum() - bank["debit_aed"].sum()), 2)
        diff = round(abs(gl_cash - bank_net), 2)
        if diff > 1.0:
            findings.append({
                "rule_id": "BANK-REC-07",
                "severity": "MEDIUM",
                "category": "Unreconciled Bank-to-Ledger Cash Variance",
                "exposure_aed": diff,
                "details": f"GL Net Cash (AED {gl_cash:,.2f}) differs from Bank Statement Net (AED {bank_net:,.2f}) by AED {diff:,.2f} (e.g. unposted bank fees)."
            })

    return findings, total_revenue

@app.post("/audit/sample")
def audit_sample():
    global LAST_AUDIT_REPORT
    gl = pd.read_csv("sample_data/general_ledger.csv")
    bank = pd.read_csv("sample_data/bank_statement.csv")
    findings, total_revenue = run_audit_rules(gl, bank)
    total_exposure = round(sum(f["exposure_aed"] for f in findings), 2)
    checklist, score = evaluate_statutory_readiness(["general_ledger.csv", "bank_statement.csv"])
    now = datetime.now()
    LAST_AUDIT_REPORT = {
        "company_name": "Al Qusais Technical & Trading LLC (Sample)",
        "audit_date": now.strftime("%d-%m-%Y_%H-%M-%S"),
        "display_date": now.strftime("%d-%m-%Y %H:%M"),
        "total_revenue_aed": total_revenue,
        "total_exposure_aed": total_exposure,
        "findings": findings,
        "statutory_checklist": checklist,
        "readiness_score": score,
        "memo": {
            "audit_opinion": "HIGH RISK - Immediate Action Needed",
            "executive_summary": f"Al Qusais Technical & Trading LLC exhibits a total flagged risk exposure of AED {total_exposure:,.2f} against an audited revenue of AED {total_revenue:,.2f}, which breaches the AED 375,000 mandatory UAE VAT and Corporate Tax thresholds.",
            "top_recommendations": [
                "Complete mandatory UAE FTA Corporate Tax and VAT registrations immediately given that revenue exceeds the AED 375,000 threshold.",
                "Reverse invalid input VAT claims without valid 15-digit UAE TRNs, correct 5% VAT math mismatches, and investigate duplicate vendor disbursements.",
                "Strengthen internal controls over manual journal entries, restricting weekend round-number postings and resolving bank-to-ledger cash variances."
            ]
        }
    }
    return LAST_AUDIT_REPORT

@app.post("/audit/upload")
async def audit_uploaded_files(
    company_name: str = Form("Client Uploaded Entity"),
    files: List[UploadFile] = File(...)
):
    global LAST_AUDIT_REPORT
    if not files or len(files) < 1:
        raise HTTPException(status_code=400, detail="Please upload at least 1 file.")
    if len(files) > 10:
        raise HTTPException(status_code=400, detail=f"Maximum 10 files allowed per batch (received {len(files)}).")

    findings = []
    total_revenue = 0.0
    gl_df = None
    bank_df = None
    doc_count = 0
    filenames = []

    for f in files:
        fname = f.filename or "uploaded_file"
        filenames.append(fname)
        raw = await f.read()
        lower = fname.lower()

        if lower.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(raw))
            cols = {c.lower() for c in df.columns}
            if {"account_type", "credit_aed", "debit_aed"}.issubset(cols) or "supplier_trn" in cols:
                gl_df = df
            elif "balance_aed" in cols or "statement_date" in cols or ("debit_aed" in cols and "credit_aed" in cols):
                bank_df = df
            else:
                doc_count += 1
                findings.append({
                    "rule_id": f"DOC-CSV-{doc_count:02d}",
                    "severity": "LOW",
                    "category": "Custom Ledger / Schedule Ingested",
                    "exposure_aed": 0.0,
                    "details": f"{fname}: Ingested {len(df)} rows for pre-audit review."
                })
        elif lower.endswith(".pdf"):
            doc_count += 1
            try:
                reader = PdfReader(io.BytesIO(raw))
                text = "\n".join(page.extract_text() or "" for page in reader.pages)
                trns = re.findall(r"\b10\d{13}\b", text)
                amounts = [float(x.replace(",", "")) for x in re.findall(r"(?:AED|TOTAL|AMOUNT)[:\s]*([0-9,]+\.\d{2})", text, re.I)]
                est_val = max(amounts) if amounts else 0.0
                if not trns and any(k in lower for k in ["invoice", "vat", "bill", "receipt"]):
                    findings.append({
                        "rule_id": f"FTA-DOC-{doc_count:02d}",
                        "severity": "HIGH",
                        "category": "Missing 15-Digit UAE TRN in Uploaded Tax Document",
                        "exposure_aed": round(est_val * 0.05, 2),
                        "details": f"{fname}: No valid 15-digit UAE FTA TRN (10x series) detected in PDF text."
                    })
                else:
                    findings.append({
                        "rule_id": f"FTA-DOC-{doc_count:02d}",
                        "severity": "LOW",
                        "category": "Statutory / Tax PDF Document Verified",
                        "exposure_aed": 0.0,
                        "details": f"{fname}: Ingested cleanly ({len(reader.pages)} page(s){', TRN ' + trns[0] if trns else ''})."
                    })
            except Exception:
                findings.append({
                    "rule_id": f"FTA-DOC-{doc_count:02d}",
                    "severity": "LOW",
                    "category": "PDF Document Logged",
                    "exposure_aed": 0.0,
                    "details": f"{fname}: PDF file logged into statutory audit binder."
                })
        else:
            doc_count += 1
            findings.append({
                "rule_id": f"IMG-DOC-{doc_count:02d}",
                "severity": "MEDIUM",
                "category": "Scanned Receipt / Document Image Logged",
                "exposure_aed": 0.0,
                "details": f"{fname}: Image attachment logged for substantive vouching & TRN verification."
            })

    if gl_df is not None:
        gl_findings, total_revenue = run_audit_rules(gl_df, bank_df)
        findings = gl_findings + findings

    total_exposure = round(sum(x["exposure_aed"] for x in findings), 2)
    high_count = sum(1 for x in findings if x["severity"] == "HIGH")
    opinion = "HIGH RISK - Immediate Action Needed" if high_count >= 2 or total_exposure >= 10000 else ("MODERATE RISK - Remediation Advised" if high_count == 1 or total_exposure > 0 else "CLEAN - Audit Ready")
    checklist, score = evaluate_statutory_readiness(filenames)

    now = datetime.now()
    LAST_AUDIT_REPORT = {
        "company_name": company_name.strip() or "Client Uploaded Entity",
        "audit_date": now.strftime("%d-%m-%Y_%H-%M-%S"),
        "display_date": now.strftime("%d-%m-%Y %H:%M"),
        "total_revenue_aed": total_revenue,
        "total_exposure_aed": total_exposure,
        "findings": findings,
        "statutory_checklist": checklist,
        "readiness_score": score,
        "memo": {
            "audit_opinion": opinion,
            "executive_summary": f"{company_name} submitted {len(files)} file(s) for automated UAE pre-audit inspection. Audited revenue totaled AED {total_revenue:,.2f} with AED {total_exposure:,.2f} in flagged compliance or control exposure across {len(findings)} item(s) and {score}% statutory document readiness.",
            "top_recommendations": [
                "Ensure all 7 UAE Statutory Audit document pillars (Corporate/Legal, Ledgers, Banking, Tax/FTA, Sales/Purchases, WPS Payroll, Confirmations) are complete prior to external audit.",
                "Verify every tax invoice claiming 5% input VAT displays a valid 15-digit UAE FTA TRN (10x series).",
                "Reconcile General Ledger cash balances against corporate bank statements prior to quarterly VAT and Corporate Tax filings."
            ]
        }
    }
    return LAST_AUDIT_REPORT

@app.get("/audit/export-report")
def export_pdf_report():
    if not LAST_AUDIT_REPORT:
        raise HTTPException(status_code=400, detail="Run an audit first.")
    r = LAST_AUDIT_REPORT

    def clean(txt):
        return str(txt).encode("latin-1", "replace").decode("latin-1")

    pdf = FPDF()
    pdf.set_margins(14, 14, 14)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_fill_color(15, 23, 42)
    pdf.rect(0, 0, 210, 34, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 14)
    pdf.set_xy(14, 10)
    pdf.cell(182, 7, "VERIBOOKS UAE - EXECUTIVE PRE-AUDIT & TAX READINESS REPORT", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_x(14)
    pdf.cell(182, 6, clean(f"Entity: {r['company_name']}  |  Generated: {r['display_date']}"), new_x="LMARGIN", new_y="NEXT")

    pdf.set_y(40)
    pdf.set_text_color(15, 23, 42)
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.cell(182, 6.5, clean(f"Audit Readiness Opinion: {r['memo']['audit_opinion']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(182, 6.5, clean(f"Audited Period Revenue: AED {r['total_revenue_aed']:,.2f}   |   Flagged Risk Exposure: AED {r['total_exposure_aed']:,.2f}"), new_x="LMARGIN", new_y="NEXT")

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 11.5)
    pdf.cell(182, 7, "1. Executive Internal Audit Summary", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9.5)
    pdf.multi_cell(182, 5.2, clean(r["memo"]["executive_summary"]))

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 11.5)
    pdf.cell(182, 7, "2. Detailed Internal Control & UAE FTA Findings", new_x="LMARGIN", new_y="NEXT")
    for f in r["findings"]:
        pdf.set_x(14)
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.multi_cell(182, 5.2, clean(f"[{f['severity']}] {f['rule_id']} - {f['category']} (Exposure: AED {f['exposure_aed']:,.2f})"))
        pdf.set_x(14)
        pdf.set_font("Helvetica", "", 9)
        pdf.multi_cell(182, 4.8, clean(f["details"]))
        pdf.ln(2)

    pdf.ln(2)
    pdf.set_x(14)
    pdf.set_font("Helvetica", "B", 11.5)
    pdf.cell(182, 7, "3. Management Remediation Plan", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9.5)
    for idx, rec in enumerate(r["memo"]["top_recommendations"], 1):
        pdf.set_x(14)
        pdf.multi_cell(182, 5.2, clean(f"{idx}. {rec}"))

    if r.get("statutory_checklist"):
        pdf.ln(3)
        pdf.set_x(14)
        pdf.set_font("Helvetica", "B", 11.5)
        pdf.cell(182, 7, clean(f"4. UAE Statutory Audit Document Readiness ({r.get('readiness_score', 0)}% Complete)"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)
        for item in r["statutory_checklist"]:
            pdf.set_x(14)
            tag = "[PROVIDED]" if item["status"] == "PROVIDED" else "[MISSING] "
            pdf.multi_cell(182, 4.8, clean(f"{tag} {item['pillar']} -> {item['matched_files']}"))

    pdf.ln(6)
    pdf.set_x(14)
    pdf.set_font("Helvetica", "I", 8.5)
    pdf.set_text_color(100, 116, 139)
    pdf.multi_cell(182, 4.5, "Compliance Notice: Generated by VeriBooks UAE Pre-Audit Engine for internal governance & tax readiness. Official statutory financial audits in the UAE must be signed by a UAE Ministry of Economy-licensed auditor.")

    pdf_bytes = bytes(pdf.output())
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=VeriBooks_UAE_Audit_{r['audit_date']}.pdf"}
    )

@app.get("/", response_class=HTMLResponse)
def home():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>VeriBooks UAE | Enterprise Pre-Audit & Tax Readiness</title>
<style>
  * { box-sizing: border-box; }
  body { background:#080d1a; color:#f8fafc; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; margin:0; padding:32px 40px; font-size:15px; }
  .container { max-width:1540px; width:100%; margin:0 auto; }
  .topbar { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:18px; padding-bottom:24px; border-bottom:1px solid #1e293b; margin-bottom:28px; }
  .brand { display:flex; align-items:center; gap:16px; }
  .logo { background:linear-gradient(135deg,#0284c7,#2563eb); color:#fff; font-weight:800; padding:12px 16px; border-radius:12px; font-size:20px; letter-spacing:0.03em; box-shadow:0 4px 14px rgba(2,132,199,0.35); }
  .title { font-size:26px; font-weight:800; letter-spacing:-0.02em; }
  .subtitle { font-size:14.5px; color:#94a3b8; margin-top:3px; }
  .btn { background:#0284c7; color:#fff; border:none; padding:13px 22px; border-radius:10px; font-weight:700; font-size:14.5px; cursor:pointer; text-decoration:none; display:inline-flex; align-items:center; gap:8px; transition:all 0.15s ease; }
  .btn:hover { transform:translateY(-1px); filter:brightness(1.08); }
  .btn-green { background:#10b981; color:#042f1e; }
  .btn-primary { background:#2563eb; }
  .upload-panel { background:#0f172a; border:1px solid #1e293b; border-radius:14px; padding:22px 26px; margin-bottom:28px; box-shadow:0 8px 24px rgba(0,0,0,0.25); }
  .upload-title { font-size:15px; font-weight:700; color:#e2e8f0; margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; }
  .upload-row { display:flex; gap:16px; align-items:center; flex-wrap:wrap; }
  .upload-row input[type=text] { background:#080d1a; border:1px solid #334155; color:#f8fafc; padding:13px 16px; border-radius:10px; font-size:14.5px; width:280px; }
  .upload-row input[type=file] { flex:1; background:#080d1a; border:1px dashed #3b82f6; color:#cbd5e1; padding:11px 16px; border-radius:10px; font-size:14.5px; min-width:300px; cursor:pointer; }
  .grid { display:grid; grid-template-columns:repeat(3,1fr); gap:20px; margin-bottom:28px; }
  @media (max-width: 900px) { .grid { grid-template-columns:1fr; } body { padding:20px; } }
  .card { background:#0f172a; border:1px solid #1e293b; border-radius:14px; padding:24px 26px; }
  .label { font-size:12px; letter-spacing:0.07em; color:#94a3b8; text-transform:uppercase; font-weight:700; }
  .val { font-size:30px; font-weight:800; margin-top:10px; }
  .memo { background:#0f172a; border:1px solid #334155; border-left:5px solid #f59e0b; border-radius:14px; padding:24px 28px; margin-bottom:28px; display:none; }
  .checklist-panel { display:none; background:#0f172a; border:1px solid #1e293b; border-radius:14px; padding:24px 26px; margin-bottom:28px; }
  .checklist-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(310px, 1fr)); gap:12px; margin-top:14px; }
  table { width:100%; border-collapse:collapse; background:#0f172a; border-radius:14px; overflow:hidden; border:1px solid #1e293b; font-size:14.5px; }
  th { background:#1e293b; color:#cbd5e1; text-align:left; padding:15px 18px; font-size:12px; letter-spacing:0.06em; text-transform:uppercase; }
  td { padding:16px 18px; border-top:1px solid #1e293b; vertical-align:top; line-height:1.5; }
  tr:hover td { background:rgba(30,41,59,0.35); }
  .badge { padding:5px 11px; border-radius:6px; font-size:12px; font-weight:700; display:inline-block; white-space:nowrap; }
  .HIGH { background:#7f1d1d; color:#fecaca; }
  .MEDIUM { background:#78350f; color:#fde68a; }
  .LOW { background:#064e3b; color:#a7f3d0; }
  .footer { margin-top:22px; font-size:13px; color:#64748b; line-height:1.5; }
</style>
</head>
<body>
<div class="container">
  <div class="topbar">
    <div class="brand">
      <div class="logo">VB</div>
      <div>
        <div class="title">VeriBooks UAE</div>
        <div class="subtitle">Automated Pre-Audit, Internal Control &amp; UAE FTA Tax Readiness Engine (5% VAT &bull; 9% Corporate Tax)</div>
      </div>
    </div>
    <div style="display:flex; gap:12px; align-items:center; flex-wrap:wrap;">
      <button class="btn" id="runBtn" onclick="runSample()" style="background:#1e293b; border:1px solid #334155; color:#cbd5e1;">Load Demo Dataset</button>
      <a id="dlBtn" class="btn btn-green" href="/audit/export-report" style="display:none;">Export Executive PDF Report</a>
    </div>
  </div>

  <div class="upload-panel">
    <div class="upload-title">
      <span>Upload Client Financial &amp; Statutory Audit Files (Minimum 1, Maximum 10 Files per Batch)</span>
      <span style="font-size:12.5px; color:#94a3b8; font-weight:500;">Accepted: General Ledger (.csv), Bank Statements (.csv), Tax Invoices &amp; Statutory Docs (.pdf, .jpg, .png, .webp, .heic)</span>
    </div>
    <div class="upload-row">
      <input type="text" id="entityInput" placeholder="Company / Entity Name (Optional)" />
      <input type="file" id="auditFiles" accept=".csv,.pdf,.jpg,.jpeg,.png,.webp,.heic" multiple />
      <button class="btn btn-primary" id="uploadAuditBtn" onclick="runCustomUpload()">Upload &amp; Audit (1–10 Files)</button>
    </div>
  </div>

  <div class="grid">
    <div class="card"><div class="label">Audited Period Revenue</div><div class="val" id="revVal">&mdash;</div></div>
    <div class="card"><div class="label">Flagged Financial &amp; Tax Exposure</div><div class="val" id="expVal" style="color:#f87171;">&mdash;</div></div>
    <div class="card"><div class="label">VeriBooks Readiness Opinion</div><div class="val" id="opVal" style="font-size:21px; padding-top:5px;">Ready to Scan</div></div>
  </div>

  <div class="memo" id="memoBox">
    <div style="font-weight:700; font-size:16px; color:#fbbf24; margin-bottom:8px;">Executive Internal Audit &amp; Tax Readiness Opinion</div>
    <div id="memoText" style="font-size:15px; line-height:1.6; color:#e2e8f0;"></div>
    <ul id="recList" style="margin:12px 0 0 20px; font-size:14.5px; color:#cbd5e1; line-height:1.6;"></ul>
  </div>

  <div class="checklist-panel" id="checklistBox">
    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
      <strong style="color:#38bdf8; font-size:16px;">UAE Statutory Audit Document Readiness (7-Pillar Checklist)</strong>
      <span id="readinessBadge" style="background:#1e293b; color:#f8fafc; padding:6px 14px; border-radius:999px; font-size:13px; font-weight:700;"></span>
    </div>
    <div class="checklist-grid" id="checklistGrid"></div>
  </div>

  <table>
    <thead>
      <tr>
        <th style="width:130px;">CONTROL ID</th>
        <th style="width:120px;">SEVERITY</th>
        <th style="width:270px;">AUDIT &amp; COMPLIANCE DOMAIN</th>
        <th style="width:160px;">EXPOSURE (AED)</th>
        <th>AUDIT FINDING &amp; LEDGER EVIDENCE</th>
      </tr>
    </thead>
    <tbody id="tbody">
      <tr><td colspan="5" style="text-align:center; color:#64748b; padding:36px; font-size:15px;">Upload 1 to 10 company files above or click <strong>Run Sample Audit</strong> to execute automated UAE FTA compliance, statutory document readiness, and fraud control tests.</td></tr>
    </tbody>
  </table>

  <div class="footer">Compliance Notice: VeriBooks UAE generates an Internal Pre-Audit &amp; Tax Readiness Report for management review. Official statutory financial audits in the UAE must be signed and stamped by a UAE Ministry of Economy-licensed auditor.</div>
</div>

<script>
function renderAudit(data) {
  document.getElementById("revVal").textContent = "AED " + Number(data.total_revenue_aed).toLocaleString();
  document.getElementById("expVal").textContent = "AED " + Number(data.total_exposure_aed).toLocaleString();
  document.getElementById("opVal").textContent = data.memo.audit_opinion;
  document.getElementById("memoBox").style.display = "block";
  document.getElementById("memoText").textContent = data.memo.executive_summary;
  document.getElementById("recList").innerHTML = data.memo.top_recommendations.map(r => `<li>${r}</li>`).join("");
  document.getElementById("dlBtn").style.display = "inline-flex";

  if (data.statutory_checklist) {
    document.getElementById("checklistBox").style.display = "block";
    document.getElementById("readinessBadge").textContent = "Document Completeness: " + (data.readiness_score || 0) + "%";
    document.getElementById("checklistGrid").innerHTML = data.statutory_checklist.map(item => {
      const ok = item.status === "PROVIDED";
      const color = ok ? "#10b981" : "#f59e0b";
      const icon = ok ? "✓" : "○";
      return `<div style="background:#080d1a; border:1px solid #1e293b; border-left:4px solid ${color}; padding:12px 14px; border-radius:8px;">
        <div style="font-weight:700; font-size:14px; color:#f8fafc;">${icon} ${item.pillar}</div>
        <div style="color:#94a3b8; font-size:12.5px; margin-top:4px;">${item.matched_files}</div>
      </div>`;
    }).join("");
  }

  document.getElementById("tbody").innerHTML = data.findings.map(f => `
    <tr>
      <td><strong>${f.rule_id}</strong></td>
      <td><span class="badge ${f.severity}">${f.severity}</span></td>
      <td>${f.category}</td>
      <td><strong>${Number(f.exposure_aed).toLocaleString()}</strong></td>
      <td>${f.details}</td>
    </tr>
  `).join("");
}

async function runSample() {
  const btn = document.getElementById("runBtn");
  btn.textContent = "Scanning...";
  btn.disabled = true;
  try {
    const res = await fetch("/audit/sample", { method: "POST" });
    const data = await res.json();
    renderAudit(data);
  } finally {
    btn.textContent = "Load Demo Dataset";
    btn.disabled = false;
  }
}

async function runCustomUpload() {
  const input = document.getElementById("auditFiles");
  const files = Array.from(input.files);
  if (files.length < 1) { alert("Please select at least 1 file (CSV, PDF, or receipt image) to audit."); return; }
  if (files.length > 10) { alert("Maximum 10 files allowed per batch. You selected " + files.length + " files."); return; }
  const btn = document.getElementById("uploadAuditBtn");
  btn.textContent = "Auditing " + files.length + " File(s)...";
  btn.disabled = true;
  const fd = new FormData();
  const entity = document.getElementById("entityInput").value.trim();
  if (entity) fd.append("company_name", entity);
  files.forEach(f => fd.append("files", f));
  try {
    const res = await fetch("/audit/upload", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) { alert(data.detail || "Upload failed"); return; }
    renderAudit(data);
  } finally {
    btn.textContent = "Upload & Audit (1–10 Files)";
    btn.disabled = false;
  }
}
</script>
</body>
</html>"""
