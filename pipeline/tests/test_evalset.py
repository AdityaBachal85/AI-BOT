from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from companyai import cli, evalset
from companyai.config import Settings
from companyai.evalset import Passage

DOCS = ["HR/Leave policy.docx", "Leases/Tower A lease.pdf", "Leases/Tower B lease.pdf", "Price list.xlsx"]
HEADER = "id,type,question,expected_answer,source,pages,notes\n"
REPO_ROOT = Path(__file__).resolve().parents[2]


def load(rows: str, documents=DOCS) -> evalset.Report:
    return evalset.load(HEADER + rows, documents)


# ---------------------------------------------------------------- documents


def test_list_documents_skips_hidden_underscore_and_office_lock_files(tmp_path):
    for name in ["a.pdf", "_README.md", ".hidden", "~$a.docx", "sub/b.docx", "_drafts/c.pdf", ".git/x"]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    assert evalset.list_documents(tmp_path) == ["a.pdf", "sub/b.docx"]


def test_list_documents_of_missing_folder(tmp_path):
    assert evalset.list_documents(tmp_path / "nope") == []


@pytest.mark.parametrize(
    "written",
    [
        "Leases/Tower A lease.pdf",
        "Leases\\Tower A lease.pdf",
        "leases/tower a LEASE.pdf",
        "company-docs/Leases/Tower A lease.pdf",
        "Tower A lease.pdf",
        "  Tower A lease.pdf ",
    ],
)
def test_match_document_accepts_the_ways_people_write_a_file(written):
    assert evalset.match_document(written, DOCS) == ("Leases/Tower A lease.pdf", "")


def test_match_document_suggests_a_close_name():
    document, reason = evalset.match_document("Leases/Tower A leese.pdf", DOCS)
    assert document is None
    assert 'Did you mean "Leases/Tower A lease.pdf"?' in reason


def test_match_document_ambiguous_file_name():
    document, reason = evalset.match_document("lease.pdf", ["a/lease.pdf", "b/lease.pdf"])
    assert document is None
    assert "several files" in reason and "a/lease.pdf" in reason


# ---------------------------------------------------------------- reading


def test_example_file_is_valid_apart_from_its_made_up_documents():
    text = evalset.decode((REPO_ROOT / "eval" / "questions.example.csv").read_bytes())
    documents = [
        "Leases/Tower A - Unit 504 lease.pdf",
        "Leases/Tower B - Unit 210 lease.pdf",
        "Sales/Sunrise Heights inventory.xlsx",
        "HR/Leave policy.docx",
        "Projects/Sunrise Heights brochure.pdf",
    ]
    report = evalset.load(text, documents)
    assert report.errors == []
    assert len(report.answerable) == 6
    assert len(report.not_in_docs) == 3
    assert report.answerable[0].expected_answer.startswith("₹1,85,000")
    assert report.unused_documents() == []


def test_valid_rows():
    report = load(
        'Q1,answer,What is the rent?,"₹1,85,000",Tower A lease.pdf,3-4,table\n'
        "Q2,Not-In-Docs,What is the repo rate?,,,,\n"
        "Q3,answer,Compare parking,B is higher,Tower A lease.pdf; Leases/Tower B lease.pdf,,\n"
    )
    assert report.errors == []
    q1, q2, q3 = report.questions
    assert q1.sources == ("Leases/Tower A lease.pdf",)
    assert q1.pages == frozenset({3, 4})
    assert q1.expected_answer == "₹1,85,000"
    assert q1.row == 2
    assert q2.type == evalset.NOT_IN_DOCS
    assert q3.sources == ("Leases/Tower A lease.pdf", "Leases/Tower B lease.pdf")
    assert report.per_document()["Leases/Tower A lease.pdf"] == 2
    assert report.unused_documents() == ["HR/Leave policy.docx", "Price list.xlsx"]


def test_row_errors_are_reported_with_row_and_id():
    report = load(
        "Q1,answer,What is the rent?,,Tower C lease.pdf,,\n"
        "Q1,maybe,,x,,,\n"
        ",not-in-docs,Repo rate?,,Price list.xlsx,2,\n"
        "Q4,answer,Rent?,5,Tower A lease.pdf; Tower B lease.pdf,3,\n"
        "Q5,answer,Rent?,5,Tower A lease.pdf,three,\n"
    )
    assert report.questions == []
    errors = "\n".join(report.errors)
    assert "row 2 (Q1): expected_answer is empty" in errors
    assert 'row 2 (Q1): source "Tower C lease.pdf" is not in company-docs.' in errors
    assert 'row 3 (Q1): id "Q1" is also used in row 2' in errors
    assert 'row 3 (Q1): type must be "answer" or "not-in-docs", not "maybe"' in errors
    assert "row 3 (Q1): question is empty" in errors
    assert "row 4: id is empty" in errors
    assert "row 4: a not-in-docs question has no source" in errors
    assert "row 4: a not-in-docs question has no pages" in errors
    assert "row 5 (Q4): pages only work with one source" in errors
    assert 'row 6 (Q5): pages: "three" is not a page number' in errors


