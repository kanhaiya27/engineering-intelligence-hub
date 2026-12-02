# Navigation labels: step-by-step guide (Windows)

**For:** Sanvi Bhardwaj and Avaneesh Kumar Verma. You two label **every** task: 36 tasks each.
Aryan Gupta does not label navigation (WORK_PLAN C53a), and since 2026-12-02 does no review work at all (C54).
(Checking benchmark tasks and blind rating have their own guide: `docs/REVIEW_GUIDE_BENCHMARK.md`.)

**What you do.** For each task you get a question about Flask or FastAPI and its correct answer.
You write down which files from the project a careful person would **need** to read to give
that answer. Your list is the answer key used later to grade the system. The other person
does the same, separately, and we measure how well your two lists agree.

**How long.** About 6–10 minutes per task (estimate), so about 4–6 hours for all 36.
Right now **16 tasks are open**. The other **20 are on hold** until their corrections have
been reviewed. They open later by themselves, and you get them after a `git pull`.

Every command below is typed in the **Command Prompt** (Start menu → type `cmd` → Enter).
Type each line and press Enter. Text after `REM` is only an explanation.

---

## Part 1: One-time setup on a new laptop (about 20 minutes)

**Step 1. Install two programs** (normal installers, default options):

- **Git**: https://git-scm.com/download/win
- **Python 3.11**: https://www.python.org/downloads/release/python-3119/ → "Windows installer (64-bit)".
  On the first screen, tick **"Add python.exe to PATH"**.

Then open a **new** Command Prompt and check both:

```
git --version
py -3.11 --version
```

You should see `git version ...` and `Python 3.11...`.

**Step 2. Download the project** (Avaneesh gives your GitHub account access first; sign in when a
window asks):

```
cd %USERPROFILE%\Documents
git clone https://github.com/kanhaiya27/engineering-intelligence-hub.git
cd engineering-intelligence-hub
```

**Step 3. Create the Python environment and install** (takes a minute or two):

```
py -3.11 -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements-review.txt
```

After `activate.bat` the line starts with `(.venv)`. That means it worked.

**Step 4. Add the knowledge bundle.** It is not in the download. Avaneesh gives you the file
`eih_research_3e63221f.zip` (on a pen drive or by mail). Save it in your **Downloads** folder, then:

```
mkdir okf_bundles
tar -xf %USERPROFILE%\Downloads\eih_research_3e63221f.zip -C okf_bundles
```

Do not open, change or "fix" anything inside `okf_bundles`.

**Step 5. Check that everything works:**

```
python scripts\review.py nav-progress --reviewer Sanvi
```

You should see:

```
Bundle OK: eih_research @ sha256:3e63221f...
Sanvi Bhardwaj: 0 of 36 tasks labelled (0 min). Open now: 16. On hold: 20.
```

If it says `Refused: bundle 'eih_research' changed` or `not found`, redo Step 4 or tell Avaneesh.

---

## Part 2: Every time you label

**Step 1. Open the project and get the latest version:**

```
cd %USERPROFILE%\Documents\engineering-intelligence-hub
.venv\Scripts\activate.bat
git pull
```

**Step 2. See your next task** (this also starts a timer):

```
python scripts\review.py nav-next --reviewer Sanvi
```

It shows something like this. **This example is made up: it is not a real task, and the ids
`eih-phase1-example-000`, `code/example/a.py` and `code/example/b.py` do not exist.** Your screen shows a
real task with real ids.

```
NAVIGATION LABEL eih-phase1-example-000   split dev   labelled by 2 people, independently (blind)
bundle eih_research @ sha256:3e63221fe58119c9dd6c298f3ebfcbf3fa8cc18b6b869b1a3a93811139a02bcc
repository example/example   stage=development  type=code_explanation
QUESTION
(the question)
REFERENCE ANSWER
(the correct answer)
THE TASK CITES
  - (file and lines the answer comes from)
CONCEPTS OF example/example IN THE BUNDLE (...)
  code/example/a.py   - (one-line description)
  code/example/b.py   - (one-line description)
  ...
  repositories/example   - (one-line description)
```

Each line under CONCEPTS is one file of the project ("concept"), with a short description.

