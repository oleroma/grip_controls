<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./media/logo_light.svg">
    <source media="(prefers-color-scheme: light)" srcset="./media/logo_dark.svg">
    <!-- The fallback image for older browsers -->
    <img alt="grip_controls" src="./media/logo_light.svg" width="200">
  </picture>
  <br>
</h1>

# Grip Controls

A front panel for `blender/Grip.blend`. It adds a **Grip** tab to the 3D Viewport sidebar (press **N**) with the settings people change most: which controller is built, how smooth the preview is, how tight parts fit, the feature switches, and the main sizes and positions of triggers, bumpers, sticks, buttons and the battery compartment.

It does not replace the layer controls (`<layer> layer controls`, gathered in the group `layers`). Everything else is still there. The tab is a shortcut to the values you reach for most, without going into node groups.

Every field in the tab is the real node input, shown in another place. Changing it is exactly the same as changing it in the node editor: undo works, and `blender_tracking` records it in `blender/tracking.json` when you save. Hover the name of a setting to see what it does. Global settings show the input's tooltip from the file, once Grip's `scripts/apply_tooltips.py` has written the tooltips into Grip.blend; until then the tooltip only names the node and input. The values under Parts have their tooltips in the add-on (`PART_TIPS` in `resolve.py`).

## Enable it

The add-on sits in the `extensions/` folder of the repository, next to `combi_export` and `blender_tracking`. If you already added that folder as a local repository, it is listed there:

1. Edit › Preferences › Get Extensions.
2. If the folder is not a repository yet: Repositories (the drop-down at the top right) › **+** › Add Local Repository, and choose the `extensions/` folder of your Grip clone.
3. Find **Grip Controls** in the list and enable it.

It needs Blender 5.2 or newer. In any other file than Grip.blend the tab only says that it is meant for Grip.blend.

## The panels