def test_warnings_for_duplicates_and_too_few_questions():
    report = load(
        "Q1,answer,What is  the rent?,5,Price list.xlsx,,\nQ2,answer,what is the rent?,5,Price list.xlsx,,\n"
    )
    assert report.errors == []
    assert "row 3 (Q2): same question as row 2" in report.warnings
    assert '2 "answer" questions; aim for at least 50.' in report.warnings
    assert '0 "not-in-docs" questions; aim for at least 10.' in report.warnings


def test_excel_leftovers_are_tolerated():
    # Header with spaces and capitals, a semicolon-separated file, empty trailing rows,
    # rows shorter than the header and no notes/pages columns at all.
    text = (
        "ID;Type;Question;Expected Answer;Source\n"
        "Q1;answer;Rent?;5;Price list.xlsx\n"
        ";;;;\n"
        "Q2;not-in-docs;Repo?\n"
    )
    report = evalset.load(text, DOCS)
    assert report.errors == []
    assert [q.id for q in report.questions] == ["Q1", "Q2"]


def test_missing_columns_shows_the_first_row_and_empty_file():
    error = evalset.load("Question,Answer,File\nRent?,5,a.pdf\n", DOCS).errors[0]
    assert "No header row found" in error
    assert '(the first row now is: "Question, Answer, File")' in error
    assert "empty" in evalset.load("", DOCS).errors[0]
    assert "empty" in evalset.load("\n\n", DOCS).errors[0]


def test_title_rows_above_the_header_are_skipped():
    report = evalset.load(
        "DBOT test questions,,,\n\n" + HEADER + "Q1,answer,Rent?,5,Price list.xlsx,,\n", DOCS
    )
    assert report.errors == []
    assert report.questions[0].row == 4


def test_unicode_text_from_excel_is_read():
    text = "id\ttype\tquestion\texpected_answer\tsource\nQ1\tanswer\tRent?\t₹5\tPrice list.xlsx\n"
    report = evalset.load(evalset.decode(text.encode("utf-16")), DOCS)
    assert report.errors == []
    assert report.questions[0].expected_answer == "₹5"


def test_excel_workbook_renamed_to_csv(tmp_path):
    workbook = tmp_path / "questions.csv"
    workbook.write_bytes(b"PK\x03\x04 rest of a zip file")
    report = evalset.load_file(workbook, tmp_path)
    assert len(report.errors) == 1
    assert "Excel workbook (.xlsx), not a CSV file" in report.errors[0]


def test_test_set_inside_company_docs_is_an_error():
    report = load(
        "Q1,answer,Rent?,5,Price list.xlsx,,\n", documents=[*DOCS, "questions.csv", "eval/My Questions.xlsx"]
    )
    assert len(report.errors) == 2
    assert report.errors[0].startswith('"questions.csv" is in company-docs. Move it out')
    assert "My Questions.xlsx" in report.errors[1]


def test_no_documents_is_one_clear_error_not_one_per_row():
    report = load("Q1,answer,Rent?,5,Price list.xlsx,,\nQ2,answer,Rent?,5,x.pdf,,\n", documents=[])
    assert report.errors == ["No documents found in company-docs. Put the documents there first."]


def test_decode_utf8_with_bom_and_windows_code_page():
    assert evalset.decode("﻿id,₹".encode()) == "id,₹"
    assert evalset.decode("café".encode("cp1252")) == "café"


@pytest.mark.parametrize(
    ("text", "pages"),
    [("4", {4}), ("4-6", {4, 5, 6}), ("4; 9", {4, 9}), ("4, 9-10", {4, 9, 10}), ("2–3", {2, 3}), ("", set())],
)
def test_parse_pages(text, pages):
    assert evalset.parse_pages(text) == frozenset(pages)


@pytest.mark.parametrize("text", ["0", "6-4", "p4", "1-1000"])
def test_parse_pages_rejects(text):
    with pytest.raises(ValueError):
        evalset.parse_pages(text)


# ---------------------------------------------------------------- scoring


