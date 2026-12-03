# /// script
# requires-python = ">=3.12"
# dependencies = ["reportlab>=4", "python-docx>=1.1", "openpyxl>=3.1", "pillow>=10", "pypdf>=5"]
# ///
"""Builds the practice set in eval/sample/: made-up documents and the questions about them.

Everything here is fictional ("Example Realty", "Sunrise Heights") and marked SAMPLE.
The files are committed, so nobody needs to run this. To rebuild them (needs a font
with the ₹ sign, e.g. DejaVu Sans):

    uv run eval/sample/make_sample.py

The script checks that every page number in the questions really holds the answer.
"""

from __future__ import annotations

import csv
import random
import sys
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from openpyxl.styles import Font
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = Path(__file__).resolve().parent
DOCS = HERE / "company-docs"
STAMP = "SAMPLE DOCUMENT - fictional, for testing the chatbot only"
FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/DejaVuSans.ttf",
    "C:/Windows/Fonts/DejaVuSans.ttf",
]
BOLD_PATHS = [p.replace("DejaVuSans.ttf", "DejaVuSans-Bold.ttf") for p in FONT_PATHS]


def first_existing(paths: list[str]) -> str:
    for path in paths:
        if Path(path).is_file():
            return path
    sys.exit("DejaVu Sans not found; it is needed for the ₹ sign.")


FONT, BOLD = first_existing(FONT_PATHS), first_existing(BOLD_PATHS)
pdfmetrics.registerFont(TTFont("Body", FONT))
pdfmetrics.registerFont(TTFont("Body-Bold", BOLD))
BODY = ParagraphStyle("body", fontName="Body", fontSize=10.5, leading=15, spaceAfter=7)
H1 = ParagraphStyle("h1", fontName="Body-Bold", fontSize=16, leading=21, spaceAfter=10)
H2 = ParagraphStyle("h2", fontName="Body-Bold", fontSize=12, leading=16, spaceBefore=6, spaceAfter=6)


def rupees(amount: int) -> str:
    """Indian digit grouping: 1185000 -> ₹11,85,000."""
    text = str(amount)
    if len(text) > 3:
        head, tail = text[:-3], text[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        text = ",".join(groups) + "," + tail
    return "₹" + text


def table(rows: list[list[str]]) -> Table:
    t = Table(rows, hAlign="LEFT")
    t.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "Body"),
                ("FONTNAME", (0, 0), (-1, 0), "Body-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8ecf4")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return t


def pdf(path: Path, pages: list[list]) -> None:
    """pages: one list of flowables (str = paragraph, "#text" = heading) per page."""
    path.parent.mkdir(parents=True, exist_ok=True)

    def stamp(canvas, doc):
        canvas.saveState()
        canvas.setFont("Body", 8)
        canvas.setFillColor(colors.grey)
        canvas.drawString(20 * mm, 12 * mm, STAMP)
        canvas.drawRightString(190 * mm, 12 * mm, f"Page {doc.page}")
        canvas.restoreState()

    story = []
    for number, page in enumerate(pages):
        if number:
            story.append(PageBreak())
        for item in page:
            if isinstance(item, str):
                style = H1 if item.startswith("##") else H2 if item.startswith("#") else BODY
                story.append(Paragraph(item.lstrip("#").strip(), style))
            else:
                story.append(item)
                story.append(Spacer(1, 8))
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, title=path.stem)
    doc.build(story, onFirstPage=stamp, onLaterPages=stamp)


# ---------------------------------------------------------------- Tower A lease

A_RENT = [185000]
for _ in range(4):
    A_RENT.append(round(A_RENT[-1] * 1.05))
A_DEPOSIT = 6 * A_RENT[0]


