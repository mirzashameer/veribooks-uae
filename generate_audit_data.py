import os
import pandas as pd

def create_sample_company_data():
    os.makedirs("sample_data", exist_ok=True)

    gl_rows = [
        {"entry_id": "JE-1001", "date": "2026-10-03", "day_of_week": "Saturday", "type": "Sales", "party_name": "Al Wasl Retail LLC", "trn": "100458291000003", "net_aed": 185000.00, "vat_aed": 9250.00, "gross_aed": 194250.00, "posted_by": "Accountant_1"},
        {"entry_id": "JE-1002", "date": "2026-10-12", "day_of_week": "Monday", "type": "Sales", "party_name": "Emirates Horizon Trading", "trn": "104199417700003", "net_aed": 240000.00, "vat_aed": 12000.00, "gross_aed": 252000.00, "posted_by": "Accountant_1"},
        {"entry_id": "JE-1003", "date": "2026-10-15", "day_of_week": "Thursday", "type": "Expense", "party_name": "Deira Office Supplies", "trn": "100332947900003", "net_aed": 4200.00, "vat_aed": 210.00, "gross_aed": 4410.00, "posted_by": "Accountant_2"},
        # Duplicate vendor payment
        {"entry_id": "JE-1004", "date": "2026-10-18", "day_of_week": "Sunday", "type": "Expense", "party_name": "Gulf Cloud IT Services", "trn": "100887123400003", "net_aed": 12500.00, "vat_aed": 625.00, "gross_aed": 13125.00, "posted_by": "Accountant_2"},
        {"entry_id": "JE-1005", "date": "2026-10-20", "day_of_week": "Tuesday", "type": "Expense", "party_name": "Gulf Cloud IT Services", "trn": "100887123400003", "net_aed": 12500.00, "vat_aed": 625.00, "gross_aed": 13125.00, "posted_by": "Accountant_2"},
        # Split invoices bypassing AED 5,000 manager approval threshold
        {"entry_id": "JE-1006", "date": "2026-10-22", "day_of_week": "Thursday", "type": "Expense", "party_name": "Prime Fitout & Maintenance", "trn": "102991827300003", "net_aed": 4700.00, "vat_aed": 235.00, "gross_aed": 4935.00, "posted_by": "Accountant_2"},
        {"entry_id": "JE-1007", "date": "2026-10-22", "day_of_week": "Thursday", "type": "Expense", "party_name": "Prime Fitout & Maintenance", "trn": "102991827300003", "net_aed": 4750.00, "vat_aed": 237.50, "gross_aed": 4987.50, "posted_by": "Accountant_2"},
        # Missing TRN + Invalid 5% VAT calculation
        {"entry_id": "JE-1008", "date": "2026-10-25", "day_of_week": "Sunday", "type": "Expense", "party_name": "QuickFix Logistics DXB", "trn": "MISSING", "net_aed": 8000.00, "vat_aed": 650.00, "gross_aed": 8650.00, "posted_by": "Accountant_1"},
        # Weekend manual round-sum entry
        {"entry_id": "JE-1009", "date": "2026-10-25", "day_of_week": "Sunday", "type": "Expense", "party_name": "Consultancy Retainer Cash", "trn": "MISSING", "net_aed": 15000.00, "vat_aed": 0.00, "gross_aed": 15000.00, "posted_by": "Admin_Override"},
    ]
    pd.DataFrame(gl_rows).to_csv("sample_data/general_ledger.csv", index=False)

    bank_rows = [
        {"bank_ref": "ENBD-8801", "date": "2026-10-04", "description": "INWARD TRANSFER AL WASL RETAIL", "amount_aed": 194250.00},
        {"bank_ref": "ENBD-8802", "date": "2026-10-13", "description": "INWARD TRANSFER EMIRATES HORIZON", "amount_aed": 252000.00},
        {"bank_ref": "ENBD-8803", "date": "2026-10-15", "description": "POS DEIRA OFFICE SUPPLIES", "amount_aed": -4410.00},
        {"bank_ref": "ENBD-8804", "date": "2026-10-18", "description": "WIRE GULF CLOUD IT SERVICES", "amount_aed": -13125.00},
        {"bank_ref": "ENBD-8805", "date": "2026-10-20", "description": "WIRE GULF CLOUD IT SERVICES", "amount_aed": -13125.00},
        {"bank_ref": "ENBD-8806", "date": "2026-10-22", "description": "TRANSFER PRIME FITOUT", "amount_aed": -9922.50},
        {"bank_ref": "ENBD-8807", "date": "2026-10-25", "description": "TRANSFER QUICKFIX LOGISTICS", "amount_aed": -8650.00},
        {"bank_ref": "ENBD-8808", "date": "2026-10-25", "description": "CASH WITHDRAWAL CONSULTANCY", "amount_aed": -15000.00},
        {"bank_ref": "ENBD-8809", "date": "2026-10-31", "description": "MONTHLY ACCOUNT & SWIFT FEES", "amount_aed": -472.50},
    ]
    pd.DataFrame(bank_rows).to_csv("sample_data/bank_statement.csv", index=False)
    print("Generated sample_data/general_ledger.csv and sample_data/bank_statement.csv")

if __name__ == "__main__":
    create_sample_company_data()
