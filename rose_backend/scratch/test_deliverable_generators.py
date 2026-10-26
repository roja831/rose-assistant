import os
import uuid
from datetime import datetime
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
import docx
from docx.shared import Inches as DInches, Pt as DPt, RGBColor as DRGBColor
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.pagesizes import A4

def test():
    os.makedirs("static/exports", exist_ok=True)
    
    # 1. Test PPTX
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    tb = s.shapes.add_textbox(Inches(1), Inches(1), Inches(10), Inches(4))
    tb.text_frame.text = "Hello PPTX Deliverable"
    pptx_path = "static/exports/test_sample.pptx"
    prs.save(pptx_path)
    print("PPTX created:", os.path.exists(pptx_path))

    # 2. Test DOCX
    doc = docx.Document()
    doc.add_heading("Hello DOCX Deliverable", level=1)
    doc.add_paragraph("This is a sample document deliverable.")
    docx_path = "static/exports/test_sample.docx"
    doc.save(docx_path)
    print("DOCX created:", os.path.exists(docx_path))

if __name__ == "__main__":
    test()
