import bpy
from bpy.props import StringProperty, BoolProperty, EnumProperty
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

    include_libraries: BoolProperty(
        name="Include Linked Libraries",
        description="Copy and relink linked external .blend files (bpy.data.libraries)",
        default=True
    )

    include_fonts_sounds: BoolProperty(
        name="Include Fonts & Sounds",
        description="Copy and relink 3D text fonts and audio datablocks",
        default=True
    )

    scene_scope: EnumProperty(
        name="Scene Scope",
        description="Which scenes to scan for external assets",
        items=[
            ('ALL', "All Scenes (Entire File)", "Scan all data in the file (default behavior)", 'SCENE_DATA', 0),
            ('ACTIVE', "Active Scene Only", "Only scan assets used by the active scene", 'SCENE', 1),
            ('SELECTED', "Selected Scene", "Only scan assets used by a specific scene", 'RESTRICT_SELECT_OFF', 2),
        ],
        default='ALL'
    )

    target_scene_name: StringProperty(
        name="Target Scene",
        description="Name of the scene to pack (used when Scene Scope is 'Selected')",
        default=""
    )
