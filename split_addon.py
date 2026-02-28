import os

source_file = r"e:\BLENDER\ADDON\asset-packer\blender_asset_packer_addon.py"
target_dir = r"e:\BLENDER\ADDON\asset-packer\asset_packer"

if not os.path.exists(target_dir):
    os.makedirs(target_dir)

with open(source_file, 'r', encoding='utf-8') as f:
    lines = f.readlines()

# Write __init__.py
with open(os.path.join(target_dir, "__init__.py"), 'w', encoding='utf-8') as f:
    f.write('''bl_info = {
    "name": "Asset Packer",
    "author": "Manh Huynh",
    "version": (1, 6, 1),
    "blender": (2, 80, 0),
    "location": "View3D > Sidebar > Asset Packer",
    "description": "Pack all external assets: images, sequences, simulations, camera backgrounds, HDRI environments, material textures",
    "warning": "",
    "doc_url": "",
    "category": "Import-Export",
}

import bpy
from .properties import AssetPackerProperties
from .operators import (
    ASSETPACKER_OT_scan_assets,
    ASSETPACKER_OT_select_output_dir,
    ASSETPACKER_OT_install_packed_addons
)
from .ui import (
    ASSETPACKER_PT_main_panel,
    ASSETPACKER_PT_install_panel,
    ASSETPACKER_AddonPreferences
)

classes = (
    AssetPackerProperties,
    ASSETPACKER_OT_scan_assets,
    ASSETPACKER_OT_select_output_dir,
    ASSETPACKER_OT_install_packed_addons,
    ASSETPACKER_PT_main_panel,
    ASSETPACKER_PT_install_panel,
    ASSETPACKER_AddonPreferences,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.asset_packer_props = bpy.props.PointerProperty(type=AssetPackerProperties)

def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    if hasattr(bpy.types.Scene, 'asset_packer_props'):
        del bpy.types.Scene.asset_packer_props
''')

# Write properties.py
with open(os.path.join(target_dir, "properties.py"), 'w', encoding='utf-8') as f:
    f.write('''import bpy
from bpy.props import StringProperty, BoolProperty
from bpy.types import PropertyGroup

class AssetPackerProperties(PropertyGroup):
    output_dir: StringProperty(
        name="Output Directory",
        description="Directory to save packed assets",
        default="",
        subtype='DIR_PATH'
    )
    
    include_blend: BoolProperty(
        name="Include .blend File",
        description="Copy the current .blend file to output directory",
        default=True
    )
    
    auto_save: BoolProperty(
        name="Auto Save Before Pack",
        description="Automatically save the current file before packing",
        default=True
    )
    
    relink_assets: BoolProperty(
        name="Relink Assets",
        description="Update asset paths to use packed locations (relative paths)",
        default=True
    )

    include_addons: BoolProperty(
        name="Include Enabled Add-ons",
        description="Copy all currently enabled Blender add-ons into output/_addons (no relinking)",
        default=False
    )
''')

# Write utils.py
with open(os.path.join(target_dir, "utils.py"), 'w', encoding='utf-8') as f:
    f.writelines(["import bpy\n\n"] + lines[22:52])

# Write ui.py
with open(os.path.join(target_dir, "ui.py"), 'w', encoding='utf-8') as f:
    f.write("import bpy\nimport os\nfrom bpy.types import Panel, AddonPreferences\n\n")
    # ASSETPACKER_PT_main_panel lines 1348-1409
    f.writelines(lines[1348:1410])
    # ASSETPACKER_PT_install_panel lines 1410-1428
    f.writelines(lines[1410:1429])
    
    # Custom preferences
    f.write('''
class ASSETPACKER_AddonPreferences(AddonPreferences):
    bl_idname = __package__

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="Blender Asset Packer — What gets scanned & packed:", icon='INFO')
        col = box.column(align=True)
        col.label(text="• All external images (with sequences)")
        col.label(text="• Camera background images & videos")
        col.label(text="• Movie clips & video strips")
        col.label(text="• World environment (HDRI)")
        col.label(text="• Material node textures & videos")
        col.label(text="• Video Sequence Editor assets")
        col.label(text="• Compositor node assets")
        col.label(text="• Simulations & Caches (FLIP, Cloth, Particles, Geo Nodes, VDB)")
        col.label(text="• Other linked assets")
        col.label(text="• Enabled Blender add-ons (optional)")
        
        layout.separator()
        tip = layout.box()
        tip.label(text="Notes:", icon='DOT')
        tip.label(text="• Image sequences are detected by common numbering patterns")
        tip.label(text="• Caches are discovered automatically and copy their whole folder")
        tip.label(text="• Relinking updates paths to relative in the copied .blend file (if enabled)")
        tip.label(text="• Add-ons are copied into _addons/ and are not relinked")
''')

# Write operators.py
with open(os.path.join(target_dir, "operators.py"), 'w', encoding='utf-8') as f:
    f.write('''import bpy
import os
import json
import shutil
import glob
import re
import addon_utils
from pathlib import Path
from datetime import datetime
from bpy.props import StringProperty
from bpy.types import Operator

from .utils import get_vse_sequences, get_compositor_tree

''')
    f.writelines(lines[84:1347])

print("Addon successfully split into module structure!")
