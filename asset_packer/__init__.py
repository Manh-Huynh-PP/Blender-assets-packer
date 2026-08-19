bl_info = {
    "name": "Asset Packer",
    "author": "Manh Huynh",
    "version": (1, 9, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > Asset Packer",
    "description": "Pack all external assets: linked blend libraries, images, sequences, simulations, camera backgrounds, HDRI environments, material textures, fonts, sounds",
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