def test_score_retrieval_hit_rate_and_mrr():
    report = load(
        "Q1,answer,rent,5,Tower A lease.pdf,3,\n"
        "Q2,answer,parking,5,Tower B lease.pdf,,\n"
        "Q3,answer,leave,5,HR/Leave policy.docx,,\n"
        "Q4,not-in-docs,repo rate,,,,\n"
    )
    results = {
        # right document, wrong page first; right page second -> rank 2
        "rent": [
            Passage("Leases/Tower A lease.pdf", frozenset({9})),
            Passage("Leases/Tower A lease.pdf", frozenset({2, 3})),
        ],
        "parking": [Passage("Leases/Tower B lease.pdf", frozenset({1}))],  # no pages asked -> rank 1
        "leave": [Passage("Price list.xlsx")] * 5 + [Passage("HR/Leave policy.docx")],  # only at rank 6
    }
    asked = []

    def search(question: str):
        asked.append(question)
        return results[question]

    score = evalset.score_retrieval(report.questions, search, k=5)
    assert asked == ["rent", "parking", "leave"]  # not-in-docs questions aren't searched
    assert score.total == 3
    assert score.hits == 2
    assert score.hit_rate == pytest.approx(2 / 3)
    assert score.mrr == pytest.approx((1 / 2 + 1) / 3)
    assert score.first == 1
    assert score.first_rate == pytest.approx(1 / 3)
    assert [q.id for q in score.misses] == ["Q3"]


def test_passage_without_pages_counts_for_any_page():
    question = load("Q1,answer,rent,5,Tower A lease.pdf,3,\n").questions[0]
    assert evalset.is_hit(question, Passage("Leases/Tower A lease.pdf"))
    assert not evalset.is_hit(question, Passage("Leases/Tower B lease.pdf"))


def test_score_of_empty_set():
    score = evalset.score_retrieval([], lambda q: [])
    assert (score.hit_rate, score.mrr) == (0.0, 0.0)


# ---------------------------------------------------------------- command


def run_questions(monkeypatch, tmp_path, csv_text: str | None):
    docs = tmp_path / "company-docs"
    (docs / "Leases").mkdir(parents=True)
    (docs / "Leases" / "Tower A lease.pdf").write_text("x")
    (docs / "Price list.xlsx").write_text("x")
    questions = tmp_path / "questions.csv"
    if csv_text is not None:
        questions.write_bytes(csv_text.encode("utf-8-sig"))
    settings = Settings(_env_file=None, docs_dir=docs, questions_file=questions)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    return CliRunner().invoke(cli.app, ["questions"])


def test_questions_command_ok(monkeypatch, tmp_path):
    result = run_questions(monkeypatch, tmp_path, HEADER + "Q1,answer,Rent?,₹5,tower a lease.pdf,2,\n")
    assert result.exit_code == 0, result.output
    assert "(2 files)" in result.output
    assert "Usable questions: 1 answer, 0 not-in-docs" in result.output
    assert "    1  Leases/Tower A lease.pdf" in result.output
    assert "Documents with no questions yet (1):" in result.output
    assert "Price list.xlsx" in result.output
    assert "[WARN]" in result.output
    assert "No errors. See the warnings above." in result.output


def test_questions_command_fails_on_errors(monkeypatch, tmp_path):
    result = run_questions(monkeypatch, tmp_path, HEADER + "Q1,answer,Rent?,5,Tower Z.pdf,,\n")
    assert result.exit_code == 1
    assert '[FAIL] row 2 (Q1): source "Tower Z.pdf" is not in company-docs.' in result.output
    assert "1 problem(s) to fix" in result.output


def test_questions_command_explains_how_to_create_the_file(monkeypatch, tmp_path):
    result = run_questions(monkeypatch, tmp_path, None)
    assert result.exit_code == 1
    assert "copy eval\\questions.example.csv eval\\questions.csv" in result.output


def test_command_with_no_documents_gives_one_error(monkeypatch, tmp_path):
    questions = tmp_path / "questions.csv"
    questions.write_text(HEADER + "Q1,answer,Rent?,5,a.pdf,,\n")
    settings = Settings(_env_file=None, docs_dir=tmp_path / "company-docs", questions_file=questions)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    result = CliRunner().invoke(cli.app, ["questions"])
    assert result.exit_code == 1
    assert result.output.count("[FAIL]") == 1
    assert "Usable questions: 0 answer" in result.output
    assert "Copy the documents into that folder" in result.output
    assert "Fix them in Excel" not in result.output


def test_sample_set_is_complete_and_valid():
    sample = Settings(_env_file=None).resolved(REPO_ROOT).sample()
    report = evalset.load_file(sample.questions_file, sample.docs_dir)
    assert report.errors == []
    assert report.warnings == []
    assert len(report.documents) == 6
    assert report.unused_documents() == []
    assert len(report.answerable) >= evalset.GOAL_ANSWER
    assert len(report.not_in_docs) >= evalset.GOAL_NOT_IN_DOCS


def test_questions_command_sample(monkeypatch):
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(_env_file=None).resolved(REPO_ROOT))
    result = CliRunner().invoke(cli.app, ["questions", "--sample"])
    assert result.exit_code == 0, result.output
    assert "(6 files)" in result.output
    assert "[FAIL]" not in result.output and "[WARN]" not in result.output
    assert "No errors." in result.output