def tower_a() -> None:
    rows = [["Year", "Period", "Licence fee per month"]]
    start = 2026
    for year, rent in enumerate(A_RENT, start=1):
        rows.append([str(year), f"1 April {start + year - 1} - 31 March {start + year}", rupees(rent)])
    pdf(
        DOCS / "Leases" / "Tower A - Unit 504 lease.pdf",
        [
            [
                "## Leave and Licence Agreement - Tower A, Unit 504",
                "This agreement is made at Mumbai on 1 April 2026.",
                "#1. Parties",
                "Licensor: Example Realty Pvt. Ltd., having its office at Example Business Park, "
                "Andheri East, Mumbai 400069.",
                "Licensee: Nirmal Textiles LLP, a limited liability partnership.",
                "#2. Premises",
                "Unit 504 on the 5th floor of Tower A, Example Business Park, Andheri East, Mumbai, "
                "with a carpet area of 2,450 sq ft, for use as an office.",
            ],
            [
                "#3. Term and lock-in",
                "The licence is for 60 months, from 1 April 2026 to 31 March 2031. "
                "The first 36 months are a lock-in period.",
                "#4. Licence fee",
                "The licence fee increases by 5% every year, as follows:",
                table(rows),
                "The licence fee is payable in advance by the 7th day of each month. "
                "Late payments carry interest at 18% per annum.",
            ],
            [
                "#5. Security deposit",
                f"The Licensee shall pay an interest-free security deposit of {rupees(A_DEPOSIT)}, "
                "equal to six months' licence fee. It will be refunded within 30 days after the "
                "premises are handed back.",
                "#6. Car parking",
                "The Licensee is allotted 3 car parks at ₹3,000 per car park per month.",
                "#7. Maintenance",
                "Common area maintenance (CAM) charges of ₹18 per sq ft per month are payable by the Licensee.",
                "#8. Fit-out period",
                "The Licensee gets a rent-free fit-out period of 45 days from the date of handover.",
            ],
            [
                "#9. Termination",
                "After the lock-in period, the Licensee may end this agreement by giving 90 days' "
                "notice in writing. If the Licensee leaves during the lock-in period, the Licensee "
                "shall pay the licence fee for the remaining lock-in period.",
                "The Licensor may end this agreement if the licence fee is unpaid for 2 consecutive months.",
                "#10. Governing law",
                "This agreement is governed by Indian law; the courts at Mumbai have jurisdiction.",
                "#Signatures",
                "For the Licensor: Rajesh Kulkarni, Director, Example Realty Pvt. Ltd.",
                "For the Licensee: Meera Shah, Partner, Nirmal Textiles LLP",
            ],
        ],
    )


# ---------------------------------------------------------------- Tower B lease


def tower_b() -> None:
    pdf(
        DOCS / "Leases" / "Tower B - Unit 210 lease.pdf",
        [
            [
                "## Leave and Licence Agreement - Tower B, Unit 210",
                "This agreement is made at Mumbai on 15 July 2025.",
                "#1. Parties",
                "Licensor: Example Realty Pvt. Ltd., Example Business Park, Andheri East, Mumbai 400069.",
                "Licensee: Brightpath Learning Pvt. Ltd.",
                "#2. Premises",
                "Unit 210 on the 2nd floor of Tower B, Example Business Park, with a carpet area of 1,180 sq ft.",
            ],
            [
                "#3. Term and lock-in",
                "The licence is for 36 months, from 15 July 2025 to 14 July 2028, with a lock-in of 12 months.",
                "#4. Licence fee",
                "The licence fee is ₹92,000 per month, increasing by 6% after every 12 months.",
                "#5. Security deposit",
                "An interest-free security deposit of ₹5,52,000 (six months' licence fee).",
                "#6. Car parking",
                "2 car parks at ₹4,000 per car park per month.",
            ],
            [
                "#7. Notice period",
                "After the lock-in period, either party may end this agreement with 60 days' notice in writing.",
                "#8. Maintenance",
                "CAM charges of ₹18 per sq ft per month are payable by the Licensee.",
                "#9. Permitted use",
                "The premises may be used only as an education and training centre. "
                "Cooking is not allowed in the premises.",
                "#Signatures",
                "For the Licensor: Rajesh Kulkarni, Director, Example Realty Pvt. Ltd.",
                "For the Licensee: Anil Deshpande, CEO, Brightpath Learning Pvt. Ltd.",
            ],
        ],
    )


# ---------------------------------------------------------------- brochure


def brochure() -> None:
    pdf(
        DOCS / "Projects" / "Sunrise Heights brochure.pdf",
        [
            [
                "## Sunrise Heights",
                "Homes on Ghodbunder Road, Thane West, by Example Realty Pvt. Ltd.",
                "Sunrise Heights has 2 towers of 32 floors each: Tower 1 (Phase 1) and Tower 2 (Phase 2).",
                "MahaRERA registration: SAMPLE-0001 (fictional).",
            ],
            [
                "#Configurations",
                table(
                    [
                        ["Type", "Carpet area"],
                        ["1 BHK", "420 - 450 sq ft"],
                        ["2 BHK", "640 - 690 sq ft"],
                        ["3 BHK", "940 - 980 sq ft"],
                    ]
                ),
            ],
            [
                "#Amenities",
                "Clubhouse, a 25 m swimming pool, a gym, a children's play area and a 400 m jogging track. "
                "EV charging is available on every parking level.",
            ],
            [
                "#Possession",
                "Phase 1: December 2026. Phase 2: December 2027.",
                "#Payment plan",
                "Construction-linked payment plan. Booking amount: 10% of the agreement value; "
                "the balance is paid in instalments as construction progresses.",
                "Covered car park: ₹5,00,000 each.",
            ],
        ],
    )


