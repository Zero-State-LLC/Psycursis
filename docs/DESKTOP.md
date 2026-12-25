# Desktop Computer Use on Windows

Psycursis can read and use ordinary Windows apps, work in several of them at the same time, and tidy a whole screen of icons into folders. Nothing extra to install: it is pure Python and talks to Windows directly.

It has to run on **Windows itself** (Windows Python), not inside WSL. `--backend auto` picks it whenever `cua-driver` is not installed; `--backend windows` picks it always.

## Sort a Screen of Icons

First you see the plan: a tag on every icon, and its path to the folder it would go to.

![Coloured paths from every icon to a badge for its folder](./assets/desktop-plan.png)

Then the cursors carry it out, one for each folder, all at once:

![Five labelled cursors carrying file icons to their folders](./assets/desktop-sort.png)

```powershell
psycursis do desktop preview          # tags every icon with the folder it would go to; moves nothing
psycursis do desktop apply <plan id>  # carries out exactly that plan
psycursis do desktop undo             # puts everything back
```

Change the plan before you apply it:

```powershell
psycursis do desktop plan --assign "CV.docx=Job Hunt" --keep "Notes.txt"
psycursis do desktop plan --folder "C:\Users\me\Downloads"
```

An AI agent does the same with the `cursor_batch` tool, and can use its own judgement about what belongs together:

```json
{"actions": [{"cursor_id": "c1", "action": "desktop_sort", "arguments": {
  "mode": "plan", "assign": {"Unreal Engine.lnk": "Game Dev", "CV.docx": "Job Hunt"}, "keep": ["Notes.txt"]}}]}
```

| `mode` | What it does | Arguments |
|---|---|---|
| `scan` | Lists the items, where shortcuts point, and a suggested folder for each | `folder` |
| `plan` | Proposes folders and shows the tags. Moves nothing | `folder`, `assign`, `keep`, `include_folders`, `min_group`, `show` |
| `apply` | Carries out one plan, then closes the gaps on the desktop | `plan_id` (required), `show`, `pace_ms`, `tidy` |
| `undo` | Reverses a sort | `sort_id` (default: the last one) |
| `clear` | Removes the tags | |

What you can rely on:

- **Only the plan you saw.** `apply` needs a `plan_id`, and refuses if any planned file has changed since.
- **Files are only moved** into folders beside them. Nothing is deleted, overwritten or opened. If a name is taken, the newcomer becomes `name (2)`.
- **Undo survives a crash.** Every move is written to `~/.psycursis/desktop/journal` first. Undo also puts every desktop icon back on its exact spot, including icons you moved since. An icon that is new and in the way moves to the first free spot.
- **Press Esc twice** to stop. What already moved can be undone.
- **Left alone:** folders (unless `include_folders`), unfinished downloads, system folders, code projects, and icons that belong to all users of the PC, which only an administrator can move.

On the desktop, the new folders come first after a sort, and the icons that stay close up behind them in their old order. `--no-tidy`, or `"tidy": false`, leaves them where they are. If Windows arranges your icons itself, or they do not snap to a grid, they are left alone anyway.

Files are sorted by type, and shortcuts by what they start. Epic and Steam also deliver software, such as Twinmotion or Blender; the sorter reads the stores' own records on your PC to file it under Apps, not Games. That also works for shortcuts you made yourself. If a store says nothing about an item, its shortcut counts as a game.

Two folders can be sorted at the same time: send two `desktop_sort` actions in one `cursor_batch`.

## Work in Several Windows at Once

![A total read in one window flies to the two windows that wait for it](./assets/desktop-windows.png)

Every window gets its own cursor. They work side by side, and a value read in one window can be written in others:

```json
{"actions": [{"cursor_id": "c1", "action": "desktop_windows", "arguments": {"mode": "run", "lanes": [
  {"window": "Shop", "steps": [{"read": "Total", "as": "total"}]},
  {"windows": ["Ledger", "Report"], "steps": [
    {"write": "Paid {{total}}", "into": "Amount"}, {"press": "Save"}, {"wait_for": "Saved", "timeout_s": 30}]}]}}]}
```

`Ledger` and `Report` wait until `Shop` has delivered. Call `pool_init` first, with as many cursors as there are windows.

| `mode` | What it does | Arguments |
|---|---|---|
| `run` | Works through steps in up to 16 windows, one cursor each | `lanes`, `pace_ms` |
| `watch` | Waits until a text shows up in any or all of the windows | `windows`, `find`, `until` (`any`, `all`), `timeout_s` |
| `read` | Lists the controls of many windows in one go | `windows`, `find` |
| `wall` | One picture of many windows, covered ones included | `windows`, `width` |
| `arrange` | Slides windows into a layout and brings them into view | `windows`, `layout` (`grid`, `split_h`, `split_v`, `focus_sidebar`, `cascade`) |
| `restore` | Puts windows back: place, size, order, minimized or maximized | `layout_id` (default: the last one) |

`windows` is a list of window ids or parts of a title or app name, or `"all"`. Minimized windows take part only when you name them.

