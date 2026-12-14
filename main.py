import os
import io
import json
from datetime import datetime
import pandas as pd
import io
import re
from typing import List
from fastapi import UploadFile, File
from pypdf import PdfReader
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, Response
from fpdf import FPDF
from pydantic import BaseModel, Field
from google import genai
from google.genai import types

app = FastAPI(title="VeriBooks UAE — Automated Pre-Audit & Corporate Compliance Engine")

LAST_AUDIT_REPORT: dict = {}

class ExecutiveMemo(BaseModel):
    audit_opinion: str = Field(description="'PASS - Audit Ready', 'QUALIFIED - Remediation Required', or 'HIGH RISK - Immediate Action Needed'")
    executive_summary: str = Field(description="3-4 sentence CFO-level summary of UAE FTA VAT, Corporate Tax, and internal control exposure in AED.")
    top_recommendations: list[str] = Field(description="3 concrete remediation steps before statutory external audit or FTA filing.")

def run_audit_checks(gl_df: pd.DataFrame, bank_df: pd.DataFrame, company_name: str) -> dict:
    findings = []
    total_exposure_aed = 0.0

    # 1. UAE Revenue & Tax Threshold Audit (AED 375,000 VAT & 9% Corporate Tax)
    sales_df = gl_df[gl_df["type"].str.lower() == "sales"]
    total_revenue = float(sales_df["net_aed"].sum())
    if total_revenue > 375000:
        taxable_profit_est = max(0.0, total_revenue - float(gl_df[gl_df["type"].str.lower() == "expense"]["net_aed"].sum()))
        est_corp_tax = round(max(0.0, taxable_profit_est - 375000) * 0.09, 2)
        findings.append({
            "rule_id": "UAE-TAX-01",
            "category": "UAE VAT & 9% Corporate Tax Threshold",
            "severity": "MEDIUM",
            "exposure_aed": est_corp_tax,
            "details": f"Audited revenue (AED {total_revenue:,.2f}) exceeds the AED 375,000 mandatory UAE VAT registration & 0% Corporate Tax threshold. Ensure FTA Corporate Tax registration and quarterly VAT filing readiness."
        })

    # 2. FTA Input VAT & 15-Digit TRN Compliance Check
    expenses_df = gl_df[gl_df["type"].str.lower() == "expense"]
    for _, row in expenses_df.iterrows():
        trn = str(row.get("trn", "")).strip()
        vat_claimed = float(row.get("vat_aed", 0))
        net_amt = float(row.get("net_aed", 0))
        expected_vat = round(net_amt * 0.05, 2)

        if vat_claimed > 0 and (len(trn) != 15 or not trn.startswith("10")):
            findings.append({
                "rule_id": "FTA-TRN-02",
                "category": "Invalid / Missing Supplier TRN",
                "severity": "HIGH",
                "exposure_aed": vat_claimed,
                "details": f"{row['entry_id']} ({row['party_name']}): Claimed AED {vat_claimed:,.2f} input VAT without a valid 15-digit UAE TRN ('{trn}'). Disallowed under UAE FTA rules."
            })
            total_exposure_aed += vat_claimed

        if vat_claimed > 0 and abs(vat_claimed - expected_vat) > 0.05:
            diff = round(abs(vat_claimed - expected_vat), 2)
            findings.append({
                "rule_id": "FTA-VAT-03",
                "category": "5% UAE VAT Math Mismatch",
                "severity": "HIGH",
                "exposure_aed": diff,
                "details": f"{row['entry_id']} ({row['party_name']}): Recorded VAT AED {vat_claimed:,.2f} vs expected 5% VAT AED {expected_vat:,.2f} (Variance: AED {diff:,.2f})."
            })
            total_exposure_aed += diff

    # 3. Duplicate Vendor Payment Detection
    dups = expenses_df[expenses_df.duplicated(subset=["party_name", "gross_aed"], keep="first")]
    for _, row in dups.iterrows():
        amt = float(row["gross_aed"])
        findings.append({
            "rule_id": "CTRL-DUP-04",
            "category": "Duplicate Vendor Disbursement",
            "severity": "HIGH",
            "exposure_aed": amt,
            "details": f"{row['entry_id']} ({row['party_name']}): Potential duplicate payment of AED {amt:,.2f} posted on {row['date']}."
        })
        total_exposure_aed += amt

    # 4. Split-Invoice Approval Bypass Detection (< AED 5,000 threshold)
    same_day_vendor = expenses_df.groupby(["date", "party_name"]).agg(count=("entry_id", "count"), total_gross=("gross_aed", "sum")).reset_index()
    for _, grp in same_day_vendor.iterrows():
        if grp["count"] > 1 and grp["total_gross"] > 5000:
            findings.append({
                "rule_id": "CTRL-SPL-05",
                "category": "Split-Invoice Approval Bypass",
                "severity": "MEDIUM",
                "exposure_aed": float(grp["total_gross"]),
                "details": f"{grp['party_name']} on {grp['date']}: {grp['count']} split bills totaling AED {grp['total_gross']:,.2f} just under the AED 5,000 approval limit."
            })
            total_exposure_aed += float(grp["total_gross"])

    # 5. Weekend / Out-of-Hours Round-Number Override Check
    for _, row in gl_df.iterrows():
        if str(row.get("day_of_week", "")) in ["Saturday", "Sunday"] and float(row["gross_aed"]) >= 10000 and float(row["gross_aed"]) % 1000 == 0:
            amt = float(row["gross_aed"])
            findings.append({
                "rule_id": "FRD-WKD-06",
                "category": "Weekend Round-Number Manual Entry",
                "severity": "HIGH",
                "exposure_aed": amt,
                "details": f"{row['entry_id']} ({row['party_name']}): Round-sum AED {amt:,.2f} posted on {row['day_of_week']} by {row.get('posted_by', 'Unknown')}."
            })
            total_exposure_aed += amt

    # 6. Bank-to-Ledger Cash Reconciliation Variance
    gl_net_cash = float(sales_df["gross_aed"].sum()) - float(expenses_df["gross_aed"].sum())
    bank_net_cash = float(bank_df["amount_aed"].sum())
    cash_variance = round(abs(gl_net_cash - bank_net_cash), 2)
    if cash_variance > 0.05:
        findings.append({
            "rule_id": "BANK-REC-07",
            "category": "Unreconciled Bank-to-Ledger Cash Variance",
            "severity": "MEDIUM",
            "exposure_aed": cash_variance,
            "details": f"GL Net Cash (AED {gl_net_cash:,.2f}) differs from ENBD Bank Statement Net (AED {bank_net_cash:,.2f}) by AED {cash_variance:,.2f} (e.g. unposted bank fees)."
        })
        total_exposure_aed += cash_variance

    memo = None
    api_key = os.environ.get("GEMINI_API_KEY")
    if api_key:
        try:
            client = genai.Client(api_key=api_key)
            prompt = f"""
            You are a Senior Internal Auditor in Dubai preparing a Pre-Audit & UAE FTA Tax Readiness Report for {company_name}.
            Total Revenue: AED {total_revenue:,.2f}. Total Flagged Risk Exposure: AED {total_exposure_aed:,.2f}.
            Findings JSON: {json.dumps(findings)}
            Provide a concise, authoritative executive audit opinion and 3 remediation steps aligned with UAE Federal Tax Authority (FTA) and statutory external audit standards.
            """
            resp = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ExecutiveMemo,
                ),
            )
            memo = json.loads(resp.text)
        except Exception:
            memo = None

    if not memo:
        memo = {
            "audit_opinion": "HIGH RISK - Immediate Action Needed",
            "executive_summary": f"VeriBooks UAE pre-audit testing for {company_name} identified {len(findings)} internal control and UAE FTA compliance exceptions totaling AED {total_exposure_aed:,.2f} in exposure. Immediate remediation is required prior to statutory external audit sign-off.",
            "top_recommendations": [
                "Disallow input VAT claims lacking valid 15-digit UAE TRNs and enforce automated 5% VAT validation.",
                "Implement duplicate invoice blocking and aggregate same-day vendor spend against the AED 5,000 approval threshold.",
                "Reconcile monthly Emirates NBD bank fees into the General Ledger prior to period close."
            ]
        }

    return {
        "company_name": company_name,
        "audit_date": datetime.now().strftime("%d-%m-%Y_%H-%M-%S"),
        "display_date": datetime.now().strftime("%d-%m-%Y %H:%M"),
        "total_revenue_aed": round(total_revenue, 2),
        "total_exposure_aed": round(total_exposure_aed, 2),
        "findings_count": len(findings),
        "memo": memo,
        "findings": findings,
    }

