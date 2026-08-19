import bpy
import os
from bpy.types import Panel, AddonPreferences

class ASSETPACKER_PT_main_panel(Panel):
    """Main Asset Packer Panel"""
    bl_label = "Asset Packer"
    bl_idname = "ASSETPACKER_PT_main_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Asset Packer"
    
    def draw(self, context):
        layout = self.layout
        props = context.scene.asset_packer_props
        
        # Header
        row = layout.row()
        row.label(text="🔹 Blender Asset Packer", icon='PACKAGE')
        
        layout.separator()
        
        # Output Directory
        box = layout.box()
        box.label(text="Output Settings:", icon='FOLDER_REDIRECT')
        
        # Output directory selection
        col = box.column()
        if props.output_dir:
            col.prop(props, "output_dir", text="Output")
        else:
            col.label(text="No output directory selected", icon='ERROR')
        
        # Single button to select directory
        row = box.row()
        row.scale_y = 1.2
        row.operator("assetpacker.select_output_dir", text="📁 Select Output Directory", icon='FILEBROWSER')
        
        box.separator()
        box.prop(props, "include_blend")
        box.prop(props, "auto_save")
        box.prop(props, "relink_assets")
        box.prop(props, "include_libraries")
        box.prop(props, "include_fonts_sounds")
        box.prop(props, "include_addons")
        
        # Scene Scope
        layout.separator()
        scope_box = layout.box()
        scope_box.label(text="Scene Scope:", icon='SCENE_DATA')
        scope_box.prop(props, "scene_scope", text="")
        if props.scene_scope == 'SELECTED':
            scope_box.prop_search(props, "target_scene_name", bpy.data, "scenes", text="Scene")
        
        
        # Main action button
        if not props.output_dir:
            layout.label(text="⚠️ Select output directory first", icon='ERROR')
        
        row = layout.row()
        row.scale_y = 2.0
        row.enabled = bool(props.output_dir)
        row.operator("assetpacker.scan_assets", text="🚀 Scan & Pack Assets", icon='EXPORT')
        
        # Current file info
        layout.separator()
        info_box = layout.box()
        info_box.label(text="Current File:", icon='FILE_BLEND')
        blend_path = bpy.data.filepath
        if blend_path:
            info_box.label(text=os.path.basename(blend_path))
            if bpy.data.is_dirty:
                info_box.label(text="⚠️ Unsaved changes", icon='ERROR')
        else:
            info_box.label(text="⚠️ File not saved", icon='ERROR')

class ASSETPACKER_PT_install_panel(Panel):
    """Installer Panel for packed add-ons"""
    bl_label = "Asset Packer: Add-on Installer"
    bl_idname = "ASSETPACKER_PT_install_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Asset Packer"

    def draw(self, context):
        layout = self.layout

        box = layout.box()
        box.label(text="Install Packed Add-ons", icon='PREFERENCES')
        box.label(text="Pick the folder that contains _addons/", icon='FILE_FOLDER')
        row = box.row()
        row.scale_y = 1.3
        # This will open a folder picker and run independently from the main panel
        row.operator("assetpacker.install_packed_addons", text="Install from folder...", icon='IMPORT')

class ASSETPACKER_AddonPreferences(AddonPreferences):
    bl_idname = __package__

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="Blender Asset Packer — What gets scanned & packed:", icon='INFO')
        col = box.column(align=True)
        col.label(text="• Linked Libraries (external .blend files & overrides)")
        col.label(text="• All external images, UDIM tiles & sequences")
        col.label(text="• Camera background images & videos")
        col.label(text="• Movie clips & video strips")
        col.label(text="• World environment (HDRI)")
        col.label(text="• Material & Shader/Geometry node group textures")
        col.label(text="• Video Sequence Editor assets")
        col.label(text="• Compositor node assets")
        col.label(text="• Simulations & Caches (FLIP, Cloth, Particles, Geo Nodes, VDB)")
        col.label(text="• 3D Text Fonts (.ttf, .otf) & Sounds/Audio")
        col.label(text="• Light IES photometric profiles")
        col.label(text="• Enabled Blender add-ons (optional)")
        
        layout.separator()
        tip = layout.box()
        tip.label(text="Notes:", icon='DOT')
        tip.label(text="• Linked .blend files are copied and their Library datablocks are relinked to relative paths")
        tip.label(text="• Image sequences & UDIMs are detected automatically")
        tip.label(text="• Caches are discovered automatically and copy their whole folder")
        tip.label(text="• Relinking updates paths to relative in the copied .blend file (if enabled)")
        tip.label(text="• Add-ons are copied into _addons/ and are not relinked")
