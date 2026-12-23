"""Tests for the Grip Controls extension. Run with a Python that has the bpy module (Blender 5.2 or newer):

    python -I tests/test_grip_controls.py

The add-on is enabled from this repository (its root is used as the extensions folder). The tracking.json tests read
blender/tracking.json from a Grip clone: set GRIP_REPO to its path, or keep it next to this repository as ../Grip.
They are skipped when the file is not found.

Grip.blend is not opened. The tests build a small file shaped like Grip.blend's parameter layers (variant and board
menus, layer flags, part groups, `<layer> layer` groups, `part layers`, layer controls), enable the add-on from the
extensions folder the way a user does (a local repository), and check what the panels find and draw and what the
layer tools do.
"""
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
EXTENSIONS = os.path.dirname(HERE)
EXT_DIR = os.path.join(EXTENSIONS, "grip_controls")
GRIP = os.environ.get("GRIP_REPO") or os.path.join(os.path.dirname(EXTENSIONS), "Grip")
TRACKING = os.path.join(GRIP, "blender", "tracking.json")

# Keep Blender's user folders out of the real ones, and no __pycache__ in the repository
_USER = tempfile.mkdtemp(prefix="grip_controls_test_")
atexit.register(shutil.rmtree, _USER, ignore_errors=True)
os.environ["BLENDER_USER_RESOURCES"] = _USER
sys.dont_write_bytecode = True

import bpy  # noqa: E402
import addon_utils  # noqa: E402  (comes with bpy)

REPO_MODULE = "grip_test"
ADDON = f"bl_ext.{REPO_MODULE}.grip_controls"


# ---------------------------------------------------------------- add-on

def enable_addon():
    """Adds the extensions folder as a local repository and enables the add-on from it."""
    bpy.context.preferences.use_preferences_save = False
    repos = bpy.context.preferences.extensions.repos
    if not any(r.module == REPO_MODULE for r in repos):
        repos.new(name=REPO_MODULE, module=REPO_MODULE, custom_directory=EXTENSIONS, source='USER')
    module = addon_utils.enable(ADDON, default_set=True, handle_error=None)
    if module is None:
        raise RuntimeError(f"could not enable {ADDON}")
    return module


def disable_addon():
    addon_utils.disable(ADDON, default_set=True)


def submodule(name):
    return sys.modules[f"{ADDON}.{name}"]


# ---------------------------------------------------------------- fixture: a small file with parameter layers

MENUS = {
    "variant": ("GripV", "GripX", "GripD"),
    "board": ("alpakka", "osumgp"),
    "body type": ("standard", "indent", "hollow", "lattice"),
    "subdivision level": ("low", "medium", "high"),
    "voxel resolution": ("low", "medium", "high"),
    "tolerance": ("tight", "default", "loose"),
    "press tolerance": ("tight", "default", "loose"),
    "cap tolerance": ("tight", "default", "loose"),
    "fill type": ("Gyroid", "Diamond"),
}
GLOBAL_BOOLS = ("hollow top", "ribs", "pillars", "screws", "screws hollow", "cable holder", "stock bumpers",
                "top wire cutouts", "R4 wire cutouts", "horizontal buttons", "button logo", "marks")
FLAGS = ("GripX layer", "GripD layer", "OSUMGP layer")


def new_tree(name):
    return bpy.data.node_groups.new(name, "GeometryNodeTree")


def menu_switch(tree, name, items, data_type="INT"):
    ms = tree.nodes.new("GeometryNodeMenuSwitch")
    ms.name = ms.label = name
    ms.data_type = data_type
    ms.enum_items.clear()
    for i, item in enumerate(items):
        ms.enum_items.new(item)
        if data_type == "INT":
            ms.inputs[item].default_value = i
    return ms


def build_globals():
    gp = new_tree("global parameters")
    gp.interface.new_socket("Bundle", in_out='OUTPUT', socket_type='NodeSocketBundle')
    for name in MENUS:
        gp.interface.new_socket(name, in_out='INPUT', socket_type='NodeSocketMenu')
    for name in GLOBAL_BOOLS:
        gp.interface.new_socket(name, in_out='INPUT', socket_type='NodeSocketBool')
    gi = gp.nodes.new("NodeGroupInput")
    out = gp.nodes.new("NodeGroupOutput")
    cb = gp.nodes.new("NodeCombineBundle")
    cb.bundle_items.clear()
    for flag in FLAGS:
        cb.bundle_items.new("BOOLEAN", flag)
    cb.bundle_items.new("INT", "variant index")
    gp.links.new(cb.outputs[0], out.inputs[0])
    switches = {}
    for name, items in MENUS.items():
        ms = menu_switch(gp, name, items)
        gp.links.new(gi.outputs[name], ms.inputs[0])
        switches[name] = ms
    v = switches["variant"]
    no = gp.nodes.new("FunctionNodeBooleanMath")
    no.operation = "NOT"
    no.label = "GripX layer = GripX or GripD"
    gp.links.new(v.outputs["GripV"], no.inputs[0])
    gp.links.new(no.outputs[0], cb.inputs["GripX layer"])
    gp.links.new(v.outputs["GripD"], cb.inputs["GripD layer"])
    gp.links.new(v.outputs[0], cb.inputs["variant index"])
    gp.links.new(switches["board"].outputs["osumgp"], cb.inputs["OSUMGP layer"])

    glob = new_tree("global")
    glob.interface.new_socket("Bundle", in_out='OUTPUT', socket_type='NodeSocketBundle')
    node = glob.nodes.new("GeometryNodeGroup")
    node.node_tree = gp
    node.name = "global parameters"
    o = glob.nodes.new("NodeGroupOutput")
    glob.links.new(node.outputs[0], o.inputs[0])
    for name, value in (("variant", "GripV"), ("board", "alpakka"), ("body type", "standard"),
                        ("horizontal buttons", True), ("screws", True)):
        node.inputs[name].default_value = value

    go = new_tree("global outputs")
    gn = go.nodes.new("GeometryNodeGroup")
    gn.node_tree = glob
    sep = go.nodes.new("NodeSeparateBundle")
    sep.bundle_items.clear()
    go_out = go.nodes.new("NodeGroupOutput")
    go.links.new(gn.outputs[0], sep.inputs[0])
    for flag in FLAGS:
        sep.bundle_items.new("BOOLEAN", flag)
        go.interface.new_socket(flag, in_out='OUTPUT', socket_type='NodeSocketBool')
        go.links.new(sep.outputs[flag], go_out.inputs[flag])
    sep.bundle_items.new("INT", "variant index")
    go.interface.new_socket("variant index", in_out='OUTPUT', socket_type='NodeSocketInt')
    go.links.new(sep.outputs["variant index"], go_out.inputs["variant index"])
    return node