STATUTORY_PILLARS = [
    ("1. Corporate & Legal", ["license", "moa", "aoa", "incorporation", "ubo", "ejari", "passport", "emirates_id", "share"]),
    ("2. Core Accounting & Ledgers", ["trial_balance", "general_ledger", "ledger", "balance_sheet", "pnl", "financial_statement", "journal"]),
    ("3. Banking & Cash Records", ["bank", "statement", "reconciliation", "enbd", "adib", "mashreq", "wio", "petty_cash"]),
    ("4. UAE Tax & FTA Compliance", ["trn", "vat", "vat201", "ct201", "corporate_tax", "fta", "qfzp"]),
    ("5. Sales, Purchases & Assets", ["invoice", "sales", "purchase", "receivable", "payable", "bayan", "customs", "asset", "inventory"]),
    ("6. Payroll & HR (WPS / MOHRE)", ["wps", "sif", "payroll", "salary", "mohre", "gratuity", "employee"]),
    ("7. Audit Closing & Confirmations", ["confirmation", "representation", "closing", "audit_letter"])
]

def evaluate_statutory_readiness(filenames):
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

@app.post("/audit/sample")
def audit_sample_company():
    global LAST_AUDIT_REPORT
    gl_df = pd.read_csv("sample_data/general_ledger.csv")
    bank_df = pd.read_csv("sample_data/bank_statement.csv")
    LAST_AUDIT_REPORT = run_audit_checks(gl_df, bank_df, "Al Qusais Technical & Trading LLC (Sample)")
    return LAST_AUDIT_REPORT