| Panel | What it is for |
|---|---|
| **Controller** | `variant`, `board` and `body type`, plus only the switches that matter for the chosen body (for example `fill type` for `indent`, `screws hollow` for shells). It warns when `variant` does not match the scene you are looking at, and has the variant sync (below). |
| **Preview quality** | `subdivision level` and `voxel resolution`. Keep both low while you edit; the export presets raise them on their own. |
| **Fit** | the three global menus `tolerance`, `press tolerance` and `cap tolerance`. Each part decides what tight, default and loose mean for itself; see [Fit and tolerances](https://github.com/oleroma/Grip/blob/main/docs/blender/customize/03-fit-and-tolerances.md). |
| **Features** | the global switches: `cable holder`, `stock bumpers`, wire cutouts, `horizontal buttons`, `button logo`, `marks`. |
| **Parts** | quick settings from the parameter layers that are on now (named on top, for example `GripD > GripX > GripV`). Each value comes from the top layer that sets it; a label ends with `(GripX)` or `(GripV)` when that is a lower layer, so editing it edits that layer. The values: R2 and R4 trigger length, width and position; bumper size and position; stick height, tilt range and top; the size of the four button families; the battery size. |
| **Case rig** (only in the rig scenes `GripV rig`, `GripX rig`, `GripD rig`) | the `use rig` switch, **Back to original** (every handle back to rest), **Save shape / Load shape** (handle positions as a `.json` preset), the R2/R4 press angle read-out (for the current variant and board) and, in GripV, the mock-up STL export. No sliders: shape the grip by dragging the handles (G move, R turn, S scale; Alt+G / Alt+R / Alt+S put one back), and change numbers in the parameter nodes. Switching to a rig scene sets `variant` to the one in its name, like the GripV, GripX and GripD scenes do. Back to original, Save shape and Load shape work on both rigs of the scene (the case rig and the parts rig). Each rig scene has a workspace of the same name; see [Rig workspaces](#rig-workspaces). It also shows which variant and board the part handles are placed for, with a button to place them again. |
| **Layers** (closed at first) | the parameter layers, top (wins) first, greyed when off for the current settings, and three tools, each in a small dialog: **New layer** copies any layer under a new name (single-user copies of its part groups, renamed `<name> <part> parameters`), adds its `<name> layer` group and flag, a `variant` menu item and `<name> layer controls` with GripV's frames, and puts it on top of the variant layers. **On top of** picks the variant it builds on: the new variant turns on that variant's layers and gives its `variant index`, so the case, rig and bakes build it the same way. **Purge same values** removes from a layer every value equal to what a layer under it (and the layers under that) gives, so only real overrides stay. It keeps a value when a variant or board the layer is used with would get another one without it, and says how many it kept; parts left empty leave the layer and their frame stays empty. **Delete layer** removes a layer with its groups, flag and menu item (not the root layer GripV, and not a flag other groups read). |
| **Release** (closed at first) | runs the Grip repository's `tools/release/rebuild.py` for the GripV or GripX scene in a background Blender, up to the release zips (it never publishes): **Parts** takes words of the parts to export (empty: all, `=name` an exact name, `"=abxy cap up"` in quotes for a name with spaces), with suggestions while typing and a live line showing which objects they pick, **Bake** rebakes the changed case bakes (it saves Grip.blend, so revert the file afterwards). **List parts** only shows what would be exported. **Stop** ends the rebuild and its bake; files already written stay. Save the file first: the rebuild reads it as saved. Output goes to the text block `Grip rebuild log` and to `build/rebuild.log` in the repository. |

Each part box ends with a grey line that names the part groups it edits, and the last line of a part section names the frame of the layer controls where the rest of that part's settings are.

A greyed row means the tab will not edit that value:

- **"set by …"**: the input is connected to another node, so a typed value would do nothing. Edit the node it names in the controls panel (tolerances come from `tolerance set` nodes this way).
- **"no layer sets this value"**: no layer that is on has that value, for example after a rename.
- **"preset not resolved"**: a preset menu is driven by a link, so the tab does not guess which preset is used.

## Keep variant in step with the scene

Which controller is built is decided by the global `variant`, not by the scene you look at. If they differ, the GripX scene shows GripX parts built from GripV numbers, which looks broken.

- **Match variant to scene** (Controller panel) sets `variant` to the scene you are in, once.
- **Keep variant in step with the scene** (Controller panel, also in the add-on preferences, on by default) does it for you. It checks whenever you switch scene or workspace, and once after opening the file, and sets `variant` to the scene the window shows when that is named after a variant (`GripV`, `GripX`, `GripD`, or a rig scene such as `GripD rig`). A variant without a scene of its own (a new layer built on GripX) stays as it is in the GripX scene. It replaces the `Auto sync workspaces` text block, so you no longer need to run that script.

The sync only writes when the value is different. When two windows show GripV and GripX at the same time it does nothing, because it cannot tell which one you mean; use the button then. The export presets set `variant` themselves, so exports never depend on it.

## Rig workspaces

Grip.blend has a workspace per rig scene: `GripV rig`, `GripX rig` and `GripD rig`, each right after its controller's tab. A rig workspace opens its rig scene in Pose Mode with the rig picked, so you can drag handles straight away.

The case rigs hold the grip shape only. The handles of the parts every variant shares (sticks, R2/R4, R1) are in one armature, `parts rig`, linked into every rig scene. A move there applies to every variant. Each handle hangs on a socket bone that the add-on puts where the current `variant` has that part, moved by the `board` (how far the board's footprint for the part sits from Alpakka's). It does this when `variant` or `board` changes and after a file loads. Shapes saved before the split still load: each rig takes the handles it has.

- The **Controller** panel has buttons to them: in GripV a **GripV rig** button, in GripX **GripD rig** and **GripX rig**. In a rig workspace it has **Back to GripV** (or GripX) instead.
- **Pick the rig in rig workspaces** (add-on preferences, on by default): if another object was left active in a rig scene, Blender can't enter Pose Mode when you open its workspace. The add-on then makes the rig active and puts it in Pose Mode, once, right after the switch.

## How it finds the nodes (for contributors)

The tab looks everything up by name, as spelled in the file. `layers.py` reads the layer system Grip's `scripts/parameters/variant_layers.py` built:

- `part layers`: one Join Bundle of every `<layer> layer` group; the first link (shown on top) wins. That order is the layer stack.
- `<layer> layer`: a Combine named after the layer gathers the part groups (`<layer> <part> parameters`); a Switch passes it while the layer's flag (a `global outputs` output) is on. The root layer GripV has no flag.
- `global parameters`: each flag is a Combine Bundle item fed from the `variant` (or `board`) Menu Switch, maybe through Boolean Math. The tab evaluates that with the current menu values to know which layers are on.
- A part group is plain Combine Bundles. A value is a Combine item; a preset menu (GripX sticks) is a Menu Switch of Combines, and the selected one wins. A value linked from a Menu Switch with its own menu (stick top shape) is edited on that menu.

`SECTIONS` in `resolve.py` lists the values each part section shows by bundle item name (a tuple holds old spellings too, such as `stick heght`).

The code is split so the lookups can be tested without drawing:

| File | Job |
|---|---|
| `layers.py` | reads the layer stack and flags, and the layer tools (new, purge, delete). |
| `resolve.py` | the name tables and the lookups. Reads only, except `set_variant`. |
| `ui.py` | the panels, the operators and the preferences. Drawing never writes and never raises; an unexpected error becomes a line in the panel. Each setting's name is a flat button (`grip.input_info`) whose tooltip is the description of the group input, because a plain field in a sidebar would only show Blender's generic socket tooltip. |
| `sync.py` | the variant sync: a message bus subscription on window scene and workspace switches, renewed after every file load. |

To **add a field**, add a value name to a block in `SECTIONS` and its tooltip to `PART_TIPS` (or a name to one of the global tuples) and run the tests.

## Tests

```
python -I tests/test_grip_controls.py
```

The tests run on the dev PC; GitHub CI doesn't run them on push. When the PC is offline, the manual `fallback.yml` workflow runs them with the `bpy` module . The tests live in this repository only; they are not copied into Grip. Use a Python with the `bpy` module of Blender 5.2 or newer. The tests do not open Grip.blend. They build a small file shaped like its parameter layers (variant and board menus, flags, part groups, layer groups, `part layers`, layer controls), enable the add-on from the `extensions/` folder the way a user does, and check which layers are on, which layer each field edits, that drawing writes nothing, the variant sync, the layer tools and the clean-up when the add-on is disabled.

## License

GPL 3.0 or later, see [LICENSE](LICENSE). The rest of the Grip repository is under CC BY-NC-SA 4.0.
