import os
import time
from typing import Dict, List, Optional

import requests

DONE_NAMES_FALLBACK = {"Done", "Closed", "Complete"}

class JiraClient:
    def __init__(self, domain: str, email: str, token: str, project_key: str,
                 task_type: str = "Task", subtask_type: str = "Sub-task",
                 default_labels: Optional[List[str]] = None,
                 default_assignee_account_id: Optional[str] = None,
                 verbose: bool = False):
        self.base = domain.rstrip("/")
        self.auth = (email, token)
        self.project_key = project_key
        self.task_type = task_type
        self.subtask_type = subtask_type
        self.default_labels = default_labels or []
        self.default_assignee_account_id = default_assignee_account_id
        self.verbose = verbose

    def _log(self, message: str) -> None:
        if self.verbose:
            print(message)

    def create_issue(self, summary: str, is_subtask: bool = False,
                     parent_key: Optional[str] = None,
                     labels: Optional[List[str]] = None,
                     description: Optional[str] = None,
                     duedate: Optional[str] = None) -> str:
        issue_type = self.subtask_type if is_subtask else self.task_type
        fields: Dict = {
            "project": {"key": self.project_key},
            "summary": summary,
            "issuetype": {"name": issue_type},
        }
        if labels or self.default_labels:
            fields["labels"] = list(set((labels or []) + self.default_labels))
        if description:
            # Use Atlassian Document Format (minimal)
            fields["description"] = {
                "type": "doc",
                "version": 1,
                "content": [{"type": "paragraph", "content": [{"type": "text", "text": description}]}],
            }
        if duedate:
            fields["duedate"] = duedate  # only if you want to treat the parsed date like a due date
        if is_subtask and parent_key:
            fields["parent"] = {"key": parent_key}
        # Apply default assignee if provided via environment (Jira Cloud expects accountId)
        if self.default_assignee_account_id:
            fields["assignee"] = {"accountId": self.default_assignee_account_id}

        self._log(f"POST {self.base}/rest/api/3/issue")
        if self.verbose:
            # Avoid dumping credentials; fields are safe
            self._log(f"Payload fields: {fields}")
        r = requests.post(f"{self.base}/rest/api/3/issue", auth=self.auth, json={"fields": fields})
        if r.status_code >= 400:
            # Try to extract Jira's helpful error structure
            detail = None
            try:
                data = r.json()
                errors = data.get("errors") or {}
                msgs = data.get("errorMessages") or []
                detail = f"errors={errors} errorMessages={msgs}"
            except Exception:
                detail = r.text
            self._log(f"Response {r.status_code}: {detail}")
            r.raise_for_status()
        key = r.json().get("key")
        self._log(f"Created issue: {key}")
        return key

    def get_my_account_id(self) -> Optional[str]:
        """Return the current API user's accountId (Jira Cloud) via /myself.
        Returns None on failure or if the response doesn't include accountId.
        """
        try:
            self._log(f"GET {self.base}/rest/api/3/myself (accountId)")
            r = requests.get(f"{self.base}/rest/api/3/myself", auth=self.auth)
            r.raise_for_status()
            data = r.json()
            return data.get("accountId")
        except Exception as e:
            self._log(f"Failed to fetch /myself: {e}")
            return None

    def update_issue_description(self, issue_key: str, description_adf: Dict) -> None:
        self._log(f"PUT {self.base}/rest/api/3/issue/{issue_key} (update description)")
        r = requests.put(
            f"{self.base}/rest/api/3/issue/{issue_key}",
            auth=self.auth,
            json={"fields": {"description": description_adf}},
        )
        if r.status_code >= 400:
            detail = None
            try:
                data = r.json()
                errors = data.get("errors") or {}
                msgs = data.get("errorMessages") or []
                detail = f"errors={errors} errorMessages={msgs}"
            except Exception:
                detail = r.text
            self._log(f"Response {r.status_code}: {detail}")
            r.raise_for_status()

    def test_connection(self) -> bool:
        """Perform read-only GETs to validate API/auth and project access."""
        # Check auth by calling /myself
        try:
            self._log(f"GET {self.base}/rest/api/3/myself")
            r = requests.get(f"{self.base}/rest/api/3/myself", auth=self.auth)
            r.raise_for_status()
            me = r.json()
            print(f"Authenticated as: {me.get('displayName') or me.get('emailAddress') or me.get('accountId')}")
        except Exception as e:
            print(f"Auth check failed (/myself): {e}")
            return False

        # Check project access
        try:
            self._log(f"GET {self.base}/rest/api/3/project/{self.project_key}")
            r = requests.get(f"{self.base}/rest/api/3/project/{self.project_key}", auth=self.auth)
            r.raise_for_status()
            proj = r.json()
            print(f"Project access OK: {proj.get('key')} - {proj.get('name')}")
        except Exception as e:
            print(f"Project access failed for {self.project_key}: {e}")
            return False

        return True

    def _find_done_transition_id(self, issue_key: str) -> Optional[str]:
        self._log(f"GET {self.base}/rest/api/3/issue/{issue_key}/transitions")
        r = requests.get(f"{self.base}/rest/api/3/issue/{issue_key}/transitions", auth=self.auth)
        r.raise_for_status()
        data = r.json()
        for t in data.get("transitions", []):
            to = t.get("to", {})
            # Prefer statusCategory 'done'
            cat = (to.get("statusCategory") or {}).get("key")
            if cat == "done":
                return t["id"]
        # Fallback by name match (case-insensitive)
        for t in data.get("transitions", []):
            if t.get("to", {}).get("name", "").strip().lower() in {n.lower() for n in DONE_NAMES_FALLBACK}:
                return t["id"]
        return None

    def transition_to_done(self, issue_key: str) -> bool:
        tid = self._find_done_transition_id(issue_key)
        if not tid:
            return False
        self._log(f"POST {self.base}/rest/api/3/issue/{issue_key}/transitions")
        r = requests.post(
            f"{self.base}/rest/api/3/issue/{issue_key}/transitions",
            auth=self.auth,
            json={"transition": {"id": tid}},
        )
        if r.status_code in (204, 200):
            return True
        r.raise_for_status()
        return True

    # ----- Destructive operations (use in test environments only) -----
    def _list_board_issue_keys(self, board_id: int, page_size: int = 100) -> List[str]:
        """Return all non-subtask issue keys currently on the board via Agile API paging."""
        keys: List[str] = []
        start_at = 0
        while True:
            params = {"startAt": start_at, "maxResults": page_size, "fields": "issuetype"}
            self._log(f"GET {self.base}/rest/agile/1.0/board/{board_id}/issue?startAt={start_at}&maxResults={page_size}&fields=issuetype")
            r = requests.get(
                f"{self.base}/rest/agile/1.0/board/{board_id}/issue",
                auth=self.auth,
                params=params,
            )
            r.raise_for_status()
            data = r.json()
            page_issues = data.get("issues", [])
            if not page_issues:
                # No more results
                break
            for issue in page_issues:
                key = issue.get("key")
                fields = issue.get("fields") or {}
                issuetype = fields.get("issuetype") or {}
                is_subtask = issuetype.get("subtask") is True
                if key and not is_subtask:
                    keys.append(key)
            is_last = data.get("isLast")
            if is_last is True:
                break
            total = data.get("total")
            resp_start = data.get("startAt", start_at)
            resp_max = data.get("maxResults", page_size)
            next_start = resp_start + resp_max
            if total is not None and next_start >= total:
                break
            start_at = next_start
        return keys

    def delete_issue(self, issue_key_or_id: str) -> bool:
        """Delete a single issue. Returns True if deletion succeeded (204)."""
        self._log(f"DELETE {self.base}/rest/api/3/issue/{issue_key_or_id}?deleteSubtasks=true")
        r = requests.delete(
            f"{self.base}/rest/api/3/issue/{issue_key_or_id}",
            auth=self.auth,
            params={"deleteSubtasks": "true"},
        )
        if r.status_code == 204:
            return True
        if r.status_code == 404:
            # Already gone or out of scope; skip gracefully
            self._log(f"Response 404: issue {issue_key_or_id} not found; skipping")
            return False
        if r.status_code >= 400:
            detail = None
            try:
                data = r.json()
                errors = data.get("errors") or {}
                msgs = data.get("errorMessages") or []
                detail = f"errors={errors} errorMessages={msgs}"
            except Exception:
                detail = r.text
            self._log(f"Response {r.status_code}: {detail}")
            r.raise_for_status()
        return False

    def delete_all_on_board(self, board_id: int) -> int:
        """Delete all issues currently present on a board (DANGEROUS). Returns count deleted."""
        keys = self._list_board_issue_keys(board_id)
        self._log(f"Found {len(keys)} issue(s) on board {board_id}")
        deleted = 0
        for key in keys:
            ok = self.delete_issue(key)
            if ok:
                deleted += 1
                self._log(f"Deleted {key}")
        return deleted

    # ----- Board metadata -----
    def get_board_summary(self, board_id: int) -> (str, List[str]):
        """Return (board_name, project_keys) for display/confirmation purposes."""
        name = f"Board {board_id}"
        project_keys: List[str] = []
        # Fetch board info (may include location with projectKey)
        self._log(f"GET {self.base}/rest/agile/1.0/board/{board_id}")
        r = requests.get(f"{self.base}/rest/agile/1.0/board/{board_id}", auth=self.auth)
        try:
            r.raise_for_status()
            data = r.json()
            if isinstance(data, dict):
                if data.get("name"):
                    name = data.get("name")
                loc = data.get("location") or {}
                pk = loc.get("projectKey")
                if pk:
                    project_keys.append(pk)
        except Exception:
            # Non-fatal; continue to project listing
            pass
        # Fetch projects associated with board
        self._log(f"GET {self.base}/rest/agile/1.0/board/{board_id}/project")
        rp = requests.get(f"{self.base}/rest/agile/1.0/board/{board_id}/project", auth=self.auth)
        try:
            rp.raise_for_status()
            pdata = rp.json()
            values = pdata.get("values") or []
            for proj in values:
                k = proj.get("key")
                if k and k not in project_keys:
                    project_keys.append(k)
        except Exception:
            # ignore
            pass
        return name, project_keys

