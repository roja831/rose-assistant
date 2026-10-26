import os
import sys
import uuid
from datetime import datetime

# Set test environment
os.environ["ROSE_SECRET_KEY"] = "test_secret_key_1234567890_abcdef"

# Insert backend path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.modules.email_assistant import (
    _generate_deliverable_pdf,
    _generate_deliverable_pptx,
    _generate_deliverable_docx,
    _generate_work_deliverable,
)

def run_tests():
    print("=== Testing Deliverable Generators ===")
    sample_text = """# Executive Summary
The project demonstrated exceptional performance across all target metrics.
- Increased user retention by 42%
- Decreased API latency by 180ms
- Achieved 99.95% service uptime

# Slide 2: Strategic Initiatives
- Launch proactive assistance modules
- Enable unified calendar and timeline sync
- Roll out rich export documents (PDF, PPTX, DOCX)

# Conclusion and Recommendations
Final sign-off achieved. Ready for production deployment."""

    # 1. Test PDF
    pdf_url, pdf_type = _generate_work_deliverable("Quarterly Strategy Report", sample_text, "pdf", "team@example.com")
    assert pdf_type == "pdf", f"Expected pdf, got {pdf_type}"
    assert os.path.exists(pdf_url.lstrip("/")), f"PDF file does not exist: {pdf_url}"
    print(f"PASS: Generated PDF Deliverable -> {pdf_url}")

    # 2. Test PPTX
    pptx_url, pptx_type = _generate_work_deliverable("Q3 Product Roadmap", sample_text, "pptx", "manager@example.com")
    assert pptx_type == "pptx", f"Expected pptx, got {pptx_type}"
    assert os.path.exists(pptx_url.lstrip("/")), f"PPTX file does not exist: {pptx_url}"
    print(f"PASS: Generated PPTX Deliverable -> {pptx_url}")

    # 3. Test DOCX
    docx_url, docx_type = _generate_work_deliverable("Project Guidelines Document", sample_text, "docx", "client@example.com")
    assert docx_type == "docx", f"Expected docx, got {docx_type}"
    assert os.path.exists(docx_url.lstrip("/")), f"DOCX file does not exist: {docx_url}"
    print(f"PASS: Generated DOCX Deliverable -> {docx_url}")

    print("\nALL BACKEND DELIVERABLE TESTS PASSED!")

if __name__ == "__main__":
    run_tests()
