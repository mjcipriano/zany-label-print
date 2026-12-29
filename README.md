# Zany Label Print

Design labels, print them one at a time or by the hundred from a spreadsheet, and let an AI
agent do either for you. For Niimbot Bluetooth label printers on Windows.

- **Designer** – drag-and-drop text, pictures, 2,200+ icons, QR codes, barcodes, boxes, lines and borders.
- **Bulk printing** – paste a list or open a CSV/Excel file; `{{column}}` placeholders fill each label.
- **Templates and saved designs** – name badges, price tags, asset tags, address labels and more.
- **MCP connector** – Claude and other AI agents can design, preview and print through the same engine.
- **Command line** – for scripts and scheduled jobs.

No drivers and no pairing: the app talks to the printer directly over Bluetooth Low Energy.

## Printer support

| Model | Status |
|---|---|
| Niimbot B1 | Tested on real hardware |
| B21, B18, D11, D110 | Included but **untested** – they use an older command sequence taken from other open-source projects. Reports welcome. |

## Install and start (Windows 10/11)

1. Go to **[Releases](../../releases/latest)** and download **`ZanyLabelPrint.exe`**.
2. Double-click it. That is the whole installation: one file, no setup, no administrator rights.

The designer opens in its own window. Windows may warn about an unrecognised app the first
time (“Windows protected your PC”): choose **More info → Run anyway**. The window uses the
Edge WebView2 component that ships with Windows 10 and 11; on a machine without it the app
opens in your web browser instead.

Want AI agents or scripts to print too? Also download **`zany-label-print-cli.exe`** and keep it
next to the app (see [AI agents](#ai-agents-mcp-connector) below).

### First print

1. Switch the printer on. Close the Niimbot phone app if it is connected – the printer talks to one device at a time.
2. Click the printer button (top right) → **Find printers** → click your printer.
3. Pick your label size, design something, press **Print label**.

If prints come out off-centre, the printer dialog has *shift right / shift down* settings.

## Using the designer

- **Add** elements from the left; drag to move, drag the corner square to resize.
- Text set to **Fit to box** grows to the largest size that fits.
- Pictures are converted to black and white: *Dots* suits photos, *Solid* suits logos.
- **Feeds sideways** is for rolls where the label comes out of the printer turned 90°.
- Arrow keys nudge, `Delete` removes, `Ctrl+Z` / `Ctrl+Y` undo and redo, `Ctrl+S` saves.
- **Open…** has your saved labels, the templates, and import/export of design files.

### Printing many labels

1. Write placeholders such as `{{name}}` in a text, QR code or barcode.
2. Under *Print many labels from a list*, paste rows from a spreadsheet, open a `.csv`/`.xlsx`
   file, or generate a number sequence (`BOX-001`, `BOX-002`, …). The first row holds the column names.
3. Step through the previews, then **Print all**.

A column named `copies` (or `qty`) can set how many of each row to print. `{{date}}`, `{{time}}`,
`{{datetime}}` and `{{n}}` (row number) are always available. Every row is checked before the
first label prints, so a bad row cannot waste half a roll.

## AI agents (MCP connector)

The connector exposes the same engine to any MCP client. An agent can read the design guide,
search icons, build a design, **look at the preview**, save it for you, and print single labels
or whole lists.

**Claude Desktop** – add to `claude_desktop_config.json` (Settings → Developer → Edit Config),
with the path where you saved `zany-label-print-cli.exe`:

```json
{
  "mcpServers": {
    "zany-label-print": {
      "command": "C:\\Users\\you\\Documents\\zany-label-print-cli.exe",
      "args": ["mcp"]
    }
  }
}
```

**Claude Code**

```
claude mcp add zany-label-print -- "C:\Users\you\Documents\zany-label-print-cli.exe" mcp
```

Then ask for things like:

- “Make a 50×30 label that says FRAGILE with a warning icon and a thick border, show me, then print two.”
- “Print a name badge for everyone in `C:\Users\me\guests.xlsx`.”
- “How many labels are left on the roll?”

| Tool | What it does |
|---|---|
| `get_design_guide` | The design format, element types and tips |
| `preview_label` | Draws a design and returns the picture |
| `print_label` | Prints a design (with copies and placeholder values) |
| `print_bulk` | One label per row from rows, CSV text or a CSV/Excel file; dry run by default |
| `print_image` | Prints a picture file as a label |
| `search_icons`, `list_fonts` | Find icon names and installed fonts |
| `list_designs`, `get_design`, `save_design` | Work with saved designs and templates |
| `scan_printers`, `select_printer`, `printer_status` | Find, choose and check the printer |

The printer accepts one connection at a time, so the designer and an agent take turns; each
connects only while it is printing.

## Command line

```
zany-label-print-cli scan                                     find printers
zany-label-print-cli use 04:07:12:12:8B:1B --name B1-XXXX     choose one
zany-label-print-cli status                                   battery, lid, labels left
zany-label-print-cli print "Name badge" --set name=Ada --copies 2
zany-label-print-cli print "Price tag" --data prices.csv
zany-label-print-cli print-image logo.png --width-mm 50 --height-mm 30 --mode threshold
zany-label-print-cli render mylabel.json -o preview.png
```

## Design files

A design is plain JSON with sizes in millimetres:

```json
{
  "label": {"width_mm": 50, "height_mm": 30, "rotate": 0},
  "elements": [
    {"type": "border", "style": "double", "margin": 1.5},
    {"type": "icon", "name": "inventory_2", "x": 4, "y": 7, "w": 14, "h": 16},
    {"type": "text", "text": "{{contents}}", "x": 19, "y": 5, "w": 27, "h": 20,
     "size": "auto", "bold": true, "align": "left"}
  ]
}
```

Element types: `text`, `image`, `icon`, `qr`, `barcode`, `rect`, `ellipse`, `line`, `border`.
The full reference is `DESIGN_GUIDE` in [`src/zany_label_print/render.py`](src/zany_label_print/render.py),
which is also what the `get_design_guide` tool returns.

Saved designs and settings live in `%USERPROFILE%\.zany-label-print` (`designs` and `config.json`).

## Troubleshooting

- **Printer not found** – switch it on, keep it within a couple of metres, close the phone app, check Windows Bluetooth is on.
- **Blank labels** – check the roll is the right way up (thermal side facing the print head) and raise *Darkness*.
- **Print is cut off at the sides** – a B1 prints 48 mm across; the designer shades the strip it cannot reach.

## Running from source

The program is written in Python and packaged into the `.exe` files with PyInstaller.

- **Windows, without installing anything:** download the repository and double-click
  `Zany Label Print.bat`. The first start downloads [uv](https://docs.astral.sh/uv/), Python and
  the libraries into `%USERPROFILE%\.zany-label-print`. `zany.bat mcp` runs the connector.
- **Developers (Windows, Linux, macOS):**

  ```
  uv sync
  uv run pytest
  uv run zany-label-print app --browser
  ```

- **Build the executables:** run `packaging\build.bat` on Windows; they land in `dist`. Pushing
  a tag such as `v0.1.0` makes GitHub Actions build them and attach them to a release.

## Credits

- Printer protocol worked out with the help of [niimprint](https://github.com/AndBondStyle/niimprint)
  and [niimbluelib](https://github.com/MultiMote/niimbluelib) (both MIT).
- Icons: [Material Icons](https://github.com/google/material-design-icons) by Google, Apache License 2.0
  (see [THIRD_PARTY.md](THIRD_PARTY.md)).

Not affiliated with or endorsed by Niimbot.
