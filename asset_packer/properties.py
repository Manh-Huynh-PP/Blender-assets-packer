import bpy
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
