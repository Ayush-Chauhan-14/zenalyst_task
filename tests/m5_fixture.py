"""A small synthetic July-to-October input folder, shared by the block 5 tests (not a test itself)."""
import json
import os

SAP = """Posting Date,Document No,Document Type,Customer/Vendor ID,Customer/Vendor Name,Reference,Net Amount,GST Amount,Gross Amount,Due Date
01.07.2026,9000000001,Sales,C1,Acme Traders Pvt Ltd,INV-2101,1000.00,180.00,1180.00,31.07.2026
01.08.2026,5100000001,Purchase,V1,Bolt Supplies Ltd,BLT/1/26-27,2000.00,360.00,2360.00,31.08.2026
01.09.2026,9000000002,Sales,C1,Acme Traders Pvt Ltd,INV-2102,500.00,90.00,590.00,30.09.2026
01.10.2026,5100000002,Purchase,V1,Bolt Supplies Ltd,BLT/2/26-27,800.00,144.00,944.00,31.10.2026
"""
TALLY = """Date,Voucher Type,Voucher No,Party Ledger,Narration,Debit,Credit
3-Jul-26,Receipt,RCT-1,Acme Traders,"Recd from Acme Traders against Inv 2101, TDS deducted","1,160.00",
4-Aug-26,Payment,PMT-1,Bolt Supplies,Being payment to Bolt Supplies against bill no BLT/1/26-27,,"2,358.00"
3-Sep-26,Receipt,RCT-2,Acme Traders,"Recd from Acme Traders against Inv 2102, TDS deducted",580.00,
5-Oct-26,Payment,PMT-2,Bolt Supplies,Being payment to Bolt Supplies against bill no BLT/2/26-27,,943.00
"""
BANK = """Txn Date,Value Date,Description,Ref / Cheque No,Debit,Credit,Balance,Txn ID
03/07/2026,03/07/2026,RTGS CR-KARB0626117-ACME TRADERS PVT INV-2101,R1,,1160.00,11160.00,T1
05/08/2026,05/08/2026,NEFT DR-HDFC0966203-BOLT SUPPLIES,R2,2358.00,,8802.00,T2
03/09/2026,03/09/2026,RTGS CR-KARB0626117-ACME TRADERS PVT,R3,,580.00,9382.00,T3
06/10/2026,06/10/2026,NEFT DR-HDFC0966203-BOLT SUPPLIES,R4,943.00,,8439.00,T4
"""
OPENING = {"as_of": "2026-07-01", "tally_bank_ledger_opening_balance": 10000.0,
           "bank_statement_opening_balance": 10000.0, "note": "synthetic"}


def make_input(folder, sap=SAP, tally=TALLY, bank=BANK):
    """Write the four input files (plus an ignorable subfolder) into `folder`."""
    os.makedirs(folder, exist_ok=True)
    for name, text in (("sap_invoices.csv", sap), ("tally_vouchers.csv", tally), ("bank_statement.csv", bank)):
        with open(os.path.join(folder, name), "w", newline="", encoding="utf-8") as fh:
            fh.write(text)
    with open(os.path.join(folder, "opening_balances.json"), "w", encoding="utf-8") as fh:
        json.dump(OPENING, fh)
    sub = os.path.join(folder, "extra_subfolder")
    os.makedirs(sub, exist_ok=True)
    with open(os.path.join(sub, "matches.csv"), "w", encoding="utf-8") as fh:
        fh.write("not,a,real,file\n")
    return folder