**Step 3. Read the concepts you are unsure about.** Add `.md` to the concept id and change `/` to `\`.
For the made-up concept `code/example/a.py` that would be:

```
notepad okf_bundles\eih_research\code\example\a.py.md
```

**Step 4. Record your label** for that task. Copy the concept ids **exactly** as listed, separated by
commas, **no spaces**. With the made-up example above:

```
python scripts\review.py nav-label eih-phase1-example-000 --reviewer Sanvi --concepts code/example/a.py,code/example/b.py
```

> **Not a real task.** `eih-phase1-example-000`, `code/example/a.py` and `code/example/b.py` only show
> **how to type** the command; typed as they are, the tool refuses them. Use the task id and concept ids
> that `nav-next` shows you, and decide the concepts yourself.

If really no concept helps, use `--none` and say why (again with the made-up task id):

```
python scripts\review.py nav-label eih-phase1-example-000 --reviewer Sanvi --none --note "why no concept helps"
```

It answers `Recorded: Sanvi Bhardwaj labelled <task id> (...)`. Then go back to Step 2.
When it says `No navigation labels left for you.`, you are done for now (the rest are on hold).

**Step 5. Check your own progress** at any time:

```
python scripts\review.py nav-progress --reviewer Sanvi
```

**Step 6. Make a backup copy** at the end of each session (to a pen drive or your own cloud folder,
**not** to the other labeller). Your labels are in one file:

```
copy benchmark\data\review\nav_labels\labels\sanvi_bhardwaj.jsonl E:\
```

(`E:\` is an example pen drive; use your own drive or folder.)

Avaneesh: use `--reviewer Avaneesh`. Your file is `avaneesh_kumar_verma.jsonl`.

### What counts as "needed"

- **Mark** the file(s) that contain the code the answer is about. Also mark a second file if the
  answer depends on it (for example a base class, or a function it calls).
- The cited files are a hint. They are not always right or complete.
- **Do not mark** files that are only related or "nice background". Ask yourself: *could the answer be
  written and checked without this file?* If yes, it is not needed.
- `repositories/flask` or `repositories/fastapi`: only when the question is about the project as a
  whole (layout, version, which module does what).
- Usually 1–3 concepts. More is fine if the answer really spans more files.

---

## Part 3: Sending your labels back

**Only when both of you have finished all 36.** Until then, keep your file to yourself (and your
backup). Then choose **one** way:

**A. With Git** (if you have push access):

```
cd %USERPROFILE%\Documents\engineering-intelligence-hub
.venv\Scripts\activate.bat
git switch -c labels/sanvi
git add benchmark/data/review/nav_labels/labels/sanvi_bhardwaj.jsonl
git commit -m "Navigation labels: Sanvi Bhardwaj"
git push -u origin labels/sanvi
```

If Git asks for your name and email first, run these two lines once, then repeat `git commit` and
`git push`:

```
git config --global user.name "Sanvi Bhardwaj"
git config --global user.email "your-email@example.com"
```

**B. As a file:** copy the file to your Desktop and give it to Avaneesh (pen drive or mail).
**Do not open it in Excel or Word** before sending, because that can change it:

```
copy benchmark\data\review\nav_labels\labels\sanvi_bhardwaj.jsonl %USERPROFILE%\Desktop\
```

---

## Part 4: Blindness rules (please read)

1. **Never look at navigation output.** Do not run the EIH app or its "Knowledge used" panel, and do
   not open anything under `experiments\results\` or any E+OKF output until all labels are in.
2. **Never look at the other person's labels.** Do not open any file in
   `benchmark\data\review\nav_labels\labels\` except your own. Do not discuss tasks or show your
   choices to each other (or anyone) until both of you have finished all 36.
3. **One label per task, no second try.** Take your time before pressing Enter. If you made a
   mistake, tell Avaneesh only the **task id**, not what you chose.
4. **The bundle is frozen.** Never change files in `okf_bundles`. If a command says the bundle
   changed, stop and tell Avaneesh.
5. **Tasks on hold wait.** The tool skips them. Do not ask how their corrections will be decided.

---

## If something goes wrong

| You see | Do this |
|---|---|
| `'python' is not recognized` | Run `.venv\Scripts\activate.bat` first (from the project folder) |
| `'git' is not recognized` / `'py' is not recognized` | Install Git / Python (Part 1, Step 1), then open a **new** Command Prompt |
| `Refused: ... is on hold` | That task is not open yet. Run `nav-next` for your next open task |
| `Refused: ... not concepts of 'eih_research'` | A concept id has a typo or a space. Copy it again from the `nav-next` list |
| `Refused: no timer for this task` | Run `nav-next` first, then `nav-label` for the task it shows |
| `Refused: bundle ... changed` or `not found` | Redo Part 1, Step 4, or tell Avaneesh |
| `No navigation labels left for you.` | All your open tasks are done. Run `git pull` another day for released ones |
| `git pull` complains about your changes | Tell Avaneesh. Do not delete anything |

---

*For the lead (Avaneesh), not needed by labellers:* `nav-report` (progress of both, holds),
`nav-refresh` (take an applied audit fix into the queue), `nav-extend` (new dev/val tasks, same two
labellers), `nav-kappa` (Cohen's kappa over all tasks, only when all 72 labels are in),
`nav-reference` (union = primary, intersection = sensitivity). The queue was built on 2026-12-02
(`nav-build`, C53) and reassigned to the two labellers before any label (`nav-reassign`, C53a).
Bundle `eih_research` sha256:3e63221fe58119c9dd6c298f3ebfcbf3fa8cc18b6b869b1a3a93811139a02bcc,
542 concepts; a copy is `C:\EIH_share\eih_research_3e63221f.zip`.
