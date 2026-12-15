# Interaction examples

Choose a pattern that matches the task. Each example includes a trade-off and a check you can perform with realistic test data. Measure any improvement on the actual product.

## Finding and activating controls

| Problem | Change to try and where it can hurt | Check through use |
| --- | --- | --- |
| **Toolbar labels** Each toolbar button makes the user wait for a tooltip. | Share a short grace period within one toolbar after the first label appears. Reset on exit to avoid stray popups. Give each button an accessible name and keep essential instructions visible on touch. | Cross several icons, move onto a label, dismiss with Escape and return. Tab through the same controls and check each label matches focus. |
| **Small targets** A small glyph is hard to tap, especially near a screen edge. | Enlarge the actual button first. If the action is still hard to reach, try a nearby text button. Extra padding can crowd neighbors or obscure content. | Try taps at the inside edges and in the gap. Check which control fires, especially beside a destructive action. Repeat at narrow width. |
| **Repeated selection** The highlight lags behind repeated arrow key presses. | Remove travel from a frequently repeated highlight. Keep selection distinct from hover so a parked pointer cannot hide keyboard progress. | Leave the pointer over one row, step rapidly with the keyboard and press Enter. Compare the active option, visible highlight and command that ran. |
| **Competing layers** A busy background competes with a modal form. | For a modal, pair the backdrop with an inert background and focus inside the dialog. If the task requires comparing the board, use inline editing instead. | Open from a specific item. Check Tab stays inside, Escape cancels and focus returns to that item with its name intact. |

## Making changes easy to follow

| Problem | Change to try and where it can hurt | Check through use |
| --- | --- | --- |
| **Press and result** A click needs immediate feedback while a save is pending. | Use a pressed style on the control’s contents while keeping the hit area stable. Show confirmation only when warranted. Repeated pulses can distract and a premature check can mislead. | Press, drag off and release. Then retry with a slow failure and a success. Look for a cleared press, an intact draft and exactly one confirmed success announcement. |
| **Moving between steps** It is hard to tell which way a multi-step form is going. | For an ordered flow, match movement to reading direction and retain a visible step name and position. Avoid directional cues for unrelated destinations. | Go forward and immediately back. Verify the heading, current step, focus and entered values agree, including with reduced motion. |
| **Opening detail** Opening a detail view makes the selected item hard to find again. | Keep the selected item recognizable as detail opens. An inline expansion can move other rows out of reach. Preserve the starting position on return. | Open a middle item in a long list. Close during expansion and after completion. Verify the same item remains visible, focused and usable without motion. |
| **Theme switch** Foreground and background colors change at different speeds. | Change foreground and background together at the theme boundary. Scope any suppression to theme colors so unrelated state changes still work. | Switch both ways while a control has focus. Check intermediate contrast, focus visibility and the next ordinary interaction. |

## Reading and entering values

| Problem | Change to try and where it can hurt | Check through use |
| --- | --- | --- |
| **Grouped digits** A long string of digits is hard to check for errors. | Group for recognition using the field’s conventions. Preserve the underlying string, including leading zeros. Formatting during entry can move the caret. | Paste a synthetic value starting in zero, correct a middle digit and copy it back. Compare the saved digits and check the caret position. |
| **Flexible dates** A date field rejects familiar formats without showing how it interpreted them. | Accept unambiguous input and preview the interpretation. When day and month could swap, ask the user to resolve it before committing. | Try a named month, an ambiguous numeric date and an impossible date. Only the clear choice should proceed automatically. Keep the original input editable. |