| Step | |
|---|---|
| `{"press": "Save"}` | Presses the control with that name |
| `{"write": "text", "into": "Amount"}` | Replaces what is in a field. `{{name}}` stands for a value that was read |
| `{"read": "Total", "as": "total"}` | Reads a control and keeps the value |
| `{"wait_for": "Done", "timeout_s": 30}` | Waits until the window shows a text; `wait_gone` waits until it no longer does |

From a terminal:

```powershell
psycursis do desktop arrange Notepad Excel --layout split_h
psycursis do desktop restore
psycursis do desktop wall all --out windows.png
psycursis do desktop watch "Build done" Terminal --timeout 600
psycursis do desktop run lanes.json   # a file that holds the list of lanes
```

What you can rely on:

- **The plan is checked first.** A missing value, or windows that would wait for each other forever, are reported before anything is pressed.
- **No guessing.** If a name fits two windows or two controls, that lane stops and says so.
- **Nothing a person could not do.** A control that is disabled, or a window that waits behind its own dialog, is refused and left alone.
- **One problem stays one problem.** A window that fails or freezes stops its own lane and those that need its values. The others finish.
- **What an app shows is only ever text.** A value can be written into a field, but never choose which button is pressed. Password fields are never read.
- **You keep the focus**, and Esc twice stops all lanes.

## What the Effects Mean

The desktop uses the same shaders as the browser overlay, and every effect shows something real:

| You see | It means |
|---|---|
| One cursor splits into several | That many lanes start working now. They flow together again at the end |
| A file's own icon under a cursor | This cursor is moving this file |
| A dashed path | Where an icon will go, before anything moves |
| A bright packet on a line | A value on its way from one window to another |
| A ring | Something was picked up, put down or pressed |
| Light, with icons casting shadows | Where cursors are working |
| "waits for total" | This lane is waiting, and for what |

It never takes clicks, stays out of screen captures, hides where another window covers the spot, and draws nothing while nothing moves. Without OpenGL 3.3, plain cursors and tags are drawn instead. `--no-show` or `"show": false` turns the sorting effects off.

## Use Apps

1. `window_state` without a target lists the open windows. With `target: {"window_id": …}` it lists that window's controls.
2. `cursor_click`, `cursor_type` and `cursor_batch` take a control's `element_token`. A position works too; if a named control is there, it is pressed by name.
3. `window_state(since=<snapshot_id>)` returns only what changed.
4. `window_state(tree_format="icons")` lists the desktop icons and where they are.

Your mouse and keyboard stay yours. Controls are pressed through UI Automation or a message to the button itself, also in covered windows. If an app comes to the front by itself, the focus goes straight back to you. When an app offers no such way, the answer is `background_unavailable` and nothing is sent. Start with `--allow-foreground` to let Psycursis borrow the real mouse and keyboard for those apps; it first waits until you pause, and lets go as soon as you move the mouse.

`policy_set(block_destructive=True)` also covers native buttons such as "Delete", when they are clicked by `element_token`.

### Limits

- Windows only. On Linux and macOS, use `cua-driver`.
- Electron and Chromium apps show few or no controls this way. Connect to them with `--cdp-url` instead.
- Apps running as administrator refuse input from a normal Psycursis, and cannot be moved by `arrange`.
- Typing into a password field replaces what it held, because it cannot be read first.
- Different windows are worked in parallel, but steps in the same window run one after another. Dragging needs `--allow-foreground`.
- Some apps refuse to become as small as a layout wants. `arrange` reports the size they really took.
- No voice input and no vision model of its own: your agent looks at the screenshot.

## How It Compares

Ten projects, reviewed from their own documentation in December 2026, and what each one taught us.

| Project | What stands out | In Psycursis |
|---|---|---|
| [OpenAI Skydive](https://learn.chatgpt.com/docs/features/skydive) | Move the mouse to take over, Esc twice to stop, notes drawn on screen | Same stop and takeover rules; tags on icons |
| [Cua Driver](https://github.com/trycua/cua) | Works in the background and says so when it cannot | `background_unavailable` instead of a pretend click |
| [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | Works without a vision model | Text-only control lists |
| [Microsoft UFO](https://github.com/microsoft/UFO) | Uses an app's API where there is one, the screen otherwise | Files move through the file system, cursors show it |
| [Agent S](https://github.com/simular-ai/Agent-S) | Plans before it acts | Plan and apply are separate steps |
| [UI-TARS Desktop](https://github.com/bytedance/UI-TARS-desktop) | Drives the screen from pictures alone | Screenshots on request; no model bundled |
| [OmniParser](https://github.com/microsoft/OmniParser) | Numbered marks on every control | Labelled element tokens, read from Windows rather than guessed from pixels |
| [Peekaboo](https://github.com/openclaw/Peekaboo) | One tool as both command line and MCP server | `psycursis do desktop` and `cursor_batch` |
| [Terminator](https://github.com/mediar-ai/terminator) | Uses controls without taking the mouse | UI Automation first |
| [desktop-touch-mcp](https://github.com/Harusame64/desktop-touch-mcp) | Reports what each action changed | `since=` returns only changes |

What we did not find in the documentation of any of them: several labelled cursors sorting at the same time, a preview pinned to the icons themselves, a plan that must be approved by id, and an undo that also restores icon positions.
