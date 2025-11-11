import argparse
import os
from typing import Optional, List

from dotenv import load_dotenv

from parser import parse_markdown_checklist
from jira_client import JiraClient

def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()

def build_client(verbose: bool = False) -> JiraClient:
    load_dotenv()
    domain = os.environ["JIRA_DOMAIN"]
    email = os.environ["JIRA_EMAIL"]
    token = os.environ["JIRA_API_TOKEN"]
    project = os.environ["JIRA_PROJECT_KEY"]
    task_type = os.getenv("JIRA_ISSUE_TYPE_TASK", "Task")
    subtask_type = os.getenv("JIRA_ISSUE_TYPE_SUBTASK", "Sub-task")
    default_labels = [s.strip() for s in os.getenv("JIRA_DEFAULT_LABELS", "").split(",") if s.strip()]
    # Prefer explicit accountId var; support a generic alias for convenience
    raw_id_primary = os.getenv("JIRA_DEFAULT_ASSIGNEE_ACCOUNT_ID", "")
    raw_id_alias = os.getenv("JIRA_DEFAULT_ASSIGNEE", "")
    merged_id = (raw_id_primary or raw_id_alias).strip()
    default_assignee_account_id = merged_id if merged_id else None

    client = JiraClient(domain, email, token, project, task_type, subtask_type, default_labels,
                        default_assignee_account_id=default_assignee_account_id,
                        verbose=verbose)

    # If requested, set self as default assignee by looking up /myself
    self_flag = os.getenv("JIRA_DEFAULT_ASSIGNEE_SELF", "").strip().lower() == "true"
    if self_flag and not default_assignee_account_id:
        my_id = client.get_my_account_id()
        if my_id:
            client.default_assignee_account_id = my_id
        elif verbose:
            print("Warning: JIRA_DEFAULT_ASSIGNEE_SELF=true but could not determine accountId from /myself; leaving unassigned")
    return client

def plan_creation(md_path: str, treat_date_as_duedate: bool, checklist_at_level3: bool) -> None:
    md = read_text(md_path)
    items = parse_markdown_checklist(md)
    for it in items:
        indent = "  " * (it.level - 1)
        if it.level == 1:
            kind = "TASK"
        elif it.level == 3 and checklist_at_level3:
            kind = "CHECKLIST"
        else:
            kind = "SUBTASK"
        extra = []
        if it.checked: extra.append("checked")
        if it.date and treat_date_as_duedate: extra.append(f"duedate={it.date}")
        extras = f" [{', '.join(extra)}]" if extra else ""
        print(f"{indent}Level {it.level} {kind}: {it.text}{extras}")