def part_group(name, values, presets=None, menu_keys=()):
    """A part group: one Combine of `values` ({key: value}); `presets` {item: {key: value}} adds a preset Menu
    Switch of Combines joined on top; `menu_keys` are fed by a Menu Switch with its own menu (stick top shape)."""
    tree = new_tree(name)
    tree.interface.new_socket("Bundle", in_out='OUTPUT', socket_type='NodeSocketBundle')
    out = tree.nodes.new("NodeGroupOutput")
    join = tree.nodes.new("NodeJoinBundle")
    tree.links.new(join.outputs[0], out.inputs[0])
    main = tree.nodes.new("NodeCombineBundle")
    main.name = main.label = name
    main.bundle_items.clear()
    for key, value in values.items():
        main.bundle_items.new("FLOAT" if isinstance(value, float) else "INT", key)
        main.inputs[key].default_value = value
    for key in menu_keys:
        main.bundle_items.new("INT", key)
        ms = menu_switch(tree, f"{key} menu", ("circle", "square"))
        tree.links.new(ms.outputs[0], main.inputs[key])
    if presets:
        ms = menu_switch(tree, "stick menu", tuple(presets), "BUNDLE")
        for item, vals in presets.items():
            c = tree.nodes.new("NodeCombineBundle")
            c.name = c.label = f"{name}: {item}"
            c.bundle_items.clear()
            for key, value in vals.items():
                c.bundle_items.new("FLOAT", key)
                c.inputs[key].default_value = value
            tree.links.new(c.outputs[0], ms.inputs[item])
        ms.inputs[0].default_value = tuple(presets)[0]
        tree.links.new(ms.outputs[0], join.inputs[0])
    tree.links.new(main.outputs[0], join.inputs[0])   # made last: shown first, wins over the preset
    return tree


def root_layer(name, parts):
    g = new_tree(f"{name} layer")
    g.interface.new_socket("Bundle", in_out='OUTPUT', socket_type='NodeSocketBundle')
    g.interface.new_socket("part", in_out='INPUT', socket_type='NodeSocketString')
    gi = g.nodes.new("NodeGroupInput")
    top = g.nodes.new("NodeCombineBundle")
    top.name = top.label = name
    top.bundle_items.clear()
    for part, pg in parts.items():
        n = g.nodes.new("GeometryNodeGroup")
        n.node_tree = pg
        top.bundle_items.new("BUNDLE", part)
        g.links.new(n.outputs[0], top.inputs[part])
    get = g.nodes.new("NodeGetBundleItem")
    get.socket_type = "BUNDLE"
    g.links.new(top.outputs[0], get.inputs["Bundle"])
    g.links.new(gi.outputs["part"], get.inputs["Path"])
    o = g.nodes.new("NodeGroupOutput")
    g.links.new(get.outputs["Item"], o.inputs[0])
    return g


TRIG = {"trigger length": 28.0, "width": 10.0, "shift z": 1.0, "x offset": 2.0, "button radius offset": 0.5}


def build_fixture():
    """Layers GripV (root, every value), GripX, GripD (variant layers) and OSUMGP (board layer), top wins."""
    layers = submodule("layers")
    build_globals()
    by = {
        "GripV": {"R2": part_group("GripV R2 parameters", TRIG),
                  "stick L": part_group("GripV stick L parameters",
                                        {"stick heght": 20.0, "range degrees": 24.0, "stick top radius": 7.0},
                                        menu_keys=("top type",)),
                  "abxy": part_group("GripV abxy parameters", {"base width": 6.0, "SMD height": 4.4})},
        "GripX": {"R2": part_group("GripX R2 parameters", {"trigger length": 30.0, "width": 12.0}),
                  "stick L": part_group("GripX stick L parameters", {"range degrees": 24.0},
                                        presets={"Xbox cap": {"stick heght": 22.0},
                                                 "Elite": {"stick heght": 25.0}})},
        "GripD": {"R2": part_group("GripD R2 parameters", {"width": 14.0})},
        "OSUMGP": {"abxy": part_group("OSUMGP abxy parameters", {"base width": 6.0, "SMD height": 5.0})},
    }
    trees = {"GripV": root_layer("GripV", by["GripV"])}
    for name in ("GripX", "GripD", "OSUMGP"):
        trees[name] = layers.build_layer_group(name, by[name], f"{name} layer")
    pl = new_tree("part layers")
    pl.interface.new_socket("Bundle", in_out='OUTPUT', socket_type='NodeSocketBundle')
    pl.interface.new_socket("part", in_out='INPUT', socket_type='NodeSocketString')
    gi = pl.nodes.new("NodeGroupInput")
    j = pl.nodes.new("NodeJoinBundle")
    o = pl.nodes.new("NodeGroupOutput")
    pl.links.new(j.outputs[0], o.inputs[0])
    for name in ("GripV", "GripX", "GripD", "OSUMGP"):      # made last = first = wins
        n = pl.nodes.new("GeometryNodeGroup")
        n.node_tree = trees[name]
        pl.links.new(gi.outputs["part"], n.inputs["part"])
        pl.links.new(n.outputs[0], j.inputs[0])
    # the GripV layer controls (template) and the `layers` group with a LAYERS frame
    tmpl = new_tree("GripV layer controls")
    for label, parts in (("TRIGGERS", ("R2",)), ("STICKS", ("stick L",)), ("BUTTONS", ("abxy",))):
        fr = tmpl.nodes.new("NodeFrame")
        fr.name = fr.label = label
        for i, part in enumerate(parts):
            n = tmpl.nodes.new("GeometryNodeGroup")
            n.node_tree = by["GripV"][part]
            n.parent = fr
            n.location = (20, -50 - 36 * i)
    for name in ("GripX", "GripD", "OSUMGP"):
        layers.build_controls(name, by[name])
    lg = new_tree("layers")
    fr = lg.nodes.new("NodeFrame")
    fr.label = "LAYERS"
    for i, name in enumerate(["GripV layer controls", "GripX layer controls", "GripD layer controls",
                              "OSUMGP layer controls"]):
        n = lg.nodes.new("GeometryNodeGroup")
        n.node_tree = bpy.data.node_groups[name]
        n.name = n.label = name
        n.parent = fr
        n.location = (30, -40 - 40 * i)
    return by


