"""
export_pdf.py — Exports a diagnostic report (system data + flagged issues +
optionally the copilot's explanation text) as a downloadable PDF file.
"""

import time
import os
from fpdf import FPDF


def generate_pdf_report(report: dict, flags: dict, explanation_text: str = None, output_path: str = None) -> str:
    if output_path is None:
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        output_path = f"copilot_report_{timestamp}.pdf"

    pdf = FPDF()
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "Local Copilot - Diagnostic Report", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 8, f"Generated: {report.get('timestamp', 'unknown')}", new_x="LMARGIN", new_y="NEXT")
    sysinfo = report.get("system", {})
    pdf.cell(0, 8, f"Host: {sysinfo.get('hostname', '?')} ({sysinfo.get('os', '?')})", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "System Overview", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    mem = report.get("memory", {})
    disk = report.get("disk", {})
    pdf.cell(0, 6, f"CPU: {report.get('cpu', {}).get('percent_total', '?')}%", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, f"Memory used: {mem.get('used_percent', '?')}% ({mem.get('available_gb', '?')} GB available)", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, f"Disk used: {disk.get('used_percent', '?')}%", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Flagged Issues", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    if flags.get("nothing_flagged"):
        pdf.cell(0, 6, "No issues found.", new_x="LMARGIN", new_y="NEXT")
    else:
        for p in flags.get("high_cpu_processes", []):
            pdf.multi_cell(pdf.epw, 6, f"- High CPU: {p['name']} (PID {p['pid']}) at {p['cpu_percent']}%")
        for c in flags.get("external_connections", []):
            pdf.multi_cell(pdf.epw, 6, f"- External connection: {c['process']} -> {c['remote']}")
        if flags.get("memory_warning"):
            pdf.multi_cell(pdf.epw, 6, f"- Memory warning: {flags.get('memory_used_percent')}% used")
        if flags.get("disk_warning"):
            pdf.multi_cell(pdf.epw, 6, f"- Disk warning: {flags.get('disk_used_percent')}% used")

    if explanation_text:
        pdf.ln(4)
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Copilot Explanation", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(pdf.epw, 6, explanation_text)

    pdf.output(output_path)
    return os.path.abspath(output_path)