def upload(md_path: str, treat_date_as_duedate: bool, dry_run: bool, checklist_at_level3: bool, verbose: bool = False) -> None:
    md = read_text(md_path)
    items = parse_markdown_checklist(md)
    if dry_run:
        plan_creation(md_path, treat_date_as_duedate, checklist_at_level3)
        return

    client = build_client(verbose=verbose)

    current_parent_key: Optional[str] = None
    current_level2_key: Optional[str] = None
    pending_l3_checklist: List = []
    created_top: List[str] = []

    for it in items:
        if it.level == 1:
            # Before switching to a new parent, flush any pending L3 checklist targeted at the last level-2 subtask
            if checklist_at_level3 and current_level2_key and pending_l3_checklist:
                try:
                    from uuid import uuid4
                    task_items = []
                    for child in pending_l3_checklist:
                        task_items.append({
                            "type": "taskItem",
                            "localId": str(uuid4()),
                            "state": "DONE" if child.checked else "TODO",
                            "content": [{"type": "text", "text": child.text}],
                        })
                    adf = {
                        "type": "doc",
                        "version": 1,
                        "content": [
                            {
                                "type": "taskList",
                                "localId": str(uuid4()),
                                "content": task_items,
                            }
                        ],
                    }
                    client.update_issue_description(current_level2_key, adf)
                    print(f" → added {len(pending_l3_checklist)} checklist item(s) to {current_level2_key}")
                except Exception as e:
                    print(f" → failed to update checklist on {current_level2_key}: {e}")
                finally:
                    pending_l3_checklist = []
                    current_level2_key = None
            # Create a Task
            description = None
            duedate = it.date if (treat_date_as_duedate and it.date) else None
            if verbose:
                print(f"Creating TASK: summary='{it.text}' duedate={duedate}")
            key = client.create_issue(
                summary=it.text,
                is_subtask=False,
                description=description,
                duedate=duedate,
            )
            print(f"Created TASK {key}: {it.text}")
            created_top.append(key)
            current_parent_key = key

            if it.checked:
                if client.transition_to_done(key):
                    print(f" → transitioned {key} to Done")
                else:
                    print(f" → could not auto-transition {key} to Done (no matching transition)")

        else:
            # Flatten: any level >= 2 becomes a sub-task under the nearest level-1 parent,
            # except when flag is on and level == 3, which becomes checklist under the current level-2 subtask
            if not current_parent_key:
                print(f"Skipping item (no level-1 parent yet): {it.text}")
                continue
            if it.level == 2:
                # Flush previous level-3 checklist into the last level-2 subtask before creating a new one
                if checklist_at_level3 and current_level2_key and pending_l3_checklist:
                    try:
                        from uuid import uuid4
                        task_items = []
                        for child in pending_l3_checklist:
                            task_items.append({
                                "type": "taskItem",
                                "localId": str(uuid4()),
                                "state": "DONE" if child.checked else "TODO",
                                "content": [{"type": "text", "text": child.text}],
                            })
                        adf = {
                            "type": "doc",
                            "version": 1,
                            "content": [
                                {
                                    "type": "taskList",
                                    "localId": str(uuid4()),
                                    "content": task_items,
                                }
                            ],
                        }
                        if verbose:
                            print(f"Updating description for {current_level2_key} with checklist of {len(pending_l3_checklist)} item(s)")
                        client.update_issue_description(current_level2_key, adf)
                        print(f" → added {len(pending_l3_checklist)} checklist item(s) to {current_level2_key}")
                    except Exception as e:
                        print(f" → failed to update checklist on {current_level2_key}: {e}")
                    finally:
                        pending_l3_checklist = []
                # Create a Sub-task under the current parent
                description = f"Imported from checklist under parent {current_parent_key}."
                duedate = it.date if (treat_date_as_duedate and it.date) else None
                if verbose:
                    print(f"Creating SUBTASK under {current_parent_key}: summary='{it.text}' duedate={duedate}")
                key = client.create_issue(
                    summary=it.text,
                    is_subtask=True,
                    parent_key=current_parent_key,
                    description=description,
                    duedate=duedate,
                )
                print(f"Created SUBTASK {key} (parent {current_parent_key}): {it.text}")
                current_level2_key = key
                if it.checked:
                    if client.transition_to_done(key):
                        print(f" → transitioned {key} to Done")
                    else:
                        print(f" → could not auto-transition {key} to Done (no matching transition)")
            elif checklist_at_level3 and it.level == 3:
                if not current_level2_key:
                    print(f"Skipping checklist (no level-2 subtask yet): {it.text}")
                else:
                    pending_l3_checklist.append(it)
                    print(f"Queued CHECKLIST item under subtask {current_level2_key}: {it.text}")
            else:
                description = f"Imported from checklist under parent {current_parent_key}."
                if it.level > 2:
                    description += f" (Original depth: {it.level})"
                duedate = it.date if (treat_date_as_duedate and it.date) else None
                if verbose:
                    print(f"Creating SUBTASK under {current_parent_key}: summary='{it.text}' duedate={duedate}")
                key = client.create_issue(
                    summary=it.text,
                    is_subtask=True,
                    parent_key=current_parent_key,
                    description=description,
                    duedate=duedate,
                )
                print(f"Created SUBTASK {key} (parent {current_parent_key}): {it.text}")
                if it.checked:
                    if client.transition_to_done(key):
                        print(f" → transitioned {key} to Done")
                    else:
                        print(f" → could not auto-transition {key} to Done (no matching transition)")

    # Flush pending L3 checklist for the last level-2 subtask (if any)
    if checklist_at_level3 and current_level2_key and pending_l3_checklist:
        try:
            from uuid import uuid4
            task_items = []
            for child in pending_l3_checklist:
                task_items.append({
                    "type": "taskItem",
                    "localId": str(uuid4()),
                    "state": "DONE" if child.checked else "TODO",
                    "content": [{"type": "text", "text": child.text}],
                })
            adf = {
                "type": "doc",
                "version": 1,
                "content": [
                    {
                        "type": "taskList",
                        "localId": str(uuid4()),
                        "content": task_items,
                    }
                ],
            }
            if verbose:
                print(f"Updating description for {current_level2_key} with checklist of {len(pending_l3_checklist)} item(s)")
            client.update_issue_description(current_level2_key, adf)
            print(f" → added {len(pending_l3_checklist)} checklist item(s) to {current_level2_key}")
        except Exception as e:
            print(f" → failed to update checklist on {current_level2_key}: {e}")

