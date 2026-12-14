import os
import pandas as pd
from fpdf import FPDF

os.makedirs("test_upload_batch", exist_ok=True)

# 1. General Ledger CSV (triggers UAE-TAX-01, FTA-TRN-02, FTA-VAT-03, CTRL-DUP-04, CTRL-SPL-05, FRD-WKD-06)
gl_rows = [
    {"entry_id": "JE-101", "date": "2026-10-05", "account_type": "Revenue", "account_name": "Consulting Revenue", "vendor_or_party": "Emirates Logistics LLC", "supplier_trn": "100294817263541", "debit_aed": 0.0, "credit_aed": 420000.0, "vat_aed": 21000.0, "posted_by": "System"},
    {"entry_id": "JE-102", "date": "2026-10-12", "account_type": "Asset", "account_name": "ENBD Corporate Bank", "vendor_or_party": "Emirates Logistics LLC", "supplier_trn": "", "debit_aed": 441000.0, "credit_aed": 0.0, "vat_aed": 0.0, "posted_by": "System"},
    {"entry_id": "JE-103", "date": "2026-10-18", "account_type": "Expense", "account_name": "IT Cloud Services", "vendor_or_party": "Gulf Tech Solutions", "supplier_trn": "INVALID-TRN", "debit_aed": 12000.0, "credit_aed": 0.0, "vat_aed": 600.0, "posted_by": "Accountant"},
    {"entry_id": "JE-104", "date": "2026-10-20", "account_type": "Expense", "account_name": "Office Supplies", "vendor_or_party": "Deira Trading Co", "supplier_trn": "100482910394821", "debit_aed": 8000.0, "credit_aed": 0.0, "vat_aed": 650.0, "posted_by": "Accountant"},
    {"entry_id": "JE-105", "date": "2026-10-22", "account_type": "Expense", "account_name": "Marketing Retainer", "vendor_or_party": "Marina Media FZ", "supplier_trn": "100991827364512", "debit_aed": 9500.0, "credit_aed": 0.0, "vat_aed": 475.0, "posted_by": "Accountant"},
    {"entry_id": "JE-106", "date": "2026-10-22", "account_type": "Expense", "account_name": "Marketing Retainer", "vendor_or_party": "Marina Media FZ", "supplier_trn": "100991827364512", "debit_aed": 9500.0, "credit_aed": 0.0, "vat_aed": 475.0, "posted_by": "Accountant"},
    {"entry_id": "JE-107", "date": "2026-11-03", "account_type": "Expense", "account_name": "Facility Maintenance", "vendor_or_party": "Al Quoz MEP Services", "supplier_trn": "100334455667788", "debit_aed": 4800.0, "credit_aed": 0.0, "vat_aed": 240.0, "posted_by": "Accountant"},
    {"entry_id": "JE-108", "date": "2026-11-03", "account_type": "Expense", "account_name": "Facility Maintenance", "vendor_or_party": "Al Quoz MEP Services", "supplier_trn": "100334455667788", "debit_aed": 4900.0, "credit_aed": 0.0, "vat_aed": 245.0, "posted_by": "Accountant"},
    {"entry_id": "JE-109", "date": "2026-11-08", "account_type": "Expense", "account_name": "Management Advisory", "vendor_or_party": "Apex Offshore Advisory", "supplier_trn": "", "debit_aed": 25000.0, "credit_aed": 0.0, "vat_aed": 0.0, "posted_by": "Admin_Override"}
]
pd.DataFrame(gl_rows).to_csv("test_upload_batch/1_General_Ledger_2026.csv", index=False)

# 2. Corporate Bank Statement CSV (triggers BANK-REC-07 variance of AED 450)
bank_rows = [
    {"statement_date": "2026-10-12", "description": "Incoming Wire - Emirates Logistics", "debit_aed": 0.0, "credit_aed": 441000.0, "balance_aed": 441000.0},
    {"statement_date": "2026-10-31", "description": "ENBD Monthly Account & Swift Fee", "debit_aed": 450.0, "credit_aed": 0.0, "balance_aed": 440550.0}
]
pd.DataFrame(bank_rows).to_csv("test_upload_batch/2_ENBD_Bank_Statement_2026.csv", index=False)

# Helper to make realistic PDFs
def make_pdf(filename, title, lines):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, title, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_font("Helvetica", "", 11)
    for line in lines:
        pdf.multi_cell(0, 7, line)
    pdf.output(f"test_upload_batch/{filename}")

# 3. Trade License PDF (Pillar 1: Corporate & Legal)
make_pdf("3_DET_Trade_License_2026.pdf", "GOVERNMENT OF DUBAI - DEPARTMENT OF ECONOMY & TOURISM", [
    "Trade License Number: 1084920",
    "Legal Type: Limited Liability Company (LLC)",
    "Company Name: Burj Horizon Technical & Trading LLC",
    "Issue Date: 15-01-2026  |  Expiry Date: 14-01-2027",
    "Activity: IT Infrastructure & Commercial Trading"
])

# 4. Filed FTA VAT201 Return PDF (Pillar 4: UAE Tax & FTA Compliance)
make_pdf("4_FTA_VAT201_Return_Q4.pdf", "FEDERAL TAX AUTHORITY (UAE) - FORM VAT201 RETURN", [
    "Tax Registration Number (TRN): 100519283746519",
    "Tax Period: Q4 2026",
    "Standard Rated Supplies in Dubai: AED 420,000.00",
    "Output VAT (5%): AED 21,000.00",
    "Status: Submitted & Settled via EmaraTax"
])

# 5. Supplier Tax Invoice PDF WITHOUT a TRN (Pillar 5: Sales & Purchases + triggers FTA-DOC-01)
make_pdf("5_Supplier_Invoice_NoTRN.pdf", "TAX INVOICE #INV-8841", [
    "Supplier: Al Karama Equipment Rentals",
    "Bill To: Burj Horizon Technical & Trading LLC",
    "Description: Heavy Generator & Site Equipment Rental",
    "Subtotal: AED 18,000.00",
    "VAT (5%): AED 900.00",
    "TOTAL AED: 18,900.00"
])

# 6. MOHRE WPS Payroll SIF Summary CSV (Pillar 6: Payroll & HR)
wps_rows = [
    {"month": "2026-11", "mol_id": "90128374651234", "employee_name": "Tariq Al Mansoori", "basic_aed": 12000, "housing_aed": 4000, "total_paid_aed": 16000, "wps_status": "PAID"},
    {"month": "2026-11", "mol_id": "90128374659876", "employee_name": "Priya Nair", "basic_aed": 8500, "housing_aed": 3000, "total_paid_aed": 11500, "wps_status": "PAID"}
]
pd.DataFrame(wps_rows).to_csv("test_upload_batch/6_MOHRE_WPS_Payroll_Nov2026.csv", index=False)

print("Created 6 test files in ~/veribooks-uae/test_upload_batch/")
