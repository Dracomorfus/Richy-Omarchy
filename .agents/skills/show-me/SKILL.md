---
name: show-me
description: Use when someone asks Richy to show, find, reveal, preview or open something on Omarchy, visualize data or a process, or generate and display a picture. Use for desktop presentation and requests like “show me where this lives”. Skip ordinary explanations, unattended web research and Windows guest controls.
---

# Show the result on Omarchy

Run `./richy show` from the Richy project. Interpret the user's request, locate the right item, then present it. Give the app, workspace when relevant, and a usable file path. The user should not have to run the commands.

| Intent | Example |
| --- | --- |
| Find a name or fragment | `./richy show find 'North Star' --in ~/Documents` |
| Select an existing file in Files | `./richy show reveal '/path/North Star.csv'` |
| Read without editing | `./richy show preview notes.md` |
| Open a picture, PDF, Markdown, audio, video or directory | `./richy show open picture.png` |
| Open a webpage for the user | `./richy show web 'https://example.org/'` |
| Show a particular video frame | `./richy show frame clip.mp4 --at 00:15` |
| Compare values offline in Omaview | `./richy show chart phases.csv --title 'Time by phase' --label Phase --value Minutes` |
| Explore trends, shares and the exact numbers | `./richy show chart phases.csv --title 'Time by phase' --interactive` |
| Explain steps or milestones | `./richy show flow 'Choose source' 'Review evidence' 'Publish' --title 'Release process'` |
| Explore test results by skill and tool | `./richy show report` |

## Decide what to show

- Start with the folder named or implied by the user. Search the current project for project work and ordinary user folders for personal files. Use `--in ~` for a broad filename search. An ambiguous match returns candidate paths. Narrow by a supplied month or folder, otherwise ask which one. Use `--latest` only for a request about modification time. Add `--open` to find and view a unique match.
- For a chart, use existing data or write a small UTF-8 CSV with a header and unique labels. Check values and units. Summarize large datasets to a readable set and state the aggregation. Bars compare categories, `--kind line` follows input order, `--kind share` needs nonnegative values with a positive total. Supply a source or takeaway with `--note`. Use a custom SVG for maps or complex diagrams, then open it with the same command.
- For an original rendered image, use the available imagegen skill and pass the actual saved path to `./richy show open`. For local generation with a running Fantasi image model use `./richy show generate 'a moon above a mountain lake'`. If unavailable, identify the missing local model. Don't silently download models or stop a running service. Never send private material to another generator without permission.
- Webpages and interactive reports open on hidden workspace 3 in a separate Chrome profile without changing focus. It may need a separate login. Ordinary native windows open on the current workspace. For a quiet native handoff add `--workspace N` with a hidden workspace. Never switch workspaces or type into another app to force a result.

## Check

Use `--prepare` to make the asset and inspect its path or route without opening the viewer when appropriate. Use `--output DIRECTORY` to keep a chart, report or flow in a chosen folder. Existing files are protected. A prepared result still needs display when the user asked to see it.
Only report a window opened after an `opened` receipt. If the site has a known title use `--expect-title` to check it. A window alone cannot establish page contents or a login. Preserve an existing user's session and handle an unavailable desktop by giving the artifact path and the specific blocker.
