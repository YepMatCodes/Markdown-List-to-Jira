# Jira Checklist Uploader

Parses a Markdown checklist and creates:
- **Level-1** bullets → Jira **Tasks**
- **Level-2+** bullets → Jira **Sub-tasks** under the nearest level-1 Task
- If an item is `[x]`, attempts to transition it to a **Done**-category status.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp env.example .env
# edit .env with your domain/email/token/project key

```

## Usage

```bash
python main.py path/to/checklist.md --dry-run                 # print plan only
python main.py path/to/checklist.md --date-as-due             # set due dates from ✅ YYYY-MM-DD
python main.py path/to/checklist.md --level3-as-checklist     # create level-3 items as checklist (under level-2 subtasks)
# Debugging/diagnostics
python main.py path/to/checklist.md --verbose                 # print detailed steps and API payloads/responses
# Deprecated alias:
# python main.py path/to/checklist.md --level2-as-checklist
# Verify Jira connection (no file needed)
python main.py --test-connection

### DANGEROUS: Delete all issues on a board (TEST ENVIRONMENTS ONLY)

This will permanently delete every issue currently returned by the board's filter.
Use only in disposable/test projects. You must supply the board id.

```bash
# .env must contain: UNSAFE=true
python main.py --delete-all-on-board 123 --verbose
```

#### Warnings
- This is irreversible. Issues are deleted, not moved to trash.
- Board results are driven by its filter; verify the board shows only issues you intend to delete.
- Ensure your API user has permission to delete issues.
- Command is blocked unless `UNSAFE=true` is set in your `.env`. Any other value (or missing var) prevents execution.
- Before deletion, the tool will display the board name and project key(s) and prompt for confirmation `(y/n)`.

### Notes

- Top-level bullets become Tasks; nested bullets become Sub-tasks.
- Items marked `[x]` attempt to transition to a Done-category status.
- With `--date-as-due`, an item suffix like `✅ 2025-11-07` becomes the Jira due date.

### Optional: Create level-3 as checklist under level-2 Sub-task

With `--level3-as-checklist`, level-2 items remain Sub-tasks; level-3 items are added as a checklist (Atlassian Document Format task list) in the corresponding level-2 subtask's description. Level-4+ are flattened as Sub-tasks under the level-1 parent.

Note: `--level2-as-checklist` is kept as a deprecated alias that maps to the same behavior.

## Input format

This tool supports both checklist and plain bulleted items:

```md
- [ ] Unchecked checklist item
- [x] Completed checklist item
- Plain bullet item (treated like unchecked)
```

- Indentation defines levels (4 spaces or 1 tab per level): level-1, level-2, level-3...
- Optional due date marker at the end of an item is supported: `✅ YYYY-MM-DD`.

The Markdown is read from the file path you pass on the command line (UTF-8).
Required environment variables (via `.env` or your shell): `JIRA_DOMAIN`, `JIRA_EMAIL`, `JIRA_API_TOKEN`, `JIRA_PROJECT_KEY`.
Optional: `JIRA_ISSUE_TYPE_TASK`, `JIRA_ISSUE_TYPE_SUBTASK`, `JIRA_DEFAULT_LABELS`, `JIRA_DEFAULT_ASSIGNEE_ACCOUNT_ID` (or `JIRA_DEFAULT_ASSIGNEE`), `JIRA_DEFAULT_ASSIGNEE_SELF`.

Assignment options:
- Set `JIRA_DEFAULT_ASSIGNEE_ACCOUNT_ID` (preferred on Jira Cloud) or `JIRA_DEFAULT_ASSIGNEE` to an accountId to assign all created issues to that user.
- Or set `JIRA_DEFAULT_ASSIGNEE_SELF=true` to assign all created issues to the API caller. This uses `GET /rest/api/3/myself` to resolve the caller's `accountId`. If both are set, the explicit accountId takes precedence.

### Example checklist

See `examples/checklist.example.md` for a minimal sample input. Provide your own real checklist file path when running the tool.

### Git ignore recommendations

Add a `.gitignore` to avoid committing local/secret files:

```gitignore
.env
.venv/
__pycache__/
*.pyc
.DS_Store
*.log
.idea/
.vscode/
# Personal data files
checklist.md
```

