"""One self-contained dashboard.html: embeds the MIS figures and exceptions, no external resources."""
import json

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Mini MIS Dashboard</title>
<style>
body{font-family:Arial,sans-serif;margin:16px;color:#222}
table{border-collapse:collapse;margin:8px 0}th,td{border:1px solid #bbb;padding:4px 8px;text-align:left}
td.num{text-align:right}th{background:#eee}h2{margin:18px 0 4px}
</style></head><body>
<h1>Mini MIS Dashboard</h1>
<label>Month <select id="month"></select></label>
<h2>MIS figures</h2><table id="mis"></table>
<h2>Top 5 vendors</h2><table id="vendors"></table>
<h2>Exceptions</h2>
<label>Type <select id="etype"></select></label> <span id="ecount"></span>
<table id="exc"></table>
<h2>Trend</h2><table id="trend"></table>
<script id="data" type="application/json">__DATA__</script>
<script>
var D = JSON.parse(document.getElementById("data").textContent);
var LABELS = [["revenue","Revenue"],["expenses","Expenses"],["net_cash_flow","Net cash flow"],
  ["closing_bank_balance","Closing bank balance"],["receivables_outstanding","Receivables outstanding"],
  ["payables_outstanding","Payables outstanding"],["unreconciled_count","Unreconciled count"],
  ["unreconciled_amount","Unreconciled amount"]];
function inr(n){
  var neg = n < 0, parts = Math.abs(n).toFixed(2).split("."), i = parts[0];
  var last = i.slice(-3), rest = i.slice(0, -3);
  if (rest) { rest = rest.replace(/\\B(?=(\\d{2})+(?!\\d))/g, ",") + ","; }
  return (neg ? "-" : "") + "\\u20b9" + rest + last + "." + parts[1];
}
function cell(row, text, num){ var td = document.createElement("td"); td.textContent = text; if (num) td.className = "num"; row.appendChild(td); }
function head(table, names){ table.textContent = ""; var tr = document.createElement("tr");
  names.forEach(function(n){ var th = document.createElement("th"); th.textContent = n; tr.appendChild(th); }); table.appendChild(tr); }
function option(sel, value, text){ var o = document.createElement("option"); o.value = value; o.textContent = text; sel.appendChild(o); }
var monthSel = document.getElementById("month"), typeSel = document.getElementById("etype");
D.months.forEach(function(m){ option(monthSel, m, m); });
option(typeSel, "", "all");
["unmatched","duplicate","amount_mismatch","needs_review"].forEach(function(t){ option(typeSel, t, t); });
function render(){
  var m = monthSel.value, f = D.mis[m], t = document.getElementById("mis");
  head(t, ["Figure","Value"]);
  LABELS.forEach(function(p){ var tr = document.createElement("tr"); cell(tr, p[1]);
    cell(tr, p[0] === "unreconciled_count" ? String(f[p[0]]) : inr(f[p[0]]), true); t.appendChild(tr); });
  var v = document.getElementById("vendors"); head(v, ["Vendor","Net amount"]);
  f.top_5_vendors.forEach(function(x){ var tr = document.createElement("tr"); cell(tr, x.vendor); cell(tr, inr(x.net_amount), true); v.appendChild(tr); });
  var e = document.getElementById("exc"); head(e, ["Source","Record","Type","Note"]);
  var rows = D.exceptions.filter(function(x){ return x.month === m && (!typeSel.value || x.exception_type === typeSel.value); });
  document.getElementById("ecount").textContent = rows.length + " shown";
  rows.forEach(function(x){ var tr = document.createElement("tr"); cell(tr, x.source); cell(tr, x.record_id); cell(tr, x.exception_type); cell(tr, x.note); e.appendChild(tr); });
}
var tr = document.getElementById("trend"); head(tr, ["Month","Revenue","Expenses","Net cash flow","Receivables","Payables"]);
D.months.forEach(function(m){ var f = D.mis[m], row = document.createElement("tr"); cell(row, m);
  ["revenue","expenses","net_cash_flow","receivables_outstanding","payables_outstanding"].forEach(function(k){ cell(row, inr(f[k]), true); });
  tr.appendChild(row); });
monthSel.onchange = render; typeSel.onchange = render; render();
</script></body></html>
"""


def embed(obj):
    """JSON text safe inside a <script> element: '<', '>' and '&' are written as unicode escapes."""
    text = json.dumps(obj, sort_keys=True)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def month_of_records(conn):
    dates = {}
    for vno, d in conn.execute("SELECT voucher_no, voucher_date FROM tally_vouchers"):
        dates[("tally", vno)] = d[:7]
    for tid, d in conn.execute("SELECT txn_id, txn_date FROM bank_transactions"):
        dates[("bank", tid)] = d[:7]
    return dates


def build_dashboard(conn, mis, exception_rows):
    """The dashboard page as text. Amounts stay raw numbers; the page formats them for display."""
    dates = month_of_records(conn)
    exceptions = [{"source": s, "record_id": r, "exception_type": t, "note": n,
                   "month": dates.get((s, r), "")} for s, r, t, n in exception_rows]
    data = {"months": sorted(mis), "mis": mis, "exceptions": exceptions}
    return PAGE.replace("__DATA__", embed(data))
