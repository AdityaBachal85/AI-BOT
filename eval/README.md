# The test set

`eval/questions.csv` is a list of real questions with known answers. Every later step
of the chatbot (search, answers, summaries) is measured against it. Without it, you
can't tell whether a change made the chatbot better or worse.

The file quotes company documents, so it stays on your PC: it is not uploaded to GitHub,
like `company-docs/`. Keep a backup next to your documents.

## Practice set

`eval/sample/` is a complete, made-up example: six documents in `eval/sample/company-docs/`
(two leases, a project brochure, a leave policy, a price list in Excel and a scanned site
report) and 65 questions about them in `eval/sample/questions.csv`. Everything in it is
fictional and marked SAMPLE, so it is safe on GitHub. Open the documents and the questions
side by side to see what good questions look like; the chatbot is also tested on it.

```powershell
cd $HOME\Documents\AI-BOT\pipeline
uv run companyai questions --sample
```

Don't copy these files into your own `company-docs` or `eval\questions.csv`: they are
about made-up companies and would mix with your real documents.

## 1. Create the file

In the repository folder:

```powershell
# Windows PowerShell
cd $HOME\Documents\AI-BOT
copy eval\questions.example.csv eval\questions.csv
start eval\questions.csv
```
```sh
# Mac / Linux
cp eval/questions.example.csv eval/questions.csv
```

It opens in Excel. The rows in it are made-up examples: read them, then replace them with
your own. **Save with File > Save As > "CSV UTF-8 (Comma delimited)"**, so that ₹ and
Hindi or Marathi text survive.

## 2. Fill it in

| Column | What to write |
|---|---|
| `id` | Q001, Q002, ... Any unique label. |
| `type` | `answer` if the documents contain the answer. `not-in-docs` if they don't (the chatbot must then say so). |
| `question` | The question exactly as staff would type it, spelling mistakes included. |
| `expected_answer` | The correct answer, short. For a summary, list the points it must contain. Empty for `not-in-docs`. |
| `source` | The file in `company-docs` that holds the answer, e.g. `Leases/Tower A lease.pdf`. Just the file name is fine when no other file has the same name. Two or more files: separate them with `;`. Empty for `not-in-docs`. |
| `pages` | Optional. The PDF page with the answer: `4`, `4-6` or `4; 9`. Use the page number your PDF viewer shows, not the number printed on the page. Leave empty for Word and Excel files, and when there are several sources. |
| `notes` | Optional. Anything useful, e.g. "answer is in a table" or "scanned page". |

## 3. What makes a good test set

Aim for **at least 50 `answer` and 10 `not-in-docs` questions**. Start with 20; more can
be added at any time.

- **Ask the people who will use it.** Ask sales, accounts, legal and HR for the questions
  they actually look up in documents. Their wording is the best test.
- **Spread across documents.** A few questions per important document rather than 20 on one.
  The check below lists documents that have no questions yet.
- **Mix the kinds of questions:**
  - facts and numbers: rent, dates, areas, notice periods
  - answers that sit in a **table** or on a **scanned page** (the hardest for any chatbot)
  - answers that need **two documents** ("Which tower has the higher parking charge?")
  - **summaries** ("Summarize the leave policy")
  - **extraction** ("List the parties, start date and rent in the Unit 504 lease")
- **`not-in-docs` questions should be tempting.** Include general knowledge ("What is the
  repo rate?") and, more importantly, questions that *look* answerable but aren't: a unit,
  tenant or project that has no document.
- Write the expected answer from the document, not from memory.

## 4. Check it

Every time you edit the file, run the check. It finds typos in file names, missing
answers and duplicate questions, and shows which documents still have no questions.

```powershell
# Windows PowerShell (uv is already installed if you used start-windows.ps1)
cd $HOME\Documents\AI-BOT\pipeline
uv sync
uv run companyai questions
```
```sh
# Mac / Linux
cd pipeline && uv sync && uv run companyai questions
```

`uv sync` is only needed the first time. Example output:

```
Test set:  C:\Users\you\Documents\AI-BOT\eval\questions.csv
Documents: C:\Users\you\Documents\AI-BOT\company-docs  (12 files)

[FAIL] row 6 (Q005): source "Tower B leese.pdf" is not in company-docs. Did you mean "Leases/Tower B lease.pdf"?
[WARN] 23 "answer" questions; aim for at least 50.

Usable questions: 23 answer, 4 not-in-docs

Questions per document:
    6  Leases/Tower A lease.pdf
    ...

Documents with no questions yet (3):
       HR/Travel policy.pdf
       ...
```

`[FAIL]` rows must be fixed; `[WARN]` lines are suggestions. When there are no `[FAIL]`
lines, the test set is ready for step 2 (search).