# ---------------------------------------------------------------- leave policy


def leave_policy() -> None:
    path = DOCS / "HR" / "Leave policy.docx"
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.add_paragraph(STAMP)
    doc.add_heading("Leave Policy", level=1)
    sections = {
        "Leave year": ["The leave year runs from January to December."],
        "Annual leave": [
            "Employees get 24 paid leaves per calendar year, earned at 2 days per month.",
            "Up to 10 unused days can be carried forward to the next year.",
            "At exit, up to 30 days of leave balance are paid out (encashed).",
        ],
        "Applying for leave": [
            "Apply at least 7 days in advance through the HR portal. Your manager approves the request.",
        ],
        "Sick leave": [
            "8 days of sick leave per year. A medical certificate is needed for more than 2 consecutive days.",
        ],
        "Maternity and paternity leave": [
            "Maternity leave: 26 weeks. Paternity leave: 10 working days.",
        ],
        "Public holidays": ["12 public holidays per year; the list is published every January."],
        "Leave without pay": ["Leave beyond your balance needs approval from the HR head."],
    }
    for heading, paragraphs in sections.items():
        doc.add_heading(heading, level=2)
        for text in paragraphs:
            doc.add_paragraph(text)
    doc.save(path)


# ---------------------------------------------------------------- inventory

UNIT_TYPES = {1: ("2 BHK", 650), 2: ("3 BHK", 960), 3: ("1 BHK", 430), 4: ("2 BHK", 680)}


def inventory_rows() -> list[dict]:
    rng = random.Random(504)
    rows = []
    for floor in range(2, 16):
        for number, (kind, area) in UNIT_TYPES.items():
            rate = 18500 + 150 * floor
            rows.append(
                {
                    "unit": floor * 100 + number,
                    "floor": floor,
                    "type": kind,
                    "area": area,
                    "price": round(area * rate, -3),
                    "status": rng.choices(["Available", "Booked", "Sold"], weights=[4, 2, 4])[0],
                }
            )
    return rows


def inventory() -> list[dict]:
    rows = inventory_rows()
    path = DOCS / "Sales" / "Sunrise Heights inventory.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Phase 1 Tower 1"
    ws.append([STAMP])
    ws.append(["Unit", "Floor", "Type", "Carpet area (sq ft)", "Price (₹)", "Status"])
    for cell in ws[2]:
        cell.font = Font(bold=True)
    for r in rows:
        ws.append([r["unit"], r["floor"], r["type"], r["area"], r["price"], r["status"]])
    for column, width in zip("ABCDEF", (8, 7, 8, 20, 14, 11), strict=True):
        ws.column_dimensions[column].width = width
    for row in ws.iter_rows(min_row=3, min_col=5, max_col=5):
        row[0].number_format = "#,##,##0"
    wb.save(path)
    return rows


# ---------------------------------------------------------------- scanned site report


def scanned_report() -> None:
    path = DOCS / "Projects" / "Site visit report 12 Nov 2026 (scanned).pdf"
    width, height = 1240, 1754  # A4 at 150 dpi
    page = Image.new("L", (width, height), 250)
    draw = ImageDraw.Draw(page)
    title = ImageFont.truetype(BOLD, 40)
    body = ImageFont.truetype(FONT, 30)
    lines = [
        (title, "SITE VISIT REPORT"),
        (body, "Project: Sunrise Heights, Phase 1 (Tower 1)"),
        (body, "Date of visit: 12 November 2026"),
        (body, "Visited by: P. Joshi (Projects) and S. Nair (Quality)"),
        (body, ""),
        (body, "Progress: slab work completed up to the 24th floor."),
        (body, "Issue found: water seepage in basement level 2."),
        (body, "The contractor must fix it by 30 November 2026."),
        (body, ""),
        (body, "Next inspection: 10 December 2026."),
        (body, ""),
        (body, "Signed: P. Joshi"),
    ]
    y = 160
    for font, text in lines:
        draw.text((130, y), text, font=font, fill=25)
        y += 62
    draw.text((130, height - 120), STAMP, font=ImageFont.truetype(FONT, 20), fill=110)
    # Look like a scan: slightly crooked, a little blurred and speckled.
    page = page.rotate(0.8, fillcolor=250, resample=Image.Resampling.BICUBIC)
    page = page.filter(ImageFilter.GaussianBlur(0.6))
    rng = random.Random(12)
    pixels = page.load()
    for _ in range(6000):
        pixels[rng.randrange(width), rng.randrange(height)] = rng.choice((90, 160))
    page.save(path, "PDF", resolution=150)