def set_global(name, value):
    bpy.data.node_groups["global"].nodes["global parameters"].inputs[name].default_value = value


def clear_fixture():
    for tree in list(bpy.data.node_groups):
        bpy.data.node_groups.remove(tree)


def snapshot():
    """Every input value of every node, to prove that drawing writes nothing."""
    values = {}
    for tree in bpy.data.node_groups:
        for node in tree.nodes:
            for socket in node.inputs:
                if hasattr(socket, "default_value"):
                    value = socket.default_value
                    values[(tree.name, node.name, socket.identifier)] = (
                        tuple(value) if hasattr(value, "__len__") and not isinstance(value, str) else value)
            if node.bl_idname == "FunctionNodeInputMenu":
                values[(tree.name, node.name, "value")] = node.value
    return values


# ---------------------------------------------------------------- a layout that records what the panels draw

class FakeLayout:
    """Stands in for bpy.types.UILayout. prop() reads the property, so a wrong name fails the test.

    A field is drawn as a label button (grip.input_info) followed by the value without text; the log records the
    value under the label shown next to it.
    """

    def __init__(self, log, enabled=True, state=None):
        self.log = log
        self.state = state if state is not None else {"label": None}
        self.parent_enabled = enabled
        self.enabled = True
        self.alert = False
        self.active = True
        self.use_property_split = False
        self.use_property_decorate = True
        self.scale_y = 1.0

    def _child(self):
        return FakeLayout(self.log, self.parent_enabled and self.enabled, self.state)

    def row(self, align=False, heading=""):
        return self._child()

    column = box = row

    def split(self, factor=0.0, align=False):
        return self._child()

    def separator(self, factor=1.0):
        pass

    def label(self, text="", icon='NONE'):
        self.log.append(("label", text, self.parent_enabled and self.enabled))
        self.state["label"] = text

    def prop(self, data, prop, text=None, **_kwargs):
        if not hasattr(data, prop):
            raise AttributeError(f"{data!r} has no property {prop!r}")
        getattr(data, prop)
        if text == "":
            text, self.state["label"] = self.state["label"], None
        self.log.append(("prop", text, self.parent_enabled and self.enabled, data, prop))

    def operator(self, idname, text="", icon='NONE', emboss=True):
        category, name = idname.split(".")
        if not hasattr(getattr(bpy.ops, category), name):
            raise AttributeError(f"no operator {idname}")
        props = SimpleNamespace()
        self.log.append(("operator", idname, self.parent_enabled and self.enabled, text, props))
        self.state["label"] = text
        return props


def draw_panel(cls, context):
    """Runs a panel's poll and draw like Blender. Returns the recorded calls, or None when poll hides it."""
    if hasattr(cls, "poll") and not cls.poll(context):
        return None
    log = []
    cls.draw(SimpleNamespace(layout=FakeLayout(log), section=getattr(cls, "section", None)), context)
    return log


def fake_context(scene_name="GripV", window_scenes=None):
    scene = bpy.data.scenes.get(scene_name) or bpy.context.scene
    windows = [SimpleNamespace(scene=bpy.data.scenes[n]) for n in (window_scenes or [])]
    return SimpleNamespace(scene=scene, preferences=bpy.context.preferences,
                           window_manager=SimpleNamespace(windows=windows))


def labels(log):
    return [entry[1] for entry in log]


def props(log):
    """The first prop drawn under each label."""
    found = {}
    for entry in log:
        if entry[0] == "prop":
            found.setdefault(entry[1], entry)
    return found


# ---------------------------------------------------------------- tests

class GripControlsTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        clear_fixture()
        enable_addon()
        cls.resolve = submodule("resolve")
        cls.layers = submodule("layers")
        cls.sync = submodule("sync")
        cls.ui = submodule("ui")

    @classmethod
    def tearDownClass(cls):
        disable_addon()
        clear_fixture()

    def setUp(self):
        clear_fixture()
        self.by = build_fixture()
        self.prefs = bpy.context.preferences.addons[ADDON].preferences
        self.prefs.sync_variant = False

    # registration -------------------------------------------------------

    def test_registered(self):
        for name in ("VIEW3D_PT_grip_controller", "VIEW3D_PT_grip_parts", "VIEW3D_PT_grip_triggers",
                     "VIEW3D_PT_grip_layers", "GRIP_OT_layer_new", "GRIP_OT_layer_purge", "GRIP_OT_layer_delete"):
            self.assertTrue(hasattr(bpy.types, name), name)

    def test_manifest_valid(self):
        tool = os.path.join(bpy.utils.system_resource('SCRIPTS'), "addons_core", "bl_pkg", "cli", "blender_ext.py")
        if not os.path.exists(tool):
            self.skipTest("Blender's extension tool not found")
        result = subprocess.run([sys.executable, "-I", tool, "validate", EXT_DIR], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(hasattr(sys.modules[ADDON], "bl_info"))

    # reading layers -----------------------------------------------------

    def test_stack_and_kinds(self):
        L = self.layers
        self.assertTrue(L.is_layer_file())
        self.assertEqual(L.stack(), ["OSUMGP", "GripD", "GripX", "GripV"])
        self.assertEqual([L.kind(l) for l in L.stack()], ["other", "variant", "variant", "root"])
        self.assertEqual(L.flag_table(), {"GripX layer": {"GripX", "GripD"}, "GripD layer": {"GripD"}})
        self.assertEqual(list(L.layer_parts("GripX")), ["R2", "stick L"])

    def test_layers_on(self):
        r = self.resolve
        self.assertEqual(r.layers_on(), ["GripV"])
        set_global("variant", "GripD")
        self.assertEqual(r.layers_on(), ["GripD", "GripX", "GripV"])
        set_global("board", "osumgp")
        self.assertEqual(r.layers_on(), ["OSUMGP", "GripD", "GripX", "GripV"])
        self.assertEqual(r.layers_on("GripV"), ["OSUMGP", "GripV"])

    def test_family_and_scenes(self):
        r = self.resolve
        self.assertEqual(r.family("GripD"), "GripX")
        self.assertTrue(r.shows("GripX", "GripD"))
        self.assertFalse(r.shows("GripV", "GripD"))
        self.assertTrue(r.shows("GripD rig", "GripD"))
        self.assertFalse(r.shows("GripX rig", "GripD"))
        self.assertTrue(r.shows("source", "GripD"))
        self.assertEqual(r.variant_for_rig_scene("GripD rig"), "GripD")
        scene = bpy.data.scenes.new("GripD")          # GripD with a scene of its own: GripX no longer shows it
        try:
            self.assertFalse(r.shows("GripX", "GripD"))
            self.assertTrue(r.shows("GripD", "GripD"))
            self.assertEqual(r.variant_for_scene("GripD"), "GripD")
        finally:
            bpy.data.scenes.remove(scene)

    def test_body_inputs_follow_family(self):
        r = self.resolve
        self.assertIn("hollow top", r.body_inputs("GripV", "standard", False))
        self.assertNotIn("hollow top", r.body_inputs("GripD", "standard", False))

    # the Grip tab ------------------------------------------------------

    def block(self, key, title):
        section = self.resolve.SECTIONS_BY_KEY[key]
        block = next(b for b in section.blocks if b.title == title)
        return self.resolve.resolve_block(block)

    def test_fields_from_top_layer(self):
        set_global("variant", "GripD")
        rows = {f.label: f for f in self.block("triggers", "R2 trigger").rows}
        self.assertEqual(rows["width"].socket.id_data.name, "GripD R2 parameters")
        self.assertEqual(rows["trigger length (GripX)"].socket.default_value, 30.0)
        self.assertEqual(rows["x offset (GripV)"].socket.id_data.name, "GripV R2 parameters")
        self.assertIsNone(rows["width"].problem)

    def test_stick_preset_and_menu(self):
        set_global("variant", "GripX")
        rows = self.block("sticks", "Left stick").rows
        selector = rows[0]
        self.assertEqual(selector.item, "Xbox cap")
        fields = {f.label: f for f in rows[1:]}
        self.assertEqual(fields["stick height"].socket.default_value, 22.0)
        selector.data.default_value = "Elite"
        fields = {f.label: f for f in self.block("sticks", "Left stick").rows[1:]}
        self.assertEqual(fields["stick height"].socket.default_value, 25.0)
        top = fields["top type (GripV)"]
        self.assertEqual(top.socket.node.bl_idname, "GeometryNodeMenuSwitch")    # edited on its menu
        self.assertIsNone(top.source)
        self.assertEqual(fields["stick top radius (GripV)"].socket.default_value, 7.0)

    def test_missing_value(self):
        rows = {f.label: f for f in self.block("battery", "Battery compartment").rows}
        self.assertEqual(rows["battery length"].problem, self.resolve.NO_LAYER)

    def test_draw_all_panels_writes_nothing(self):
        ui = self.ui
        before = snapshot()
        for variant, scene in (("GripV", "GripV"), ("GripX", "GripX"), ("GripD", "GripX")):
            set_global("variant", variant)
            before = snapshot()
            for cls in ui.classes:
                if isinstance(cls, type) and issubclass(cls, bpy.types.Panel):
                    draw_panel(cls, fake_context(scene))
            self.assertEqual(snapshot(), before, variant)

    def test_layers_panel(self):
        set_global("variant", "GripD")
        log = draw_panel(self.ui.VIEW3D_PT_grip_layers, fake_context())
        rows = [e for e in log if e[0] == "label" and "parts)" in e[1]]
        self.assertEqual([e[1].split()[0] for e in rows], ["OSUMGP", "GripD", "GripX", "GripV"])
        self.assertEqual([e[2] for e in rows], [False, True, True, True])
        ops = [e[1] for e in log if e[0] == "operator"]
        self.assertEqual(ops, ["grip.layer_new", "grip.layer_purge", "grip.layer_delete"])

    # sync ---------------------------------------------------------------

    def test_sync_keeps_gripd_in_gripx_scene(self):
        for name in ("GripV", "GripX"):
            if name not in bpy.data.scenes:
                bpy.data.scenes.new(name)
        set_global("variant", "GripD")
        self.assertFalse(self.sync.sync_scene(bpy.data.scenes["GripX"]))
        self.assertEqual(self.resolve.current_variant(), "GripD")
        self.assertTrue(self.sync.sync_scene(bpy.data.scenes["GripV"]))
        self.assertEqual(self.resolve.current_variant(), "GripV")

    # layer tools --------------------------------------------------------

    def test_new_layer(self):
        L = self.layers
        problem, report = L.new_layer("GripD", "GripQ", "GripD")
        self.assertIsNone(problem, problem)
        self.assertEqual(L.stack(), ["OSUMGP", "GripQ", "GripD", "GripX", "GripV"])
        self.assertIn("GripQ", L.variant_items())
        self.assertEqual(L.flag_table()["GripQ layer"], {"GripQ"})
        self.assertEqual(L.flag_table()["GripX layer"], {"GripX", "GripD", "GripQ"})
        pg = L.layer_parts("GripQ")["R2"]
        self.assertEqual(pg.name, "GripQ R2 parameters")
        self.assertIsNot(pg, self.by["GripD"]["R2"])
        self.assertIn("GripQ R2 parameters", [n.name for n in pg.nodes])
        set_global("variant", "GripQ")
        self.assertEqual(self.resolve.layers_on(), ["GripQ", "GripD", "GripX", "GripV"])
        self.assertEqual(self.resolve.family("GripQ"), "GripX")
        ctl = bpy.data.node_groups["GripQ layer controls"]
        self.assertEqual(sorted(f.label for f in ctl.nodes if f.bl_idname == "NodeFrame"),
                         ["BUTTONS", "STICKS", "TRIGGERS"])
        rows = [n.node_tree.name for n in sorted(bpy.data.node_groups["layers"].nodes, key=lambda n: -n.location.y)
                if n.bl_idname == "GeometryNodeGroup"]
        self.assertEqual(rows[-1], "GripQ layer controls")
        self.assertEqual(L.new_layer("GripV", "GripQ", "GripV")[0], "GripQ exists already")

    def test_new_layer_on_gripv_keeps_gripx_off(self):
        L = self.layers
        self.assertIsNone(L.new_layer("GripV", "GripW", "GripV")[0])
        set_global("variant", "GripW")
        self.assertEqual(self.resolve.layers_on(), ["GripW", "GripV"])
        self.assertEqual(self.resolve.family("GripW"), "GripV")
        set_global("variant", "GripX")
        self.assertEqual(self.resolve.layers_on(), ["GripX", "GripV"])      # the others unchanged

    def test_purge(self):
        L = self.layers
        L.new_layer("GripX", "GripZ", "GripX")
        tree = L.layer_parts("GripZ")["R2"]
        main = tree.nodes["GripZ R2 parameters"]
        main.inputs["width"].default_value = 13.0                            # a real change
        problem, report = L.purge("GripZ", "GripX")
        self.assertIsNone(problem)
        self.assertEqual([i.name for i in main.bundle_items], ["width"])
        self.assertEqual(list(L.layer_parts("GripZ")), ["R2"])               # stick L had nothing of its own
        self.assertNotIn("GripZ stick L parameters", bpy.data.node_groups)
        self.assertEqual(L.purge("GripV", "GripX")[0], "GripV is the root layer: it holds every value")

    def test_purge_against_lower_layer(self):
        L = self.layers
        L.new_layer("GripV", "GripW", "GripV")
        L.purge("GripW", "GripX")                    # GripX, then GripV under it
        r2 = L.layer_parts("GripW")["R2"].nodes["GripW R2 parameters"]
        self.assertEqual(sorted(i.name for i in r2.bundle_items), ["trigger length", "width"])

    def test_purge_refuses_a_layer_above(self):
        L = self.layers
        before = snapshot()
        self.assertEqual(L.purge("GripX", "OSUMGP")[0], "OSUMGP is above GripX: compare with a layer under it")
        self.assertEqual(L.purge("GripX", "GripD")[0], "GripD is above GripX: compare with a layer under it")
        self.assertEqual(snapshot(), before)

    def test_purge_keeps_what_another_variant_needs(self):
        """OSUMGP's base width is GripV's, but on the OSUMGP board GripX would get GripX's without it."""
        L = self.layers
        x = part_group("GripX abxy parameters", {"base width": 9.0})
        tree, top = L.layer_tree("GripX"), L.layer_top("GripX")
        node = tree.nodes.new("GeometryNodeGroup")
        node.node_tree = x
        top.bundle_items.new("BUNDLE", "abxy")
        tree.links.new(node.outputs[0], top.inputs["abxy"])
        problem, report = L.purge("OSUMGP", "GripV")
        self.assertIsNone(problem)
        self.assertIn("removed 0 values", report)
        self.assertIn("kept 1 equal ones", report)
        main = L.layer_parts("OSUMGP")["abxy"].nodes["OSUMGP abxy parameters"]
        self.assertEqual([i.name for i in main.bundle_items], ["base width", "SMD height"])
        x.nodes["GripX abxy parameters"].inputs["base width"].default_value = 6.0     # now the same everywhere
        L.purge("OSUMGP", "GripV")
        self.assertEqual([i.name for i in main.bundle_items], ["SMD height"])

    def test_purge_keeps_another_preset_choice(self):
        """A copy whose preset menu is on another preset keeps the values that preset gives."""
        L = self.layers
        L.new_layer("GripX", "GripZ", "GripX")
        tree = L.layer_parts("GripZ")["stick L"]
        tree.nodes["stick menu"].inputs[0].default_value = "Elite"
        L.purge("GripZ", "GripX")
        set_global("variant", "GripZ")
        fields = {f.label: f for f in self.block("sticks", "Left stick").rows if hasattr(f, "socket")}
        self.assertEqual(fields["stick height"].socket.default_value, 25.0)
        self.assertEqual(list(L.layer_parts("GripZ")), ["stick L"])

    def test_layers_under(self):
        L = self.layers
        self.assertEqual(sorted(L.layers_under("OSUMGP")),
                         [["GripD", "GripX", "GripV"], ["GripV"], ["GripX", "GripV"]])
        self.assertEqual(L.layers_under("GripX"), [["GripV"]])

    def test_same_input_reads_value_nodes(self):
        L = self.layers
        tree = new_tree("values")
        cb = tree.nodes.new("NodeCombineBundle")
        cb.bundle_items.clear()
        for key, kind in (("a", "FLOAT"), ("b", "FLOAT"), ("u", "VECTOR"), ("v", "VECTOR")):
            cb.bundle_items.new(kind, key)
            node = tree.nodes.new("ShaderNodeValue" if kind == "FLOAT" else "FunctionNodeInputVector")
            node.name = key
            tree.links.new(node.outputs[0], cb.inputs[key])
        self.assertTrue(L.same_input(cb.inputs["a"], cb.inputs["b"]))
        self.assertTrue(L.same_input(cb.inputs["u"], cb.inputs["v"]))
        tree.nodes["b"].outputs[0].default_value = 2.0
        tree.nodes["v"].vector = (0, 0, 1)
        self.assertFalse(L.same_input(cb.inputs["a"], cb.inputs["b"]))
        self.assertFalse(L.same_input(cb.inputs["u"], cb.inputs["v"]))

    def test_dialogs(self):
        """The layer menus keep their strings, and Purge opens with nothing picked."""
        ui = self.ui
        self.assertIs(ui._layer_items(None, None), ui._layer_items(None, None))
        self.assertIs(ui._variant_items(None, None), ui._variant_items(None, None))
        self.assertEqual(ui._pick_layer_items(None, None)[0][0], ui.PICK_LAYER)
        with self.assertRaisesRegex(RuntimeError, "pick two layers"):
            bpy.ops.grip.layer_purge('EXEC_DEFAULT')
        with self.assertRaisesRegex(RuntimeError, "pick two layers"):
            bpy.ops.grip.layer_purge('EXEC_DEFAULT', layer="GripX")
        log = []
        op = SimpleNamespace(layout=FakeLayout(log), layer="GripX", base="OSUMGP", drop_empty=True)
        ui.GRIP_OT_layer_purge.draw(op, None)
        self.assertIn("OSUMGP is above GripX: compare with a layer under it", labels(log))

    def test_part_tooltips(self):
        r = self.resolve
        for spec, tip in r.TIP_OF.items():
            self.assertTrue(tip, spec)
        set_global("variant", "GripX")
        log = []
        for key in ("triggers", "sticks"):
            self.ui.draw_section(FakeLayout(log), r.SECTIONS_BY_KEY[key], "GripX")
        tips = {e[3]: e[4].tip for e in log if e[0] == "operator"}
        self.assertEqual(tips["trigger length"], r.PART_TIPS["triggers"]["trigger length"])
        self.assertEqual(tips["x offset (GripV)"], r.PART_TIPS["triggers"]["x offset"])
        self.assertEqual(tips["top type (GripV)"], r.PART_TIPS["sticks"]["top type"])
        info = SimpleNamespace(tree="", node="", socket="", tip=tips["trigger length"])
        self.assertEqual(self.ui.GRIP_OT_input_info.description(None, info), tips["trigger length"])

    def test_delete_layer(self):
        L = self.layers
        L.new_layer("GripD", "GripQ", "GripD")
        set_global("variant", "GripQ")
        problem, report = L.delete_layer("GripQ")
        self.assertIsNone(problem, problem)
        self.assertEqual(L.stack(), ["OSUMGP", "GripD", "GripX", "GripV"])
        self.assertEqual(L.variant_items(), ["GripV", "GripX", "GripD"])
        self.assertEqual(L.flag_table(), {"GripX layer": {"GripX", "GripD"}, "GripD layer": {"GripD"}})
        self.assertFalse([g.name for g in bpy.data.node_groups if "GripQ" in g.name])
        self.assertEqual(self.resolve.current_variant(), "GripV")
        self.assertEqual(L.delete_layer("GripV")[0], "GripV is the root layer")

    def test_operators(self):
        self.assertEqual(bpy.ops.grip.layer_new('EXEC_DEFAULT', source="GripX", name="GripK", based_on="GripX"),
                         {'FINISHED'})
        self.assertEqual(bpy.ops.grip.layer_purge('EXEC_DEFAULT', layer="GripK", base="GripX"), {'FINISHED'})
        self.assertEqual(bpy.ops.grip.layer_delete('EXEC_DEFAULT', layer="GripK"), {'FINISHED'})
        with self.assertRaises(RuntimeError):         # reported as an error: the name is taken
            bpy.ops.grip.layer_new('EXEC_DEFAULT', source="GripX", name="GripX", based_on="GripX")


class StopTest(unittest.TestCase):
    """Stop ends the rebuild and the Blender it started for the bake."""

    @classmethod
    def setUpClass(cls):
        enable_addon()
        cls.release = submodule("release")

    @classmethod
    def tearDownClass(cls):
        disable_addon()

    def test_stop_ends_the_child(self):
        folder = tempfile.mkdtemp(prefix="grip_stop_")
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        ticks = os.path.join(folder, "ticks")
        child = ("import sys, time\nfor _ in range(600):\n"
                 "    open(sys.argv[1], 'a').write('x'); time.sleep(0.05)\n")
        parent = "import subprocess, sys; subprocess.call([sys.executable, '-c', sys.argv[1], sys.argv[2]])"
        process = self.release.start([sys.executable, "-c", parent, child, ticks], folder, subprocess.DEVNULL)
        for _ in range(200):
            if os.path.exists(ticks):
                break
            time.sleep(0.05)
        self.assertTrue(os.path.exists(ticks), "the child never started")
        self.release.stop(process)
        process.wait(10)
        time.sleep(0.3)
        size = os.path.getsize(ticks)
        time.sleep(0.5)
        self.assertEqual(os.path.getsize(ticks), size, "the child still runs")
        self.release.stop(process)            # already ended: nothing to do


class UnregisterTest(unittest.TestCase):

    def test_disable_cleans_up(self):
        enable_addon()
        sync = submodule("sync")
        disable_addon()
        self.assertFalse(hasattr(bpy.types, "VIEW3D_PT_grip_controller"))
        self.assertFalse(sync.is_subscribed())
        self.assertFalse(bpy.app.timers.is_registered(sync._sync_later))


class PartsRigTest(unittest.TestCase):
    """The parts rig: sockets placed where the variant has each part, moved by the board's footprint offset."""

    @classmethod
    def setUpClass(cls):
        enable_addon()
        cls.pr = submodule("parts_rig")

    @classmethod
    def tearDownClass(cls):
        clear_fixture()
        disable_addon()

    def setUp(self):
        self.window = bpy.context.window_manager.windows[0] if bpy.context.window_manager.windows else None
        if self.window is None:
            self.skipTest("no window in this build")
        clear_fixture()
        build_fixture()
        self.dir = tempfile.mkdtemp(prefix="grip_parts_rig_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        os.makedirs(os.path.join(self.dir, "boards"))
        self.board("alpakka", {"left_stick": (-23.5, -40.0)})
        self.board("osumgp", {"left_stick": (-48.7956, -18.995)})
        self.rig = self.make_rig()
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(self.dir, "Grip.blend"))
        self.rig = bpy.data.objects[self.pr.RIG]

    def tearDown(self):
        if self.window is not None:
            ob = bpy.data.objects.get(self.pr.RIG)
            if ob is not None:
                bpy.data.objects.remove(ob)
            if "parts rig" in bpy.data.scenes:
                bpy.data.scenes.remove(bpy.data.scenes["parts rig"])

    def board(self, name, rows):
        with open(os.path.join(self.dir, "boards", f"{name}.csv"), "w") as f:
            f.write("x,y,rot,bottom,present,thickness\n")
            for row in self.pr.BOARD_NAMES:
                x, y = rows.get(row, (0.0, 0.0))
                f.write(f"{x},{y},0,0,1,1.6\n")

    def make_rig(self):
        from mathutils import Matrix
        scene = bpy.data.scenes.new("parts rig")
        rig = bpy.data.objects.new(self.pr.RIG, bpy.data.armatures.new(self.pr.RIG))
        scene.collection.objects.link(rig)
        self.window.scene = scene
        vl = scene.view_layers[0]
        vl.objects.active = rig
        ctx = dict(window=self.window, scene=scene, view_layer=vl, active_object=rig, object=rig)
        with bpy.context.temp_override(**ctx):
            bpy.ops.object.mode_set(mode='EDIT')
            eb = rig.data.edit_bones
            for name in ("StickL top", "R2 button top", "R2 arch"):
                s, h = eb.new(name + " socket"), eb.new(name)
                for b in (s, h):
                    b.head, b.tail, b.roll = (0, 0, 0), (0, 1, 0), 0.0
                h.parent = s
            eb["R2 arch socket"].parent = eb["R2 button top"]
            bpy.ops.object.mode_set(mode='OBJECT')
        con = rig.pose.bones["StickL top"].constraints.new('LIMIT_LOCATION')
        con.name = "stay in range"

        def spot(x, y, z, **extra):
            return dict(matrix=[v for row in Matrix.Translation((x, y, z)) for v in row], **extra)
        rig["sockets"] = json.dumps({
            "0": {"StickL top": spot(-23.5, -52.5, 68.22, constraints={"stay in range": {"max_y": 5.0}}),
                  "R2 button top": spot(37.0, -24.0, 20.0), "R2 arch": spot(38.0, -25.0, 15.0, parent="R2 button top")},
            "1": {"StickL top": spot(-23.5, -52.5, 61.2, constraints={"stay in range": {"max_y": 3.0}}),
                  "R2 button top": spot(49.0, -6.0, 25.0), "R2 arch": spot(49.0, -8.0, 20.0, parent="R2 button top")},
        })
        rig["board rows"] = json.dumps({"StickL top": "left_stick", "R2 button top": "right_trigger",
                                        "R2 arch": "right_trigger"})
        return rig

    def socket(self, name):
        return tuple(round(v, 4) for v in self.rig.pose.bones[name + " socket"].matrix_basis.translation)

    def test_variant_spots(self):
        self.assertTrue(self.pr.place(self.rig, "GripV", "alpakka"))
        self.assertEqual(self.socket("StickL top"), (-23.5, -52.5, 68.22))
        self.assertAlmostEqual(self.rig.pose.bones["StickL top"].constraints[0].max_y, 5.0)
        self.assertFalse(self.pr.place(self.rig, "GripV", "alpakka"))       # nothing differs: no write
        self.pr.place(self.rig, "GripX", "alpakka")
        self.assertEqual(self.socket("StickL top"), (-23.5, -52.5, 61.2))
        self.assertAlmostEqual(self.rig.pose.bones["StickL top"].constraints[0].max_y, 3.0)
        self.pr.place(self.rig, "GripD", "alpakka")                         # GripD has GripX's variant index? else GripV
        self.assertIn(self.socket("StickL top")[2], (61.2, 68.22))
        self.assertEqual(self.rig["placed"], "GripD on alpakka")

    def test_board_moves_sockets(self):
        self.pr.place(self.rig, "GripX", "osumgp")
        self.assertEqual(self.socket("StickL top"), (-48.7956, -31.495, 61.2))
        # R2's footprint is the same on both boards here, so R2 stays
        self.assertEqual(self.socket("R2 button top"), (49.0, -6.0, 25.0))

    def test_child_socket_follows_its_handle(self):
        self.pr.place(self.rig, "GripX", "alpakka")
        bpy.context.view_layer.update()
        self.rig.pose.bones["R2 button top"].location = (1.0, 2.0, 3.0)
        self.window.scene.view_layers[0].update()
        world = self.rig.pose.bones["R2 arch socket"].matrix.translation
        self.assertEqual(tuple(round(v, 4) for v in world), (50.0, -6.0, 23.0))


class PressAngleTest(unittest.TestCase):
    """The press angle follows the variant's own trigger values and handles, and the board's switch."""

    @classmethod
    def setUpClass(cls):
        enable_addon()
        cls.rig = submodule("rig")
        cls.parts_rig = submodule("parts_rig")

    @classmethod
    def tearDownClass(cls):
        clear_fixture()
        disable_addon()

    VALUES = {"trigger radius": 30.0, "trigger top bevel": 1.0, "trigger height": 11.0, "button radius offset": 5.0,
              "button pressed height": 1.29, "x offset": 0.0}
    NORMALS = ((0.0, 1.0, 0.2), (0.3, 1.0, 0.0), (0.0, 1.0, 1.0))

    def setUp(self):
        clear_fixture()
        by = build_fixture()
        main = by["GripV"]["R2"].nodes["GripV R2 parameters"]
        for key, value in self.VALUES.items():
            if key not in main.inputs:
                main.bundle_items.new("FLOAT", key)
            main.inputs[key].default_value = value
        main = by["GripX"]["R2"].nodes["GripX R2 parameters"]
        main.bundle_items.new("FLOAT", "trigger radius")
        main.inputs["trigger radius"].default_value = 40.7
        self.build_handles()
        self.build_rig_group()
        record = new_tree("board alpakka")
        for name, value in (("board top edge Y", -12.0), ("board top Z", 40.0)):
            node = record.nodes.new("ShaderNodeValue")
            node.name = name
            node.outputs[0].default_value = value
        rows = {"right_trigger": (49.0, -19.0, True)}
        self.addCleanup(setattr, self.parts_rig, "board_rows", self.parts_rig.board_rows)
        self.parts_rig.board_rows = lambda board: rows if board == "alpakka" else {}

    def build_handles(self):
        tree = new_tree("handles")
        tree.interface.new_socket("Bundle", in_out='OUTPUT', socket_type='NodeSocketBundle')
        pick = tree.nodes.new("GeometryNodeIndexSwitch")
        pick.data_type = "BUNDLE"
        while len(pick.index_switch_items) < 3:
            pick.index_switch_items.new()
        for i, normal in enumerate(self.NORMALS):
            part, arm = tree.nodes.new("NodeCombineBundle"), tree.nodes.new("NodeCombineBundle")
            part.bundle_items.clear()
            arm.bundle_items.clear()
            for key, value in (("button top", (49.0, -5.0, 45.0)), ("face normal", normal), ("arch radius", 2.0)):
                vector = isinstance(value, tuple)
                node = tree.nodes.new("FunctionNodeInputVector" if vector else "ShaderNodeValue")
                if vector:
                    node.vector = value
                else:
                    node.outputs[0].default_value = value
                part.bundle_items.new("VECTOR" if vector else "FLOAT", key)
                tree.links.new(node.outputs[0], part.inputs[key])
            arm.bundle_items.new("BUNDLE", "R2")
            tree.links.new(part.outputs[0], arm.inputs["R2"])
            tree.links.new(arm.outputs[0], pick.inputs[i + 1])

    def build_rig_group(self):
        control = new_tree("trigger top control")
        floats = {"arch radius": None, "top bevel": "trigger top bevel", "height": "trigger height",
                  "button radius offset": "button radius offset", "button pressed height": "button pressed height",
                  "x offset": "x offset"}
        for name in floats:
            control.interface.new_socket(name, in_out='INPUT', socket_type='NodeSocketFloat')
        for name in ("button top", "face normal"):
            control.interface.new_socket(name, in_out='INPUT', socket_type='NodeSocketVector')
        control.interface.new_socket("part", in_out='INPUT', socket_type='NodeSocketString')
        tree = new_tree("R2 rig")
        for name in ("Bundle", "handles"):
            tree.interface.new_socket(name, in_out='INPUT', socket_type='NodeSocketBundle')
        gi = tree.nodes.new("NodeGroupInput")
        sep = {}
        for name, source, keys in (("values", "Bundle", dict.fromkeys(self.VALUES, "FLOAT")),
                                   ("handles", "handles", {"button top": "VECTOR", "face normal": "VECTOR",
                                                           "arch radius": "FLOAT"})):
            sep[name] = tree.nodes.new("NodeSeparateBundle")
            sep[name].bundle_items.clear()
            for key, kind in keys.items():
                sep[name].bundle_items.new(kind, key)
            tree.links.new(gi.outputs[source], sep[name].inputs[0])
        node = tree.nodes.new("GeometryNodeGroup")
        node.node_tree = control
        node.inputs["part"].default_value = "right_trigger"
        add = tree.nodes.new("ShaderNodeMath")
        tree.links.new(sep["values"].outputs["trigger radius"], add.inputs[0])
        tree.links.new(sep["handles"].outputs["arch radius"], add.inputs[1])
        tree.links.new(add.outputs[0], node.inputs["arch radius"])
        for name, key in floats.items():
            if key:
                tree.links.new(sep["values"].outputs[key], node.inputs[name])
        for name in ("button top", "face normal"):
            tree.links.new(sep["handles"].outputs[name], node.inputs[name])

    def expected(self, radius, normal):
        return self.rig.solve_press_angle((49.0, -31.0, 40.0), radius, 1.0, 11.0, 5.0, 1.29, 0.0, normal,
                                          (49.0, -5.0, 45.0))

    def test_each_variant_has_its_own(self):
        found = []
        for variant, radius, normal in zip(("GripV", "GripX", "GripD"), (32.0, 42.7, 42.7), self.NORMALS):
            set_global("variant", variant)
            angle = self.rig.press_angle("R2")
            self.assertAlmostEqual(angle, self.expected(radius, normal), places=3, msg=variant)
            found.append(round(angle, 2))
        self.assertEqual(len(set(found)), 3, found)

    def test_not_known(self):
        self.assertIsNone(self.rig.press_angle("R4"))        # no R4 rig group in this file
        set_global("board", "osumgp")                        # no switch on that board
        self.assertIsNone(self.rig.press_angle("R2"))


class RigWorkspacesTest(unittest.TestCase):
    """The rig workspaces ('GripV rig', 'GripD rig', 'GripX rig', one per rig scene): buttons to
    them and back, and the rig picked in Pose Mode when another object was left active."""

    @classmethod
    def setUpClass(cls):
        enable_addon()
        cls.rig = submodule("rig")

    @classmethod
    def tearDownClass(cls):
        clear_fixture()
        disable_addon()

    def setUp(self):
        clear_fixture()
        build_fixture()
        self.made = []

    def tearDown(self):
        for ob in self.made:
            bpy.data.objects.remove(ob)
        for name in ("GripV rig", "GripX rig"):
            if name in bpy.data.scenes:
                bpy.data.scenes.remove(bpy.data.scenes[name])

    def rig_scene(self, name):
        """A rig scene with a mesh (left active) and a case rig armature."""
        scene = bpy.data.scenes.new(name)
        arm = bpy.data.objects.new(f"{name} armature", bpy.data.armatures.new(f"{name} armature"))
        arm["rest_pose"] = "{}"
        mesh = bpy.data.objects.new(f"{name} mesh", bpy.data.meshes.new(f"{name} mesh"))
        for ob in (arm, mesh):
            scene.collection.objects.link(ob)
            self.made.append(ob)
        vl = scene.view_layers[0]
        vl.objects.active = mesh
        return scene, vl, arm, mesh

    @staticmethod
    def window(name, scene, vl, mode='POSE'):
        return SimpleNamespace(workspace=SimpleNamespace(name=name, object_mode=mode), scene=scene, view_layer=vl)

    def test_names(self):
        r = self.rig
        for name, is_rig in (("GripV rig", True), ("GripD rig", True), ("GripX rig", True),
                             ("GripV", False), ("GripX", False), ("source", False), ("Layout", False),
                             ("GripR1 rig", False)):
            with self.subTest(name=name):
                self.assertEqual(r.is_rig_workspace(name), is_rig)

    def test_pick_rig(self):
        r = self.rig
        scene, vl, arm, mesh = self.rig_scene("GripV rig")
        self.assertFalse(r.pick_rig(self.window("GripV rig", scene, vl, mode='OBJECT')))   # not a Pose workspace
        self.assertFalse(r.pick_rig(self.window("GripV", scene, vl)))                      # not a rig workspace
        self.assertEqual(vl.objects.active, mesh)
        self.assertTrue(r.pick_rig(self.window("GripV rig", scene, vl)))
        self.assertEqual(vl.objects.active, arm)
        self.assertEqual(arm.mode, 'POSE')
        self.assertTrue(arm.select_get(view_layer=vl))
        self.assertFalse(r.pick_rig(self.window("GripV rig", scene, vl)))                  # already picked

    def test_pick_rig_needs_grip_file_and_rig(self):
        r = self.rig
        scene, vl, arm, mesh = self.rig_scene("GripX rig")
        arm.hide_set(True, view_layer=vl)
        self.assertFalse(r.pick_rig(self.window("GripX rig", scene, vl)))             # hidden rig: leave it
        arm.hide_set(False, view_layer=vl)
        clear_fixture()
        self.assertFalse(r.pick_rig(self.window("GripX rig", scene, vl)))             # not Grip.blend
        self.assertEqual(vl.objects.active, mesh)

    def test_workspace_buttons(self):
        window = bpy.context.window_manager.windows[0] if bpy.context.window_manager.windows else None
        if window is None:
            self.skipTest("no window in this build")
        r = self.rig
        made = []
        try:
            for name in ("GripV", "GripV rig", "GripD rig", "GripX rig"):
                before = set(bpy.data.workspaces)
                with bpy.context.temp_override(window=window, workspace=window.workspace):
                    bpy.ops.workspace.duplicate()
                ws = (set(bpy.data.workspaces) - before).pop()
                ws.name = name
                made.append(ws)
            for name in ("GripX", "GripV rig", "source"):
                if name not in bpy.data.scenes:
                    bpy.data.scenes.new(name)

            def buttons(workspace, scene):
                log = []
                r.draw_workspace_buttons(FakeLayout(log), SimpleNamespace(
                    workspace=bpy.data.workspaces[workspace], scene=bpy.data.scenes[scene]))
                return [(e[3], e[4].workspace) for e in log if e[0] == "operator"]

            self.assertEqual(buttons("GripV", "GripX"), [("GripX rig", "GripX rig")])
            self.assertEqual(buttons("GripV", "GripV"), [("GripV rig", "GripV rig")])
            self.assertEqual(buttons("GripV rig", "GripV rig"), [("Back to GripV", "GripV")])
            self.assertEqual(buttons("GripX rig", "GripV rig"), [])          # no GripX workspace to go back to
            self.assertEqual(buttons("GripV", "source"), [])
            with bpy.context.temp_override(window=window):
                self.assertEqual(bpy.ops.grip.open_workspace(workspace="no such workspace"), {'CANCELLED'})
        finally:
            bpy.data.batch_remove(made)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=2)
