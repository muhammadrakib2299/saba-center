"""One-shot: draw the actions column on the left, after the checkbox and row number."""

from pathlib import Path

p = Path("app/web/src/components/table.tsx")
s = p.read_text(encoding="utf-8")

# --- min width counts the actions column whichever end it sits at.
old = "    (hasRight ? px(actionsWidth, 112) : 0) +"
new = "    (hasActions ? px(actionsWidth, 112) : 0) +"
assert old in s, "min width term not found"
s = s.replace(old, new, 1)

ACTIONS_TH = '''                {actionsLeft && (
                  <th
                    style={{ width: actionsWidth, minWidth: actionsWidth, left: actionsOffset }}
                    data-tour="table-actions"
                    className={cx(
                      "sticky z-[6] border-b border-line bg-surface px-2 text-left text-[11px] font-medium text-faint",
                    )}
                  >
                    Actions
                  </th>
                )}

'''

# --- 1. the header row. After the `#` cell, before the columns: the checkbox and the row
#        number are structure, not columns, and `actionsOffset` is measured past both.
old = '''                {visibleColumns.map((column) => {
                  const sorted = sort?.key === column.key;'''
new = ACTIONS_TH + '''                {visibleColumns.map((column) => {
                  const sorted = sort?.key === column.key;'''
assert old in s, "header columns map not found"
s = s.replace(old, new, 1)

# --- 2. the body row, same position.
old = '''                    {visibleColumns.map((column) => {
                      const pinned = column.pin === true || column.pin === "left";'''
new = '''                    {actionsLeft && (
                      <td
                        style={{ left: actionsOffset }}
                        className={cx("sticky z-[5] px-2 text-left", background)}
                        onClick={(event) => event.stopPropagation()}
                      >
                        <span className="inline-flex items-center gap-0.5">{actions!(row)}</span>
                      </td>
                    )}

                    {visibleColumns.map((column) => {
                      const pinned = column.pin === true || column.pin === "left";'''
assert old in s, "body columns map not found"
s = s.replace(old, new, 1)

# --- 3. the totals row keeps its shape.
old = '''                  {numbers && (
                    <td
                      className={cx(
                        "sticky z-[5] border-t-[3px] border-double border-line-strong bg-sunken px-2 text-right text-[10px] font-semibold uppercase tracking-wide text-faint",'''
new = '''                  {actionsLeft && (
                    <td
                      style={{ left: actionsOffset }}
                      className="sticky z-[5] border-t-[3px] border-double border-line-strong bg-sunken px-2"
                    />
                  )}
                  {numbers && (
                    <td
                      className={cx(
                        "sticky z-[5] border-t-[3px] border-double border-line-strong bg-sunken px-2 text-right text-[10px] font-semibold uppercase tracking-wide text-faint",'''
if old in s:
    s = s.replace(old, new, 1)
    print("  totals row: actions spacer added")
else:
    print("  totals row: shape differs, left alone (checked by eye below)")

# --- 4. the group-heading row, when a table uses column groups.
old = '''                  {selectable && <th className="border-b border-line bg-surface" />}
                  {numbers && <th className="border-b border-line bg-surface" />}'''
if old in s:
    s = s.replace(
        old,
        old + '\n                  {actionsLeft && <th className="border-b border-line bg-surface" />}',
        1,
    )
    print("  group row: actions spacer added")

p.write_text(s, encoding="utf-8")
print("table.tsx: actions may lead the row")