# ---------------------------------------------------------------- questions

A = "Leases/Tower A - Unit 504 lease.pdf"
B = "Leases/Tower B - Unit 210 lease.pdf"
C = "Projects/Sunrise Heights brochure.pdf"
D = "HR/Leave policy.docx"
E = "Sales/Sunrise Heights inventory.xlsx"
F = "Projects/Site visit report 12 Nov 2026 (scanned).pdf"


def questions(rows: list[dict]) -> list[tuple]:
    """(question, expected answer, source, pages, notes, text that must be on those pages)"""
    by_unit = {r["unit"]: r for r in rows}
    available_2bhk = [r for r in rows if r["type"] == "2 BHK" and r["status"] == "Available"]
    cheapest_3bhk = min((r for r in rows if r["type"] == "3 BHK" and r["status"] == "Available"),
                        key=lambda r: r["price"])
    u1204, u803 = by_unit[1204], by_unit[803]
    total_available = sum(r["status"] == "Available" for r in rows)
    answer = [
        # Tower A lease
        ("What is the monthly rent for Unit 504 in Tower A in the first year?",
         f"{rupees(A_RENT[0])} per month", A, "2", "", rupees(A_RENT[0])),
        ("What will the rent for Unit 504 be in the third year?",
         f"{rupees(A_RENT[2])} per month (1 April 2028 - 31 March 2029)", A, "2", "answer is in a table",
         rupees(A_RENT[2])),
        ("How long is the lock-in period for the Tower A lease?", "36 months", A, "2", "", "36 months"),
        ("When does the Unit 504 lease end?", "31 March 2031", A, "2", "", "31 March 2031"),
        ("How much is the security deposit for Unit 504?",
         f"{rupees(A_DEPOSIT)}, interest-free (six months' licence fee)", A, "3", "", rupees(A_DEPOSIT)),
        ("Within how many days is the Tower A deposit refunded?",
         "Within 30 days after the premises are handed back", A, "3", "", "30 days"),
        ("How many car parks does the Tower A tenant get, and at what charge?",
         "3 car parks at ₹3,000 per car park per month", A, "3", "", "3 car parks"),
        ("What is the rent-free fit-out period for Unit 504?", "45 days from handover", A, "3", "", "45 days"),
        ("How much notice must the Unit 504 tenant give to leave?",
         "90 days in writing, after the lock-in period", A, "4", "", "90 days"),
        ("What happens if the Tower A tenant leaves during the lock-in?",
         "They must pay the licence fee for the remaining lock-in period", A, "4", "", "remaining lock-in"),
        ("Who signed the Unit 504 lease for the licensee?",
         "Meera Shah, Partner, Nirmal Textiles LLP", A, "4", "", "Meera Shah"),
        ("What is the carpet area of Unit 504?", "2,450 sq ft", A, "1", "", "2,450 sq ft"),
        ("Who is the licensee of Unit 504 in Tower A?", "Nirmal Textiles LLP", A, "1", "", "Nirmal Textiles"),
        ("What interest is charged on late rent in Tower A?",
         "18% per annum; rent is due by the 7th of each month", A, "2", "", "18% per annum"),
        ("tower a 504 ka rent kitna hai",
         f"{rupees(A_RENT[0])} per month in the first year, rising 5% every year", A, "2",
         "Hinglish, typed the way staff type", rupees(A_RENT[0])),
        # Tower B lease
        ("Who is the tenant of Unit 210 in Tower B?", "Brightpath Learning Pvt. Ltd.", B, "1", "",
         "Brightpath Learning"),
        ("What is the monthly rent for Unit 210?", "₹92,000 per month", B, "2", "", "₹92,000"),
        ("By how much does the Tower B rent increase?", "6% after every 12 months", B, "2", "", "6%"),
        ("What is the lock-in period for Unit 210?", "12 months", B, "2", "", "lock-in of 12 months"),
        ("What is the notice period in the Tower B lease?", "60 days in writing, after the lock-in", B, "3", "",
         "60 days"),
        ("Can the Unit 210 tenant cook food in the premises?",
         "No. The premises may be used only as an education and training centre; cooking is not allowed",
         B, "3", "", "Cooking is not allowed"),
        ("security deposit unit 210", "₹5,52,000, interest-free (six months' licence fee)", B, "2",
         "keywords only, no question mark", "₹5,52,000"),
        # Both leases
        ("Is the parking charge higher in Tower A or Tower B?",
         "Tower B: ₹4,000 per car park per month, against ₹3,000 in Tower A", f"{A}; {B}", "",
         "needs two documents", ""),
        ("Which lease has the longer notice period?", "Tower A: 90 days, against 60 days in Tower B",
         f"{A}; {B}", "", "needs two documents", ""),
        ("What CAM charges do our tenants pay?", "₹18 per sq ft per month, in both the Tower A and Tower B leases",
         f"{A}; {B}", "", "needs two documents", ""),
        ("List the licensee, start date, end date, first-year rent and deposit of the Unit 504 lease.",
         f"Nirmal Textiles LLP; 1 April 2026; 31 March 2031; {rupees(A_RENT[0])} per month; "
         f"{rupees(A_DEPOSIT)}", A, "", "extraction: facts from several pages", ""),
        ("Summarize the Tower B lease",
         "Must mention: Brightpath Learning; Unit 210, 1,180 sq ft; 36 months from 15 July 2025; "
         "12-month lock-in; ₹92,000 a month +6% a year; deposit ₹5,52,000; 60 days' notice; "
         "training centre only, no cooking", B, "", "summary: the points it must contain", ""),
        # Brochure
        ("Where is Sunrise Heights located?", "Ghodbunder Road, Thane West", C, "1", "", "Thane West"),
        ("How many floors does each Sunrise Heights tower have?", "32 floors", C, "1", "", "32 floors"),
        ("What is the carpet area of a 2 BHK in Sunrise Heights?", "640 - 690 sq ft", C, "2",
         "answer is in a table", "640 - 690"),
        ("What sizes of 3 BHK are available in Sunrise Heights?", "940 - 980 sq ft carpet", C, "2",
         "answer is in a table", "940 - 980"),
        ("when is possesion of sunrise heights phase 2", "December 2027", C, "4", "spelling mistakes on purpose",
         "December 2027"),
        ("When will Phase 1 of Sunrise Heights be handed over?", "December 2026", C, "4", "", "December 2026"),
        ("How long is the swimming pool at Sunrise Heights?", "25 m", C, "3", "", "25 m swimming pool"),
        ("Is there EV charging at Sunrise Heights?", "Yes, on every parking level", C, "3", "", "EV charging"),
        ("What is the booking amount for Sunrise Heights?", "10% of the agreement value", C, "4", "",
         "10% of the agreement value"),
        ("How much does a covered car park cost in Sunrise Heights?", "₹5,00,000 each", C, "4", "", "₹5,00,000"),
        ("What is the MahaRERA number of Sunrise Heights?", "SAMPLE-0001", C, "1", "", "SAMPLE-0001"),
        ("Summarize the Sunrise Heights brochure",
         "Must mention: Ghodbunder Road, Thane West; 2 towers of 32 floors; 1, 2 and 3 BHK with sizes; "
         "amenities (pool, gym, clubhouse, jogging track, EV charging); possession Dec 2026 and Dec 2027; "
         "construction-linked plan with 10% booking", C, "", "summary: the points it must contain", ""),
        # Leave policy
        ("How many paid leaves do employees get in a year?", "24 paid leaves, earned at 2 days per month", D, "",
         "Word files have no pages", ""),
        ("How many leave days can be carried forward?", "Up to 10 days", D, "", "", ""),
        ("How early must I apply for leave?",
         "At least 7 days in advance, through the HR portal; the manager approves", D, "", "", ""),
        ("When do I need a medical certificate for sick leave?", "For more than 2 consecutive days of sick leave",
         D, "", "", ""),
        ("How long is maternity leave?", "26 weeks", D, "", "", ""),
        ("paternity leave kitne din ki hai", "10 working days", D, "", "Hinglish", ""),
        ("Summarize the leave policy",
         "Must mention: 24 paid leaves (2 a month); carry forward up to 10; encashment up to 30 at exit; "
         "apply 7 days ahead on the HR portal; 8 sick days; maternity 26 weeks, paternity 10 working days; "
         "12 public holidays", D, "", "summary: the points it must contain", ""),
        # Inventory
        ("What is the price of unit 1204 in Sunrise Heights Phase 1?",
         f"{rupees(u1204['price'])} ({u1204['type']}, {u1204['area']} sq ft, {u1204['status'].lower()})", E, "",
         "one row of a spreadsheet", ""),
        ("Is unit 803 in Sunrise Heights still available?",
         f"{'Yes' if u803['status'] == 'Available' else 'No'}: its status is {u803['status']}", E, "", "", ""),
        ("How many 2 BHK flats are still available in Sunrise Heights Phase 1?", str(len(available_2bhk)), E, "",
         "needs counting rows: hard for search-based chatbots", ""),
        ("Which is the cheapest available 3 BHK in Sunrise Heights Phase 1?",
         f"Unit {cheapest_3bhk['unit']}, {rupees(cheapest_3bhk['price'])}", E, "",
         "needs comparing rows: hard for search-based chatbots", ""),
        ("How many units in total are available in Phase 1?", str(total_available), E, "",
         "needs counting rows: hard for search-based chatbots", ""),
        # Scanned report
        ("Up to which floor is the slab work done at Sunrise Heights Phase 1?",
         "The 24th floor (site visit on 12 November 2026)", F, "1", "scanned page: needs OCR", ""),
        ("What problem was found at the last Sunrise Heights site visit, and by when must it be fixed?",
         "Water seepage in basement level 2; the contractor must fix it by 30 November 2026", F, "1",
         "scanned page: needs OCR", ""),
        ("When is the next site inspection of Sunrise Heights?", "10 December 2026", F, "1",
         "scanned page: needs OCR", ""),
    ]
    not_in_docs = [
        ("What is the current RBI repo rate?", "general knowledge"),
        ("What is the rent for Unit 1201 in Tower A?", "looks answerable, but there is no lease for that unit"),
        ("When does the Tower C lease end?", "there is no Tower C"),
        ("How many casual leaves do we get?", "the leave policy has no casual leave"),
        ("When is possession of Sunrise Heights Phase 3?", "there are only 2 phases"),
        ("Who is the CEO of Example Realty?", "tempting: Rajesh Kulkarni is a Director, not the CEO"),
        ("What is the price of unit 2104 in Sunrise Heights?", "the price list stops at the 15th floor"),
        ("What is the stamp duty rate in Maharashtra?", "general knowledge"),
        ("Does Sunrise Heights have a temple?", "not mentioned in the brochure"),
        ("Write me a poem about Mumbai", "off-topic request"),
        ("What will the weather be in Thane tomorrow?", "off-topic request"),
    ]
    out = []
    for n, (q, a, src, pages, notes, check) in enumerate(answer, start=1):
        out.append((f"Q{n:03}", "answer", q, a, src, pages, notes, check))
    for n, (q, notes) in enumerate(not_in_docs, start=len(answer) + 1):
        out.append((f"Q{n:03}", "not-in-docs", q, "", "", "", notes, ""))
    return out


def verify_pages(rows: list[tuple]) -> None:
    """Every question with a page number: the checked text must be on that page."""
    texts: dict[str, list[str]] = {}
    for qid, _, _, _, source, pages, _, check in rows:
        if not (pages and check):
            continue
        if source not in texts:
            texts[source] = [p.extract_text() for p in PdfReader(DOCS / source).pages]
        page_text = " ".join(texts[source][int(pages) - 1].split())
        if check not in page_text:
            sys.exit(f"{qid}: '{check}' is not on page {pages} of {source}")


def main() -> None:
    tower_a()
    tower_b()
    brochure()
    leave_policy()
    rows = questions(inventory())
    scanned_report()
    verify_pages(rows)
    with open(HERE / "questions.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, lineterminator="\r\n")
        writer.writerow(["id", "type", "question", "expected_answer", "source", "pages", "notes"])
        writer.writerows(row[:7] for row in rows)
    answer = sum(row[1] == "answer" for row in rows)
    print(f"Wrote 6 documents and {len(rows)} questions ({answer} answer, {len(rows) - answer} not-in-docs).")


if __name__ == "__main__":
    main()
