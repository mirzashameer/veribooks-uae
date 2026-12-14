# VeriBooks UAE — Automated Pre-Audit, Fraud Control & FTA Tax Readiness Engine

An automated internal pre-audit and UAE Federal Tax Authority (FTA) compliance engine built with **FastAPI**, **Pandas**, **pypdf**, and **FPDF2**—designed to help UAE SMEs and finance teams identify tax, reconciliation, and internal control gaps prior to statutory external audits.

![VeriBooks UAE Dashboard](assets/demo-audit.png)

## Key Audit & Compliance Capabilities
- **Multi-File Batch Ingestion (1–10 Files):** Audits General Ledgers (`.csv`), corporate bank statements (`.csv`), tax invoices & trade licenses (`.pdf`), and receipt images (`.jpg`, `.png`, `.webp`, `.heic`) alongside a built-in one-click demo dataset.
- **7-Pillar UAE Statutory Audit Readiness Checklist:** Evaluates uploaded audit packs across *Corporate & Legal*, *Core Accounting & Ledgers*, *Banking & Cash Records*, *UAE Tax & FTA Compliance*, *Sales/Purchases/Assets*, *Payroll & HR (WPS/MOHRE)*, and *Audit Closing & Confirmations* with a real-time completeness score.
- **Deterministic UAE FTA & Control Rules:**
  - `UAE-TAX-01`: Flags entities crossing the **AED 375,000** mandatory UAE VAT & 0%-to-9% Corporate Tax threshold.
  - `FTA-TRN-02` & `FTA-DOC-03`: Validates 15-digit UAE FTA TRNs (`10x` series) across both ledger entries and uploaded PDF tax invoices.
  - `FTA-VAT-03`: Audits 5% UAE input VAT calculations for math variances.
  - `CTRL-DUP-04`, `CTRL-SPL-05` & `FRD-WKD-06`: Detects duplicate vendor disbursements, split-invoice approval bypasses (`< AED 5,000`), and weekend round-sum manual postings.
  - `BANK-REC-07`: Reconciles General Ledger net cash against bank statement balances.
- **Executive PDF Audit Report Export:** Generates a downloadable multi-section PDF report containing the audit readiness opinion, itemized AED risk exposure, management remediation plan, and 7-pillar statutory checklist.

## Quickstart
```bash
git clone [https://github.com/mirzashameer/uae-corporate-audit-agent.git](https://github.com/mirzashameer/uae-corporate-audit-agent.git)
cd uae-corporate-audit-agent
python3 -m venv venv
source venv/bin/activate
pip install fastapi uvicorn pandas fpdf2 pypdf python-multipart
uvicorn main:app --reload
 
