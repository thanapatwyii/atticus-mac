# Linked copy edits on macOS

Build the fork alongside Atticus with `ATTICUS_EDIT_BUILD=1 ./build.sh`, then open **Atticus Edit.app** from your user Applications folder. It has its own app identity and is rebuilt from your checkout. Quit the upstream app before using the fork to avoid sharing hotkeys and preferences.

Link one local web project in `~/.config/atticus/edit-project.json`:

```json
{
  "checkout": "/absolute/path/to/project",
  "repository": "OWNER/REPO",
  "source": "app/index.html",
  "page": "http://127.0.0.1:8000/index.html",
  "bundle": "com.example.app"
}
```

The project needs a clean `main` checkout, an already-authenticated GitHub CLI, and permission to open and merge pull requests on its matched origin. Use the normal repo settings to require any additional checks before a merge. The linked page must be served from that checkout. The optional bundle grants that local app's screen marks the ability to select a label; without it, name both labels.

- Choose **Edit copy…** in the Atticus menu bar or press Control–Option–Command–E. This opens the edit composer without starting an Ask.
- Type `Change “Old label” to “New label”`. If you marked a label in the linked native app, use `Change this to “New label”`. Screen capture requires macOS permission.
- Press Return to apply. The worker checks the label, makes the one change in a separate checkout, opens and merges a pull request, fast-forwards the running checkout, and confirms the served copy.
- Click **Preview** to review the old and new labels first. A preview does not create a branch or edit either checkout. Apply from Preview requires the same base revision.
- The menu bar shows Working, Preview ready, Applied, or Needs attention. Open the last job for its result, elapsed time, and pull request when available.

This path updates a unique plain-text label in the linked HTML file. Use the normal development workflow for spacing, behavior changes, code bugs, or ambiguous labels. Screen text recognition runs locally. Edit mode does not send the request or crop to an AI provider.