@app.post("/audit/upload")
async def audit_uploaded_files(
    company_name: str = "UAE Client Entity LLC",
    gl_file: UploadFile = File(...),
    bank_file: UploadFile = File(...)
):
    global LAST_AUDIT_REPORT
    gl_bytes = await gl_file.read()
    bank_bytes = await bank_file.read()
    gl_df = pd.read_csv(io.BytesIO(gl_bytes))
    bank_df = pd.read_csv(io.BytesIO(bank_bytes))
    LAST_AUDIT_REPORT = run_audit_checks(gl_df, bank_df, company_name)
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

    # Header Banner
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
def dashboard():
    return """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <title>VeriBooks UAE — Automated Pre-Audit & Corporate Compliance Engine</title>
        <style>
            body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #090d16; color: #e2e8f0; margin: 0; padding: 32px; }
            .container { max-width: 1080px; margin: auto; }
            .header { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #1e293b; padding-bottom: 18px; margin-bottom: 24px; }
            .brand { display: flex; align-items: center; gap: 10px; }
            .logo-badge { background: linear-gradient(135deg, #0ea5e9, #10b981); color: #090d16; font-weight: 800; padding: 6px 10px; border-radius: 8px; font-size: 14px; }
            h1 { margin: 0; font-size: 24px; color: #f8fafc; letter-spacing: -0.3px; }
            .sub { color: #94a3b8; font-size: 13px; margin-top: 4px; }
            .btn { background: #0284c7; color: white; border: none; padding: 11px 18px; border-radius: 8px; font-weight: 600; cursor: pointer; font-size: 14px; }
            .btn:hover { background: #0369a1; }
            .btn-green { background: #059669; text-decoration: none; display: inline-block; }
            .cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 24px; }
            .card { background: #111827; border: 1px solid #1f2937; padding: 18px; border-radius: 10px; }
            .card-label { font-size: 12px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.5px; }
            .card-val { font-size: 22px; font-weight: 700; margin-top: 6px; color: #f8fafc; }
            .memo-box { background: #111827; border-left: 4px solid #f59e0b; padding: 18px; border-radius: 8px; margin-bottom: 24px; }
            table { width: 100%; border-collapse: collapse; background: #111827; border-radius: 10px; overflow: hidden; }
            th, td { padding: 13px 15px; text-align: left; border-bottom: 1px solid #1f2937; font-size: 13.5px; }
            th { background: #1e293b; color: #94a3b8; font-size: 12px; text-transform: uppercase; }
            .badge { padding: 4px 8px; border-radius: 6px; font-size: 11px; font-weight: 700; white-space: nowrap; display: inline-block; }
            .HIGH { background: #7f1d1d; color: #fca5a5; }
            .MEDIUM { background: #78350f; color: #fcd34d; }
            .disclaimer { margin-top: 20px; font-size: 12px; color: #64748b; }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <div>
                    <div class="brand">
                        <span class="logo-badge">VB</span>
                        <h1>VeriBooks UAE</h1>
                    </div>
                    <div class="sub">Automated Pre-Audit, Fraud Control & UAE FTA Compliance Engine (5% VAT • 9% Corporate Tax)</div>
                </div>
                <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
                    <button class="btn" id="runBtn" onclick="runSample()">Run Sample Audit</button>
                    <a id="dlBtn" class="btn btn-green" href="/audit/export-report" style="display:none;">Export Executive PDF Report</a>
                </div>
            </div>

            <div class="cards">
                <div class="card"><div class="card-label">Audited Period Revenue</div><div class="card-val" id="revVal">—</div></div>
                <div class="card"><div class="card-label">Flagged Financial & Tax Exposure</div><div class="card-val" id="expVal" style="color:#f87171;">—</div></div>
                <div class="card"><div class="card-label">VeriBooks Readiness Opinion</div><div class="card-val" id="opVal" style="font-size:16px;">Ready to Scan</div></div>
            </div>

            <div class="memo-box" id="memoBox" style="display:none;">
                <strong style="color:#fbbf24;">Executive Internal Audit & Tax Readiness Opinion</strong>
                <p id="memoText" style="line-height:1.55; margin:8px 0;"></p>
                <ul id="recList" style="margin:8px 0 0 18px; color:#cbd5e1; font-size:13.5px;"></ul>
            </div>

                    <div id="checklistBox" style="display:none; background:#111827; border:1px solid #1f2937; border-radius:10px; padding:16px; margin-bottom:18px;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                <strong style="color:#38bdf8; font-size:14px;">UAE Statutory Audit Document Readiness (7-Pillar Checklist)</strong>
                <span id="readinessBadge" style="background:#1e293b; color:#f8fafc; padding:4px 10px; border-radius:999px; font-size:12px; font-weight:700;"></span>
            </div>
            <div id="checklistGrid" style="display:grid; grid-template-columns:repeat(auto-fit, minmax(260px, 1fr)); gap:8px; font-size:12.5px;"></div>
        </div>
        <table>
                <thead>
                    <tr>
                        <th>Control ID</th>
                        <th>Severity</th>
                        <th>Audit & Compliance Domain</th>
                        <th>Exposure (AED)</th>
                        <th>Audit Finding & Ledger Evidence</th>
                    </tr>
                </thead>
                <tbody id="findingsBody">
                    <tr><td colspan="5" style="text-align:center; color:#64748b; padding:28px;">Click <b>Run Pre-Audit Scan</b> to execute 7 automated UAE FTA compliance, bank reconciliation & fraud control tests.</td></tr>
                </tbody>
            </table>

            <div class="disclaimer">
                Compliance Notice: VeriBooks UAE generates an Internal Pre-Audit & Tax Readiness Report for management review. Official statutory financial audits in the UAE must be signed and stamped by a UAE Ministry of Economy-licensed auditor.
            </div>
        </div>

        <script>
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
                btn.textContent = "Upload & Audit (1-10 Files)";
                btn.disabled = false;
            }
        }
        async function runSample() {
                document.getElementById("opVal").innerText = "Running 7 Audit Controls...";
                const res = await fetch("/audit/sample", { method: "POST" });
                const data = await res.json();

                document.getElementById("revVal").innerText = "AED " + data.total_revenue_aed.toLocaleString();
                document.getElementById("expVal").innerText = "AED " + data.total_exposure_aed.toLocaleString();
                document.getElementById("opVal").innerText = data.memo.audit_opinion;

                document.getElementById("memoBox").style.display = "block";
                document.getElementById("memoText").innerText = data.memo.executive_summary;
                const ul = document.getElementById("recList");
                ul.innerHTML = "";
                data.memo.top_recommendations.forEach(r => {
                    const li = document.createElement("li");
                    li.innerText = r;
                    ul.appendChild(li);
                });

                const tbody = document.getElementById("findingsBody");
                tbody.innerHTML = "";
                data.findings.forEach(f => {
                    tbody.innerHTML += `
                        <tr>
                            <td><b>${f.rule_id}</b></td>
                            <td><span class="badge ${f.severity}">${f.severity}</span></td>
                            <td>${f.category}</td>
                            <td><b>${f.exposure_aed.toLocaleString()}</b></td>
                            <td>${f.details}</td>
                        </tr>
                    `;
                });
                document.getElementById("dlBtn").style.display = "inline-block";
            if (data.statutory_checklist) {
                document.getElementById("checklistBox").style.display = "block";
                document.getElementById("readinessBadge").textContent = "Document Completeness: " + (data.readiness_score || 0) + "%";
                document.getElementById("checklistGrid").innerHTML = data.statutory_checklist.map(item => {
                    const ok = item.status === "PROVIDED";
                    const color = ok ? "#10b981" : "#f59e0b";
                    const icon = ok ? "✓" : "○";
                    return `<div style="background:#0b1120; border:1px solid #1e293b; border-left:3px solid ${color}; padding:8px 10px; border-radius:6px;">
                        <div style="font-weight:600; color:#f8fafc;">${icon} ${item.pillar}</div>
                        <div style="color:#94a3b8; font-size:11.5px; margin-top:2px;">${item.matched_files}</div>
                    </div>`;
                }).join("");
            }

            }
        </script>
    </body>
    </html>
    """