def main():
    ap = argparse.ArgumentParser(description="Upload a Markdown checklist to Jira (Tasks + Sub-tasks).")
    ap.add_argument("file", nargs="?", help="Path to the Markdown file containing the checklist")
    ap.add_argument("--dry-run", action="store_true", help="Only print the plan; do not create issues")
    ap.add_argument("--date-as-due", action="store_true", help="Treat '✅ YYYY-MM-DD' as duedate on created issues")
    ap.add_argument("--level3-as-checklist", action="store_true", help="Create level-3 items as checklist items under their level-2 Sub-task (level-2 remain Sub-tasks)")
    ap.add_argument("--level2-as-checklist", action="store_true", help="[DEPRECATED] Use --level3-as-checklist instead")
    ap.add_argument("--test-connection", action="store_true", help="Run a read-only GET to verify Jira API connection and project access")
    ap.add_argument("--verbose", action="store_true", help="Print detailed steps and API diagnostics")
    ap.add_argument("--delete-all-on-board", type=int, metavar="BOARD_ID",
                    help="DANGEROUS: Delete all issues currently on the specified Jira board (test environments only)")
    args = ap.parse_args()

    # Back-compat: map deprecated flag to the new behavior
    checklist_at_level3 = args.level3_as_checklist or args.level2_as_checklist
    if args.level2_as_checklist and not args.level3_as_checklist:
        print("Warning: --level2-as-checklist is deprecated; use --level3-as-checklist. Proceeding with level-3 checklist behavior.")

    # Test connection path does not require a file
    if args.test_connection:
        client = build_client(verbose=args.verbose)
        ok = client.test_connection()
        print("Jira API connection OK" if ok else "Jira API connection FAILED")
        return

    # Destructive: delete all issues on a board (no file required)
    if args.delete_all_on_board is not None:
        board_id = args.delete_all_on_board
        client = build_client(verbose=args.verbose)
        # Require explicit UNSAFE=true in environment
        unsafe = os.environ.get("UNSAFE")
        if unsafe != "true":
            print("Blocked: --delete-all-on-board requires UNSAFE=true in your .env (test environments only). Aborting.")
            return
        # Display board and project context and prompt for confirmation
        try:
            board_name, project_keys = client.get_board_summary(board_id)
        except Exception as e:
            board_name, project_keys = (f"Board {board_id}", [])
            if args.verbose:
                print(f"Warning: could not fetch board summary: {e}")
        proj_str = ", ".join(project_keys) if project_keys else "unknown"
        print(f"Board: {board_name} (id {board_id}) | Project(s): {proj_str}")
        confirm = input("Proceed to permanently delete ALL issues on this board? (y/N): ").strip().lower()
        if confirm not in ("y", "yes"):
            print("Aborted.")
            return
        print(f"DANGEROUS OPERATION: Deleting all issues on board {board_id}...")
        deleted = client.delete_all_on_board(board_id)
        print(f"Deleted {deleted} issue(s) from board {board_id}.")
        return

    if args.dry_run:
        plan_creation(args.file, args.date_as_due, checklist_at_level3)
    else:
        upload(args.file, args.date_as_due, dry_run=False, checklist_at_level3=checklist_at_level3, verbose=args.verbose)

if __name__ == "__main__":
    main()

