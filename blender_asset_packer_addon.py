bl_info = {
    "name": "Asset Packer",
    "author": "Manh Huynh",
    "version": (1, 9, 0),
    "blender": (2, 80, 0),
    "location": "View3D > Sidebar > Asset Packer",
    "description": "Pack all external assets: linked blend libraries, images, sequences, simulations, camera backgrounds, HDRI environments, material textures, fonts, sounds",
    "warning": "",
    "doc_url": "",
    "category": "Import-Export",
}

import bpy
import os
import json
import shutil
import glob
import re
import addon_utils
from pathlib import Path
from datetime import datetime
from bpy.props import StringProperty, BoolProperty, EnumProperty
from bpy.types import Panel, Operator, PropertyGroup, AddonPreferences

# ==============================================================================
# UTILITY HELPERS
# ==============================================================================

# Compatibility helpers for Blender compositor access (Blender 5.0 changes)
def get_compositor_tree():
    try:
        scene = bpy.context.scene
        if not scene:
            return None
        # Compositor nodes are available only when use_nodes is enabled
        use_nodes = getattr(scene, 'use_nodes', False)
        node_tree = getattr(scene, 'node_tree', None)
        if use_nodes and node_tree:
            return node_tree
        return None
    except Exception:
        return None

# Compatibility helper for VSE sequences across Blender versions
def get_vse_sequences(scene):
    try:
        if not scene:
            return []
        seq_ed = getattr(scene, 'sequence_editor', None)
        if not seq_ed:
            return []
        # Newer versions may not have sequences_all; fall back to sequences
        if hasattr(seq_ed, 'sequences_all') and getattr(seq_ed, 'sequences_all') is not None:
            return seq_ed.sequences_all
        return getattr(seq_ed, 'sequences', [])
    except Exception:
        return []



# ==============================================================================
# PROPERTIES
# ==============================================================================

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

# ==============================================================================
# OPERATORS
# ==============================================================================


class ASSETPACKER_OT_scan_assets(Operator):
    """Scan and pack all external assets"""
    bl_idname = "assetpacker.scan_assets"
    bl_label = "Scan & Pack Assets"
    bl_options = {'REGISTER', 'UNDO'}
    # Extension constants for cleaner checks
    IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.tif', '.tiff', '.tga', '.exr', '.dpx', '.cin', '.hdr', '.bmp'}
    VIDEO_EXTS = {'.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v', '.flv', '.wmv'}

    # Sequence detection patterns: (regex, pattern_type)
    # Ordered from most specific to least specific.
    # Supports both end-frame (name_0001.exr) and middle-frame (name_0001_depth.exr, Tennis00000_depth.exr).
    SEQ_PATTERNS = [
        # 1. End frame with dot: prefix.NNNN.ext (4+ digits)
        (r'^(.*\.)(\d{4,})(\.[^.]+)$', 'dot'),
        # 2. End frame with dot: prefix.NNN.ext (3 digits)
        (r'^(.*\.)(\d{3})(\.[^.]+)$', 'dot'),
        # 3. End frame with delimiter: prefix_NNNN.ext or prefix-NNNN.ext
        (r'^(.*[_-])(\d{3,})(\.[^.]+)$', 'delim'),
        # 4. Middle frame with delimiter: prefix_NNNNN_suffix.ext or prefix.NNNNN.suffix.ext (e.g. Man running_00000_depth.exr)
        (r'^(.*[_\.-])(\d{3,})([_\.-][^/\\]+\.[^.]+)$', 'middle_delim'),
        # 5. Middle frame without delimiter before digits: prefixNNNNN_suffix.ext (e.g. Tennis00000_depth.exr)
        (r'^(.*?)(\d{3,})([_\.-][^/\\]+\.[^.]+)$', 'middle_suffix'),
        # 6. End frame bare: prefixNNNN.ext
        (r'^(.*?)(\d{3,})(\.[^.]+)$', 'bare'),
    ]

    def detect_image_sequence(self, filepath):
        """Detect if a file is part of an image sequence and return all files in sequence.
        
        Supports standard sequences (e.g. file.0001.png, file_0001.exr) as well as
        middle-frame sequences (e.g. Man running_00000_depth.exr, Tennis00000_depth.exr).
        
        Returns a list of absolute paths. If the file is not part of a sequence,
        returns an empty list (caller decides how to handle the single file).
        If the source file doesn't exist on disk, also returns empty list.
        """
        if not os.path.exists(filepath):
            return []
            
        dir_path = os.path.dirname(filepath)
        filename = os.path.basename(filepath)
        escaped_dir = glob.escape(dir_path)
        
        for pattern, ptype in self.SEQ_PATTERNS:
            match = re.match(pattern, filename)
            if not match:
                continue

            prefix = match.group(1)
            suffix = match.group(3)
            
            # Build glob search pattern
            esc_prefix = glob.escape(prefix)
            esc_suffix = glob.escape(suffix)
            search_glob = f"{esc_prefix}*{esc_suffix}"
            
            search_path = os.path.join(escaped_dir, search_glob)
            potential_files = glob.glob(search_path)
            
            # Filter: only keep files whose basenames match the EXACT same regex pattern
            sequence_files = [
                pf for pf in potential_files
                if re.match(pattern, os.path.basename(pf))
            ]
            
            if len(sequence_files) > 1:
                return sorted(sequence_files)
        
        # No sequence detected
        return []
    
    def relink_assets_to_packed_file(self, blend_file_path, asset_mapping, original_blend_dir):
        """Relink all assets using strictly absolute mapping logic instead of find_missing_files"""
        blend_dir = os.path.dirname(blend_file_path)
        
        print(f"DEBUG: Relinking assets in {blend_file_path}")
        print(f"DEBUG: Blend directory: {blend_dir}")
        print(f"DEBUG: Original blend directory for resolution: {original_blend_dir}")
        
        try:
            # Count how many assets are now properly linked
            relink_count = 0
            missing_count = 0
            
            def _get_original_abs(filepath, library=None):
                # We want to resolve the `//` in the original blend file's context,
                # or relative to the library .blend file if this datablock comes from a linked library.
                if not filepath:
                    return ""
                try:
                    if library and getattr(library, 'filepath', None):
                        return os.path.abspath(bpy.path.abspath(filepath, library=library))
                    return os.path.abspath(bpy.path.abspath(filepath, start=original_blend_dir))
                except Exception:
                    if filepath.startswith("//"):
                        clean_rel = filepath[2:].lstrip("/\\")
                        base_dir = original_blend_dir
                        if library and getattr(library, 'filepath', None):
                            try:
                                base_dir = os.path.dirname(os.path.abspath(bpy.path.abspath(library.filepath, start=original_blend_dir)))
                            except Exception:
                                pass
                        return os.path.abspath(os.path.join(base_dir, clean_rel))
                    return os.path.abspath(filepath)
            
            # Helper: resolve new packed path for an original absolute path
            def _resolve_new_path(old_abs_path: str):
                # Normalize for case-insensitive lookup on Windows, and remove trailing slashes
                old_abs_nc = os.path.normcase(os.path.normpath(old_abs_path))
                # Exact match first
                if old_abs_nc in asset_mapping:
                    cand = asset_mapping[old_abs_nc]
                    return cand if os.path.exists(cand) else None
                
                # Check if it was mapped as part of a directory copy
                for old_src, new_dst in asset_mapping.items():
                    if os.path.isdir(new_dst) and old_abs_nc.startswith(old_src + os.sep):
                        rel_inside = os.path.relpath(old_abs_nc, old_src)
                        cand = os.path.join(new_dst, rel_inside)
                        return cand if os.path.exists(cand) else None
                
                # Fallback: match by original source basename in mapping keys
                target_base = os.path.basename(old_abs_nc)
                candidates = [(old_src, new_dst) for old_src, new_dst in asset_mapping.items()
                              if os.path.basename(old_src) == target_base and os.path.exists(new_dst)]
                if not candidates:
                    return None
                if len(candidates) == 1:
                    return candidates[0][1]
                
                # Disambiguate: prefer the candidate whose source path shares the longest common
                # suffix of path components with old_abs_path (closest directory structure match)
                def score(src_path: str) -> int:
                    a = Path(src_path).parts[::-1]
                    b = Path(old_abs_nc).parts[::-1]
                    s = 0
                    for i in range(min(len(a), len(b))):
                        if a[i].lower() == b[i].lower():
                            s += 1
                        else:
                            break
                    return s
                best = max(candidates, key=lambda pair: score(pair[0]))
                try:
                    print(f"DEBUG: Disambiguated same-name mapping for '{target_base}':\n  old='{old_abs_nc}'\n  chosen_src='{best[0]}'\n  new='{best[1]}'")
                except Exception:
                    pass
                return best[1]
            
            # Check images
            for img in bpy.data.images:
                if not img.packed_file and img.filepath:
                    old_abs = _get_original_abs(img.filepath, library=getattr(img, 'library', None))
                    new_mapped = _resolve_new_path(old_abs)
                    if new_mapped:
                        try:
                            rel_path = os.path.relpath(new_mapped, blend_dir)
                            img.filepath = "//" + rel_path.replace("\\", "/")
                            relink_count += 1
                            print(f"MANUAL RELINK: {img.name} → {img.filepath}")
                        except Exception as e:
                            print(f"MANUAL RELINK ERROR: {e}")
                    else:
                        missing_count += 1
                        print(f"RELINK MISSING: {img.name} → {img.filepath}")
            
            # Check movie clips
            for clip in getattr(bpy.data, 'movieclips', []):
                if clip.filepath:
                    old_abs = _get_original_abs(clip.filepath, library=getattr(clip, 'library', None))
                    new_mapped = _resolve_new_path(old_abs)
                    if new_mapped:
                        try:
                            rel_path = os.path.relpath(new_mapped, blend_dir)
                            clip.filepath = "//" + rel_path.replace("\\", "/")
                            relink_count += 1
                            print(f"MANUAL RELINK CLIP: {clip.name} → {clip.filepath}")
                        except Exception as e:
                            print(f"MANUAL RELINK CLIP ERROR: {e}")
                    else:
                        missing_count += 1
                        print(f"RELINK CLIP MISSING: {clip.name} → {clip.filepath}")
            
            # Check camera background images and videos
            for camera in bpy.data.cameras:
                cam_lib = getattr(camera, 'library', None)
                if hasattr(camera, 'background_images'):
                    for bg_img in camera.background_images:
                        if bg_img.image and not bg_img.image.packed_file and bg_img.image.filepath:
                            img_lib = getattr(bg_img.image, 'library', cam_lib)
                            old_abs = _get_original_abs(bg_img.image.filepath, library=img_lib)
                            new_mapped = _resolve_new_path(old_abs)
                            if new_mapped:
                                try:
                                    rel_path = os.path.relpath(new_mapped, blend_dir)
                                    bg_img.image.filepath = "//" + rel_path.replace("\\", "/")
                                    relink_count += 1
                                    print(f"MANUAL RELINK CAMERA BG: {bg_img.image.name} → {bg_img.image.filepath}")
                                except Exception as e:
                                    print(f"MANUAL RELINK CAMERA BG ERROR: {e}")
                            else:
                                missing_count += 1
                                print(f"RELINK CAMERA BG MISSING: {bg_img.image.name} → {bg_img.image.filepath}")
                
                # Check for camera background clips/videos (newer Blender versions)
                if hasattr(camera, 'background_clips'):
                    for bg_clip in camera.background_clips:
                        if bg_clip.clip and bg_clip.clip.filepath:
                            clip_lib = getattr(bg_clip.clip, 'library', cam_lib)
                            old_abs = _get_original_abs(bg_clip.clip.filepath, library=clip_lib)
                            new_mapped = _resolve_new_path(old_abs)
                            if new_mapped:
                                try:
                                    rel_path = os.path.relpath(new_mapped, blend_dir)
                                    bg_clip.clip.filepath = "//" + rel_path.replace("\\", "/")
                                    relink_count += 1
                                    print(f"MANUAL RELINK CAMERA CLIP: {bg_clip.clip.name} → {bg_clip.clip.filepath}")
                                except Exception as e:
                                    print(f"MANUAL RELINK CAMERA CLIP ERROR: {e}")
                            else:
                                missing_count += 1
                                print(f"RELINK CAMERA CLIP MISSING: {bg_clip.clip.name} → {bg_clip.clip.filepath}")
            
            # Check world environment textures
            for world in bpy.data.worlds:
                world_lib = getattr(world, 'library', None)
                if world.node_tree:
                    for node in world.node_tree.nodes:
                        if node.type == 'TEX_ENVIRONMENT' and hasattr(node, 'image'):
                            if node.image and not node.image.packed_file and node.image.filepath:
                                img_lib = getattr(node.image, 'library', world_lib)
                                old_abs = _get_original_abs(node.image.filepath, library=img_lib)
                                new_mapped = _resolve_new_path(old_abs)
                                if new_mapped:
                                    try:
                                        rel_path = os.path.relpath(new_mapped, blend_dir)
                                        node.image.filepath = "//" + rel_path.replace("\\", "/")
                                        relink_count += 1
                                        print(f"MANUAL RELINK WORLD ENV: {node.image.name} → {node.image.filepath}")
                                    except Exception as e:
                                        print(f"MANUAL RELINK WORLD ENV ERROR: {e}")
                                else:
                                    missing_count += 1
                                    print(f"RELINK WORLD ENV MISSING: {node.image.name} → {node.image.filepath}")
            
            # Check material texture nodes
            for material in bpy.data.materials:
                mat_lib = getattr(material, 'library', None)
                if material.node_tree:
                    for node in material.node_tree.nodes:
                        if node.type == 'TEX_IMAGE' and hasattr(node, 'image'):
                            if node.image and not node.image.packed_file and node.image.filepath:
                                img_lib = getattr(node.image, 'library', mat_lib)
                                old_abs = _get_original_abs(node.image.filepath, library=img_lib)
                                new_mapped = _resolve_new_path(old_abs)
                                if new_mapped:
                                    try:
                                        rel_path = os.path.relpath(new_mapped, blend_dir)
                                        node.image.filepath = "//" + rel_path.replace("\\", "/")
                                        relink_count += 1
                                        print(f"MANUAL RELINK MATERIAL TEX: {node.image.name} → {node.image.filepath}")
                                    except Exception as e:
                                        print(f"MANUAL RELINK MATERIAL TEX ERROR: {e}")
                                else:
                                    missing_count += 1
                                    print(f"RELINK MATERIAL TEX MISSING: {node.image.name} → {node.image.filepath}")
                        
                        # Check for movie texture nodes (newer Blender versions)
                        elif node.type == 'TEX_MOVIE' and hasattr(node, 'movie'):
                            if node.movie and node.movie.filepath:
                                movie_lib = getattr(node.movie, 'library', mat_lib)
                                old_abs = _get_original_abs(node.movie.filepath, library=movie_lib)
                                new_mapped = _resolve_new_path(old_abs)
                                if new_mapped:
                                    try:
                                        rel_path = os.path.relpath(new_mapped, blend_dir)
                                        node.movie.filepath = "//" + rel_path.replace("\\", "/")
                                        relink_count += 1
                                        print(f"MANUAL RELINK MATERIAL MOVIE: {node.movie.name} → {node.movie.filepath}")
                                    except Exception as e:
                                        print(f"MANUAL RELINK MATERIAL MOVIE ERROR: {e}")
                                else:
                                    missing_count += 1
                                    print(f"RELINK MATERIAL MOVIE MISSING: {node.movie.name} → {node.movie.filepath}")
            
            # Check Video Sequence Editor strips (safe across versions)
            vse_strips = get_vse_sequences(bpy.context.scene)
            if vse_strips:
                for strip in vse_strips:
                    if hasattr(strip, 'filepath') and strip.filepath:
                        old_abs = _get_original_abs(strip.filepath)
                        new_mapped = _resolve_new_path(old_abs)
                        if new_mapped:
                            try:
                                rel_path = os.path.relpath(new_mapped, blend_dir)
                                strip.filepath = "//" + rel_path.replace("\\", "/")
                                relink_count += 1
                                print(f"MANUAL RELINK VSE: {strip.name} → {strip.filepath}")
                            except Exception as e:
                                print(f"MANUAL RELINK VSE ERROR: {e}")
                        else:
                            missing_count += 1
                            print(f"RELINK VSE MISSING: {strip.name} → {strip.filepath}")
                    
                    # Check for image strips with directory (image sequences)
                    elif hasattr(strip, 'directory') and strip.directory:
                        old_abs = _get_original_abs(strip.directory)
                        new_mapped = _resolve_new_path(old_abs)
                        
                        # Note: Because _resolve_new_path targets single files exactly, directory tracking might map differently
                        # If resolving directly works (e.g., mapped explicitly as a directory folder cache):
                        if new_mapped:
                            pass
                        else:
                            # Try to match the parent directory of an element in the sequence
                            for old_mapped, dest_mapped in asset_mapping.items():
                                new_dir = os.path.dirname(dest_mapped)
                                if (old_abs == os.path.dirname(old_mapped) and os.path.exists(new_dir)):
                                    new_mapped = new_dir
                                    break
                                    
                        if new_mapped:
                            try:
                                rel_path = os.path.relpath(new_mapped, blend_dir)
                                strip.directory = "//" + rel_path.replace("\\", "/") + "/"
                                relink_count += 1
                                print(f"MANUAL RELINK VSE DIR: {strip.name} → {strip.directory}")
                            except Exception as e:
                                print(f"MANUAL RELINK VSE DIR ERROR: {e}")
                        else:
                            missing_count += 1
                            print(f"RELINK VSE DIR MISSING: {strip.name} → {strip.directory}")
            
            # Check Compositor nodes (safe for Blender 5.0)
            comp_tree = get_compositor_tree()
            if comp_tree:
                for node in comp_tree.nodes:
                    if node.type == 'IMAGE' and hasattr(node, 'image'):
                        if node.image and not node.image.packed_file and node.image.filepath:
                            old_abs = _get_original_abs(node.image.filepath, library=getattr(node.image, 'library', None))
                            new_mapped = _resolve_new_path(old_abs)
                            if new_mapped:
                                try:
                                    rel_path = os.path.relpath(new_mapped, blend_dir)
                                    node.image.filepath = "//" + rel_path.replace("\\", "/")
                                    relink_count += 1
                                    print(f"MANUAL RELINK COMP IMAGE: {node.image.name} → {node.image.filepath}")
                                except Exception as e:
                                    print(f"MANUAL RELINK COMP IMAGE ERROR: {e}")
                            else:
                                missing_count += 1
                                print(f"RELINK COMP IMAGE MISSING: {node.image.name} → {node.image.filepath}")
                    
                    elif node.type == 'MOVIE_CLIP' and hasattr(node, 'clip'):
                        if node.clip and node.clip.filepath:
                            old_abs = _get_original_abs(node.clip.filepath, library=getattr(node.clip, 'library', None))
                            new_mapped = _resolve_new_path(old_abs)
                            if new_mapped:
                                try:
                                    rel_path = os.path.relpath(new_mapped, blend_dir)
                                    node.clip.filepath = "//" + rel_path.replace("\\", "/")
                                    relink_count += 1
                                    print(f"MANUAL RELINK COMP CLIP: {node.clip.name} → {node.clip.filepath}")
                                except Exception as e:
                                    print(f"MANUAL RELINK COMP CLIP ERROR: {e}")
                            else:
                                missing_count += 1
                                print(f"RELINK COMP CLIP MISSING: {node.clip.name} → {node.clip.filepath}")
            
            # Check Volumes
            for volume in getattr(bpy.data, 'volumes', []):
                if volume.filepath:
                    old_abs = _get_original_abs(volume.filepath, library=getattr(volume, 'library', None))
                    new_mapped = _resolve_new_path(old_abs)
                    if new_mapped:
                        try:
                            rel_path = os.path.relpath(new_mapped, blend_dir)
                            volume.filepath = "//" + rel_path.replace("\\", "/")
                            relink_count += 1
                            print(f"MANUAL RELINK VOLUME: {volume.name} → {volume.filepath}")
                        except Exception as e:
                            print(f"MANUAL RELINK VOLUME ERROR: {e}")
                    else:
                        missing_count += 1
                        print(f"RELINK VOLUME MISSING: {volume.name} → {volume.filepath}")

            # Check Cache Files (Alembic)
            for cache_file in getattr(bpy.data, 'cache_files', []):
                if cache_file.filepath:
                    old_abs = _get_original_abs(cache_file.filepath, library=getattr(cache_file, 'library', None))
                    new_mapped = _resolve_new_path(old_abs)
                    if new_mapped:
                        try:
                            rel_path = os.path.relpath(new_mapped, blend_dir)
                            cache_file.filepath = "//" + rel_path.replace("\\", "/")
                            relink_count += 1
                            print(f"MANUAL RELINK CACHE FILE: {cache_file.name} → {cache_file.filepath}")
                        except Exception as e:
                            print(f"MANUAL RELINK CACHE FILE ERROR: {e}")
                    else:
                        missing_count += 1
                        print(f"RELINK CACHE FILE MISSING: {cache_file.name} → {cache_file.filepath}")

            # Relink Physics / Point Caches
            def _relink_point_cache(pt_cache, library=None):
                nonlocal relink_count, missing_count
                if getattr(pt_cache, 'use_external', False) and getattr(pt_cache, 'filepath', ""):
                    old_abs = _get_original_abs(pt_cache.filepath, library=library)
                    new_mapped = _resolve_new_path(old_abs)
                    if new_mapped:
                        try:
                            rel_path = os.path.relpath(new_mapped, blend_dir)
                            pt_cache.filepath = "//" + rel_path.replace("\\", "/")
                            relink_count += 1
                            print(f"MANUAL RELINK POINT CACHE: {pt_cache.name} → {pt_cache.filepath}")
                        except Exception as e:
                            print(f"MANUAL RELINK POINT CACHE ERROR: {e}")
                    else:
                        missing_count += 1
                        print(f"RELINK POINT CACHE MISSING: {pt_cache.name} → {pt_cache.filepath}")

            def _relink_directory(obj_or_mod, attr_name, library=None):
                nonlocal relink_count, missing_count
                if hasattr(obj_or_mod, attr_name):
                    dir_path = getattr(obj_or_mod, attr_name, "")
                    if dir_path:
                        old_abs = _get_original_abs(dir_path, library=library)
                        new_mapped = _resolve_new_path(old_abs)
                        if new_mapped:
                            try:
                                rel_path = os.path.relpath(new_mapped, blend_dir)
                                setattr(obj_or_mod, attr_name, "//" + rel_path.replace("\\", "/") + "/")
                                relink_count += 1
                                print(f"MANUAL RELINK DIR: {getattr(obj_or_mod, 'name', 'unnamed')} ({attr_name}) → {getattr(obj_or_mod, attr_name)}")
                            except Exception as e:
                                print(f"MANUAL RELINK DIR ERROR: {e}")
                        else:
                            missing_count += 1
                            print(f"RELINK DIR MISSING: {getattr(obj_or_mod, 'name', 'unnamed')} ({attr_name})")

            # Check Linked Libraries (external .blend files)
            for lib in getattr(bpy.data, 'libraries', []):
                if lib.filepath:
                    old_abs = _get_original_abs(lib.filepath, library=getattr(lib, 'library', None))
                    new_mapped = _resolve_new_path(old_abs)
                    if new_mapped:
                        try:
                            rel_path = os.path.relpath(new_mapped, blend_dir)
                            lib.filepath = "//" + rel_path.replace("\\", "/")
                            relink_count += 1
                            print(f"MANUAL RELINK LIBRARY: {lib.name} → {lib.filepath}")
                        except Exception as e:
                            print(f"MANUAL RELINK LIBRARY ERROR: {e}")
                    else:
                        missing_count += 1
                        print(f"RELINK LIBRARY MISSING: {lib.name} → {lib.filepath}")

            # Check 3D Fonts
            for font in getattr(bpy.data, 'fonts', []):
                if not getattr(font, 'packed_file', None) and font.filepath and font.filepath != "<builtin>":
                    old_abs = _get_original_abs(font.filepath, library=getattr(font, 'library', None))
                    new_mapped = _resolve_new_path(old_abs)
                    if new_mapped:
                        try:
                            rel_path = os.path.relpath(new_mapped, blend_dir)
                            font.filepath = "//" + rel_path.replace("\\", "/")
                            relink_count += 1
                            print(f"MANUAL RELINK FONT: {font.name} → {font.filepath}")
                        except Exception as e:
                            print(f"MANUAL RELINK FONT ERROR: {e}")
                    else:
                        missing_count += 1
                        print(f"RELINK FONT MISSING: {font.name} → {font.filepath}")

            # Check Sound / Audio datablocks
            for sound in getattr(bpy.data, 'sounds', []):
                if not getattr(sound, 'packed_file', None) and sound.filepath:
                    old_abs = _get_original_abs(sound.filepath, library=getattr(sound, 'library', None))
                    new_mapped = _resolve_new_path(old_abs)
                    if new_mapped:
                        try:
                            rel_path = os.path.relpath(new_mapped, blend_dir)
                            sound.filepath = "//" + rel_path.replace("\\", "/")
                            relink_count += 1
                            print(f"MANUAL RELINK SOUND: {sound.name} → {sound.filepath}")
                        except Exception as e:
                            print(f"MANUAL RELINK SOUND ERROR: {e}")
                    else:
                        missing_count += 1
                        print(f"RELINK SOUND MISSING: {sound.name} → {sound.filepath}")

            # Check Standalone / Nested Node Groups (Geometry nodes, shader node groups)
            for ng in getattr(bpy.data, 'node_groups', []):
                ng_lib = getattr(ng, 'library', None)
                if getattr(ng, 'nodes', None):
                    for node in ng.nodes:
                        if node.type == 'TEX_IMAGE' and hasattr(node, 'image') and node.image:
                            if not node.image.packed_file and node.image.filepath:
                                img_lib = getattr(node.image, 'library', ng_lib)
                                old_abs = _get_original_abs(node.image.filepath, library=img_lib)
                                new_mapped = _resolve_new_path(old_abs)
                                if new_mapped:
                                    try:
                                        rel_path = os.path.relpath(new_mapped, blend_dir)
                                        node.image.filepath = "//" + rel_path.replace("\\", "/")
                                        relink_count += 1
                                        print(f"MANUAL RELINK NODE GROUP IMAGE: {node.image.name} in {ng.name} → {node.image.filepath}")
                                    except Exception as e:
                                        print(f"MANUAL RELINK NODE GROUP IMAGE ERROR: {e}")
                                else:
                                    missing_count += 1
                                    print(f"RELINK NODE GROUP IMAGE MISSING: {node.image.name} in {ng.name}")
                        elif node.type == 'TEX_ENVIRONMENT' and hasattr(node, 'image') and node.image:
                            if not node.image.packed_file and node.image.filepath:
                                img_lib = getattr(node.image, 'library', ng_lib)
                                old_abs = _get_original_abs(node.image.filepath, library=img_lib)
                                new_mapped = _resolve_new_path(old_abs)
                                if new_mapped:
                                    try:
                                        rel_path = os.path.relpath(new_mapped, blend_dir)
                                        node.image.filepath = "//" + rel_path.replace("\\", "/")
                                        relink_count += 1
                                        print(f"MANUAL RELINK NODE GROUP ENV: {node.image.name} in {ng.name} → {node.image.filepath}")
                                    except Exception as e:
                                        print(f"MANUAL RELINK NODE GROUP ENV ERROR: {e}")
                                else:
                                    missing_count += 1
                                    print(f"RELINK NODE GROUP ENV MISSING: {node.image.name} in {ng.name}")

            # Check Light IES / Textures
            for light in getattr(bpy.data, 'lights', []):
                light_lib = getattr(light, 'library', None)
                if getattr(light, 'node_tree', None):
                    for node in light.node_tree.nodes:
                        if node.type == 'TEX_IES' and hasattr(node, 'filepath') and node.filepath:
                            old_abs = _get_original_abs(node.filepath, library=light_lib)
                            new_mapped = _resolve_new_path(old_abs)
                            if new_mapped:
                                try:
                                    rel_path = os.path.relpath(new_mapped, blend_dir)
                                    node.filepath = "//" + rel_path.replace("\\", "/")
                                    relink_count += 1
                                    print(f"MANUAL RELINK IES: {node.name} → {node.filepath}")
                                except Exception as e:
                                    print(f"MANUAL RELINK IES ERROR: {e}")
                            else:
                                missing_count += 1
                                print(f"RELINK IES MISSING: {node.name} → {node.filepath}")
                        elif node.type == 'TEX_IMAGE' and hasattr(node, 'image') and node.image:
                            if not node.image.packed_file and node.image.filepath:
                                img_lib = getattr(node.image, 'library', light_lib)
                                old_abs = _get_original_abs(node.image.filepath, library=img_lib)
                                new_mapped = _resolve_new_path(old_abs)
                                if new_mapped:
                                    try:
                                        rel_path = os.path.relpath(new_mapped, blend_dir)
                                        node.image.filepath = "//" + rel_path.replace("\\", "/")
                                        relink_count += 1
                                    except Exception as e:
                                        print(f"MANUAL RELINK LIGHT IMAGE ERROR: {e}")

            for obj in bpy.data.objects:
                obj_lib = getattr(obj, 'library', None)
                for mod in obj.modifiers:
                    if mod.type == 'FLUID':
                        if hasattr(mod, 'domain_settings') and mod.domain_settings:
                            ds = mod.domain_settings
                            _relink_directory(ds, 'cache_directory', library=obj_lib)
                            _relink_directory(ds, 'noise_cache_directory', library=obj_lib)
                            _relink_directory(ds, 'mesh_cache_directory', library=obj_lib)
                            _relink_directory(ds, 'particles_cache_directory', library=obj_lib)
                    elif mod.type == 'NODES':
                        _relink_directory(mod, 'bake_directory', library=obj_lib)
                    elif mod.type == 'CLOTH':
                        if hasattr(mod, 'point_cache') and mod.point_cache:
                            _relink_point_cache(mod.point_cache, library=obj_lib)
                    elif mod.type == 'SOFT_BODY':
                        if hasattr(mod, 'point_cache') and mod.point_cache:
                            _relink_point_cache(mod.point_cache, library=obj_lib)
                    elif mod.type == 'DYNAMIC_PAINT':
                        if hasattr(mod, 'canvas_settings') and mod.canvas_settings:
                            for surface in mod.canvas_settings.canvas_surfaces:
                                if hasattr(surface, 'point_cache') and surface.point_cache:
                                    _relink_point_cache(surface.point_cache, library=obj_lib)
                for psys in obj.particle_systems:
                    if hasattr(psys, 'point_cache') and psys.point_cache:
                        _relink_point_cache(psys.point_cache, library=obj_lib)
            
            for scene in bpy.data.scenes:
                if hasattr(scene, 'rigidbody_world') and scene.rigidbody_world:
                    if hasattr(scene.rigidbody_world, 'point_cache') and scene.rigidbody_world.point_cache:
                        _relink_point_cache(scene.rigidbody_world.point_cache)

            print(f"DEBUG: Total relinked: {relink_count}, Missing: {missing_count}")
            print(f"DEBUG: Breakdown - Images, Libraries, Fonts, Sounds, Point Caches, Node Groups")
            return relink_count
            
        except Exception as e:
            print(f"RELINK ERROR: {e}")
            return 0
    
    def _collect_images_from_node_tree(self, node_tree, collected_images):
        """Recursively collect Image datablocks from a node tree."""
        if not node_tree:
            return
        for node in node_tree.nodes:
            if node.type in ('TEX_IMAGE', 'TEX_ENVIRONMENT') and hasattr(node, 'image') and node.image:
                collected_images.add(node.image)
            elif node.type == 'TEX_IES' and hasattr(node, 'filepath') and node.filepath:
                # IES files are not Image datablocks, handled separately
                pass
            # Recurse into group nodes
            if node.type == 'GROUP' and hasattr(node, 'node_tree') and node.node_tree:
                self._collect_images_from_node_tree(node.node_tree, collected_images)

    def collect_scene_assets(self, scene, props):
        """Collect all external assets referenced by a specific Scene's dependency tree.
        
        Returns a dict with keys: images, videos, sequences, other, folders, libraries, fonts, sounds.
        """
        def norm_path(p, library=None):
            if not p:
                return ""
            try:
                if library and getattr(library, 'filepath', None):
                    return os.path.abspath(bpy.path.abspath(p, library=library))
                return os.path.abspath(bpy.path.abspath(p))
            except Exception:
                if p.startswith("//") and library and getattr(library, 'filepath', None):
                    try:
                        lib_dir = os.path.dirname(os.path.abspath(bpy.path.abspath(library.filepath)))
                        clean_rel = p[2:].lstrip("/\\")
                        return os.path.abspath(os.path.join(lib_dir, clean_rel))
                    except Exception:
                        pass
                return os.path.abspath(p)

        assets = {
            "images": [], "videos": [], "other": [], "sequences": [],
            "folders": [], "libraries": [], "fonts": [], "sounds": []
        }
        
        # Collect Image datablocks used by this scene
        scene_images = set()   # set of bpy.data.images datablocks
        scene_materials = set()
        scene_worlds = set()
        scene_cameras_data = set()
        scene_lights_data = set()
        scene_volumes = set()
        scene_speakers = set()
        scene_fonts_data = set()
        scene_movieclips = set()
        scene_cache_files = set()
        scene_objects = set()

        # 1. Gather all objects in the scene's collection tree
        if hasattr(scene, 'collection') and hasattr(scene.collection, 'all_objects'):
            for obj in scene.collection.all_objects:
                scene_objects.add(obj)
        
        # Also handle instanced collections recursively
        def _gather_instance_collections(obj, visited):
            if obj in visited:
                return
            visited.add(obj)
            if obj.instance_collection:
                for child_obj in obj.instance_collection.all_objects:
                    scene_objects.add(child_obj)
                    _gather_instance_collections(child_obj, visited)
        
        visited = set()
        for obj in list(scene_objects):
            if getattr(obj, 'instance_collection', None):
                _gather_instance_collections(obj, visited)
        
        # 2. From objects, gather data references
        for obj in scene_objects:
            obj_lib = getattr(obj, 'library', None)
            # Mesh/Curve/Surface → materials
            if hasattr(obj, 'material_slots'):
                for slot in obj.material_slots:
                    if slot.material:
                        scene_materials.add(slot.material)
            
            # Camera
            if obj.type == 'CAMERA' and obj.data:
                scene_cameras_data.add(obj.data)
            
            # Light
            if obj.type == 'LIGHT' and obj.data:
                scene_lights_data.add(obj.data)
            
            # Speaker → sound
            if obj.type == 'SPEAKER' and obj.data and hasattr(obj.data, 'sound') and obj.data.sound:
                scene_speakers.add(obj.data.sound)
            
            # Volume
            if obj.type == 'VOLUME' and obj.data:
                scene_volumes.add(obj.data)
            
            # Font (Text objects)
            if obj.type == 'FONT' and obj.data:
                if hasattr(obj.data, 'font') and obj.data.font:
                    scene_fonts_data.add(obj.data.font)
                if hasattr(obj.data, 'font_bold') and obj.data.font_bold:
                    scene_fonts_data.add(obj.data.font_bold)
                if hasattr(obj.data, 'font_italic') and obj.data.font_italic:
                    scene_fonts_data.add(obj.data.font_italic)
                if hasattr(obj.data, 'font_bold_italic') and obj.data.font_bold_italic:
                    scene_fonts_data.add(obj.data.font_bold_italic)
            
            # Modifiers: cache dirs, GeoNodes bake dirs, MeshSequenceCache
            for mod in obj.modifiers:
                if mod.type == 'FLUID' and hasattr(mod, 'domain_settings') and mod.domain_settings:
                    ds = mod.domain_settings
                    for attr in ('cache_directory', 'noise_cache_directory', 'mesh_cache_directory', 'particles_cache_directory'):
                        d = getattr(ds, attr, '')
                        if d:
                            nd = norm_path(d, library=obj_lib)
                            if os.path.exists(nd) and os.path.isdir(nd):
                                assets['folders'].append(nd)
                elif mod.type == 'NODES':
                    bd = getattr(mod, 'bake_directory', '')
                    if bd:
                        nd = norm_path(bd, library=obj_lib)
                        if os.path.exists(nd) and os.path.isdir(nd):
                            assets['folders'].append(nd)
                    # GeoNodes tree images
                    if hasattr(mod, 'node_group') and mod.node_group:
                        self._collect_images_from_node_tree(mod.node_group, scene_images)
                elif mod.type == 'MESH_SEQUENCE_CACHE':
                    if hasattr(mod, 'cache_file') and mod.cache_file:
                        scene_cache_files.add(mod.cache_file)
                elif mod.type in ('CLOTH', 'SOFT_BODY'):
                    if getattr(mod, 'point_cache', None) and getattr(mod.point_cache, 'use_external', False):
                        fp = getattr(mod.point_cache, 'filepath', '')
                        if fp:
                            nd = norm_path(fp, library=obj_lib)
                            parent = os.path.dirname(nd)
                            if os.path.exists(parent):
                                assets['folders'].append(parent)
            
            # Particle systems
            for psys in obj.particle_systems:
                if getattr(psys, 'point_cache', None) and getattr(psys.point_cache, 'use_external', False):
                    fp = getattr(psys.point_cache, 'filepath', '')
                    if fp:
                        nd = norm_path(fp, library=obj_lib)
                        parent = os.path.dirname(nd)
                        if os.path.exists(parent):
                            assets['folders'].append(parent)

        # 3. Scene-level references
        # World
        if scene.world:
            scene_worlds.add(scene.world)
        
        # Compositor
        if getattr(scene, 'use_nodes', False) and getattr(scene, 'node_tree', None):
            self._collect_images_from_node_tree(scene.node_tree, scene_images)
            # Compositor movie clips
            for node in scene.node_tree.nodes:
                if node.type == 'MOVIE_CLIP' and hasattr(node, 'clip') and node.clip:
                    scene_movieclips.add(node.clip)
        
        # VSE
        vse_strips = get_vse_sequences(scene)
        if vse_strips:
            for strip in vse_strips:
                if hasattr(strip, 'filepath') and strip.filepath:
                    path = norm_path(strip.filepath)
                    ext = os.path.splitext(path)[1].lower()
                    if ext in self.VIDEO_EXTS:
                        assets['videos'].append(path)
                    elif ext in self.IMAGE_EXTS:
                        seq = self.detect_image_sequence(path)
                        if seq:
                            assets['sequences'].extend(seq)
                        else:
                            assets['images'].append(path)
                    else:
                        assets['other'].append(path)
                elif hasattr(strip, 'directory') and strip.directory:
                    if hasattr(strip, 'elements') and strip.elements:
                        first_elem = strip.elements[0]
                        if hasattr(first_elem, 'filename') and first_elem.filename:
                            fp = os.path.join(norm_path(strip.directory), first_elem.filename)
                            if os.path.exists(fp):
                                ext = os.path.splitext(fp)[1].lower()
                                if ext in self.IMAGE_EXTS:
                                    full_seq = self.detect_image_sequence(fp)
                                    if full_seq:
                                        assets['sequences'].extend(full_seq)
                                    else:
                                        for el in strip.elements:
                                            if hasattr(el, 'filename') and el.filename:
                                                ep = os.path.join(norm_path(strip.directory), el.filename)
                                                if os.path.exists(ep):
                                                    assets['sequences'].append(ep)
        
        # Rigid body cache
        if hasattr(scene, 'rigidbody_world') and scene.rigidbody_world:
            if getattr(scene.rigidbody_world, 'point_cache', None) and getattr(scene.rigidbody_world.point_cache, 'use_external', False):
                fp = getattr(scene.rigidbody_world.point_cache, 'filepath', '')
                if fp:
                    nd = norm_path(fp)
                    parent = os.path.dirname(nd)
                    if os.path.exists(parent):
                        assets['folders'].append(parent)
        
        # Default blendcache folder
        blend_filepath = bpy.data.filepath
        if blend_filepath:
            blend_dir = os.path.dirname(blend_filepath)
            base_name = os.path.splitext(os.path.basename(blend_filepath))[0]
            default_cache = os.path.join(blend_dir, f"blendcache_{base_name}")
            if os.path.exists(default_cache) and os.path.isdir(default_cache):
                assets['folders'].append(default_cache)

        # 4. Process collected datablocks → file paths
        
        # Materials → node trees → images
        for mat in scene_materials:
            if mat.node_tree:
                self._collect_images_from_node_tree(mat.node_tree, scene_images)
        
        # Worlds → node trees → images
        for world in scene_worlds:
            if world.node_tree:
                self._collect_images_from_node_tree(world.node_tree, scene_images)
        
        # Lights → node trees → IES + images
        for light in scene_lights_data:
            light_lib = getattr(light, 'library', None)
            if getattr(light, 'node_tree', None):
                self._collect_images_from_node_tree(light.node_tree, scene_images)
                for node in light.node_tree.nodes:
                    if node.type == 'TEX_IES' and hasattr(node, 'filepath') and node.filepath:
                        assets['other'].append(norm_path(node.filepath, library=light_lib))
        
        # Camera backgrounds
        for cam in scene_cameras_data:
            cam_lib = getattr(cam, 'library', None)
            if hasattr(cam, 'background_images'):
                for bg in cam.background_images:
                    if bg.image and not bg.image.packed_file:
                        scene_images.add(bg.image)
            if hasattr(cam, 'background_clips'):
                for bg_clip in cam.background_clips:
                    if bg_clip.clip:
                        scene_movieclips.add(bg_clip.clip)

        # Process Images → classify by source (same logic as main scanner)
        for img in scene_images:
            if not img.filepath or img.packed_file:
                continue
            img_source = getattr(img, 'source', 'FILE')
            if img_source in ('GENERATED', 'VIEWER'):
                continue
            
            img_lib = getattr(img, 'library', None)
            if img_source == 'TILED':
                raw_fp = img.filepath
                abs_fp = norm_path(raw_fp, library=img_lib)
                if '<UDIM>' in raw_fp or '<udim>' in raw_fp or '<UDIM>' in abs_fp or '<udim>' in abs_fp:
                    udim_dir = os.path.dirname(abs_fp)
                    udim_name = os.path.basename(raw_fp)
                    parts = re.split(r'<udim>', udim_name, flags=re.IGNORECASE)
                    if len(parts) == 2:
                        prefix, suffix = parts
                        import glob as _glob
                        search = f"{_glob.escape(prefix)}*{_glob.escape(suffix)}"
                        found = _glob.glob(os.path.join(_glob.escape(udim_dir), search))
                        matched = [f for f in found if re.match(f"^{re.escape(prefix)}\\d{{4}}{re.escape(suffix)}$", os.path.basename(f))]
                        if matched:
                            assets['sequences'].extend(matched)
                continue
            
            if img_source == 'SEQUENCE':
                path = norm_path(img.filepath, library=img_lib)
                seq = self.detect_image_sequence(path)
                if seq:
                    assets['sequences'].extend(seq)
                else:
                    assets['sequences'].append(path)
                continue
            
            if img_source == 'MOVIE':
                assets['videos'].append(norm_path(img.filepath, library=img_lib))
                continue
            
            # FILE
            path = norm_path(img.filepath, library=img_lib)
            ext = os.path.splitext(path)[1].lower()
            if ext in self.IMAGE_EXTS:
                assets['images'].append(path)
            elif ext in self.VIDEO_EXTS:
                assets['videos'].append(path)
            else:
                assets['other'].append(path)
        
        # Movie clips
        for clip in scene_movieclips:
            if clip.filepath:
                clip_lib = getattr(clip, 'library', None)
                path = norm_path(clip.filepath, library=clip_lib)
                ext = os.path.splitext(path)[1].lower()
                if ext in self.VIDEO_EXTS:
                    assets['videos'].append(path)
                elif ext in self.IMAGE_EXTS:
                    seq = self.detect_image_sequence(path)
                    if seq:
                        assets['sequences'].extend(seq)
                    else:
                        assets['images'].append(path)
                else:
                    assets['other'].append(path)
        
        # Volumes
        for vol in scene_volumes:
            if vol.filepath:
                vol_lib = getattr(vol, 'library', None)
                path = norm_path(vol.filepath, library=vol_lib)
                if os.path.isdir(path):
                    assets['folders'].append(path)
                else:
                    d = os.path.dirname(path)
                    if os.path.exists(d):
                        assets['folders'].append(d)
        
        # Cache files (Alembic)
        for cf in scene_cache_files:
            if cf.filepath:
                cf_lib = getattr(cf, 'library', None)
                path = norm_path(cf.filepath, library=cf_lib)
                if os.path.isdir(path):
                    assets['folders'].append(path)
                else:
                    d = os.path.dirname(path)
                    if os.path.exists(d):
                        assets['folders'].append(d)

        # Libraries: only include those referenced by datablocks in this scene
        if getattr(props, 'include_libraries', True):
            scene_libs = set()
            for img in scene_images:
                if getattr(img, 'library', None):
                    scene_libs.add(img.library)
            for mat in scene_materials:
                if getattr(mat, 'library', None):
                    scene_libs.add(mat.library)
            for obj in scene_objects:
                if getattr(obj, 'library', None):
                    scene_libs.add(obj.library)
                if obj.data and getattr(obj.data, 'library', None):
                    scene_libs.add(obj.data.library)
            for lib in scene_libs:
                if lib and lib.filepath:
                    parent_lib = getattr(lib, 'library', None)
                    assets['libraries'].append(norm_path(lib.filepath, library=parent_lib))
        
        # Fonts
        if getattr(props, 'include_fonts_sounds', True):
            for font in scene_fonts_data:
                if not getattr(font, 'packed_file', None) and font.filepath and font.filepath != "<builtin>":
                    font_lib = getattr(font, 'library', None)
                    assets['fonts'].append(norm_path(font.filepath, library=font_lib))
            
            # Sounds
            for sound in scene_speakers:
                if not getattr(sound, 'packed_file', None) and sound.filepath:
                    sound_lib = getattr(sound, 'library', None)
                    assets['sounds'].append(norm_path(sound.filepath, library=sound_lib))
        
        # Dedup all
        for key in assets:
            assets[key] = list(set(assets[key]))
        
        return assets

    def _scan_all_assets(self, context, props, blend_filepath, wm):
        """Scan ALL bpy.data for external assets (scope=ALL mode).
        
        This is the original full-file scan logic extracted from execute().
        """
        def norm_path(p, library=None):
            if not p:
                return ""
            try:
                if library and getattr(library, 'filepath', None):
                    return os.path.abspath(bpy.path.abspath(p, library=library))
                return os.path.abspath(bpy.path.abspath(p))
            except Exception:
                if p.startswith("//") and library and getattr(library, 'filepath', None):
                    try:
                        lib_dir = os.path.dirname(os.path.abspath(bpy.path.abspath(library.filepath)))
                        clean_rel = p[2:].lstrip("/\\")
                        return os.path.abspath(os.path.join(lib_dir, clean_rel))
                    except Exception:
                        pass
                return os.path.abspath(p)

        assets = {
            "images": [], "videos": [], "other": [], "sequences": [],
            "folders": [], "libraries": [], "fonts": [], "sounds": []
        }
        
        # --- Images (source-classified) ---
        self.report({'INFO'}, "Scanning image assets...")
        wm.progress_update(10)
        
        for img in bpy.data.images:
            if not img.packed_file and img.filepath:
                img_source = getattr(img, 'source', 'FILE')
                if img_source in ('GENERATED', 'VIEWER'):
                    continue

                img_lib = getattr(img, 'library', None)
                if img_source == 'TILED':
                    raw_fp = img.filepath
                    abs_fp = norm_path(raw_fp, library=img_lib)
                    if '<UDIM>' in raw_fp or '<udim>' in raw_fp or '<UDIM>' in abs_fp or '<udim>' in abs_fp:
                        udim_dir = os.path.dirname(abs_fp)
                        udim_name = os.path.basename(raw_fp)
                        escaped_dir = glob.escape(udim_dir)
                        parts = re.split(r'<udim>', udim_name, flags=re.IGNORECASE)
                        if len(parts) == 2:
                            prefix, suffix = parts
                            search_pattern = f"{glob.escape(prefix)}*{glob.escape(suffix)}"
                            found_tiles = glob.glob(os.path.join(escaped_dir, search_pattern))
                            matched_tiles = [f for f in found_tiles if re.match(f"^{re.escape(prefix)}\\d{{4}}{re.escape(suffix)}$", os.path.basename(f))]
                            if matched_tiles:
                                assets['sequences'].extend(matched_tiles)
                                print(f"DEBUG: Found {len(matched_tiles)} UDIM tiles for {img.name}")
                                continue
                            else:
                                self.report({'WARNING'}, f"UDIM tiles not found on disk for: {img.name} ({abs_fp})")
                                continue
                    if hasattr(img, 'tiles') and img.tiles:
                        base_path = norm_path(img.filepath, library=img_lib)
                        found_any = False
                        for tile in img.tiles:
                            tile_str = str(tile.number).zfill(4)
                            tile_path = re.sub(r'\d{4}', tile_str, base_path, count=1)
                            if os.path.exists(tile_path):
                                assets['sequences'].append(tile_path)
                                found_any = True
                        if found_any:
                            continue
                    self.report({'WARNING'}, f"UDIM image has no resolvable tiles: {img.name}")
                    continue

                if img_source == 'SEQUENCE':
                    path = norm_path(img.filepath, library=img_lib)
                    if not os.path.exists(path):
                        self.report({'WARNING'}, f"Image sequence source file missing: {os.path.basename(path)}")
                        assets['sequences'].append(path)
                        continue
                    sequence_files = self.detect_image_sequence(path)
                    if sequence_files:
                        assets['sequences'].extend(sequence_files)
                        self.report({'INFO'}, f"Found image sequence: {len(sequence_files)} files for {img.name}")
                    else:
                        assets['sequences'].append(path)
                        self.report({'WARNING'}, f"Sequence '{img.name}' detected but pattern unrecognized, packing single frame")
                    continue

                if img_source == 'MOVIE':
                    path = norm_path(img.filepath, library=img_lib)
                    assets['videos'].append(path)
                    continue

                # FILE
                path = norm_path(img.filepath, library=img_lib)
                ext = os.path.splitext(path)[1].lower()
                if ext in self.IMAGE_EXTS:
                    assets['images'].append(path)
                elif ext in self.VIDEO_EXTS:
                    assets['videos'].append(path)
                else:
                    assets['other'].append(path)
        
        # --- Movie clips ---
        self.report({'INFO'}, "Scanning movie clips...")
        for clip in getattr(bpy.data, 'movieclips', []):
            if clip.filepath:
                clip_lib = getattr(clip, 'library', None)
                path = norm_path(clip.filepath, library=clip_lib)
                ext = os.path.splitext(path)[1].lower()
                if ext in self.VIDEO_EXTS:
                    assets['videos'].append(path)
                elif ext in self.IMAGE_EXTS:
                    seq = self.detect_image_sequence(path)
                    if seq:
                        assets['sequences'].extend(seq)
                    else:
                        assets['images'].append(path)
                else:
                    assets['other'].append(path)
        
        # --- Camera backgrounds ---
        self.report({'INFO'}, "Scanning camera backgrounds...")
        for camera in bpy.data.cameras:
            cam_lib = getattr(camera, 'library', None)
            if hasattr(camera, 'background_images'):
                for bg_img in camera.background_images:
                    if bg_img.image and not bg_img.image.packed_file and bg_img.image.filepath:
                        img_lib = getattr(bg_img.image, 'library', cam_lib)
                        path = norm_path(bg_img.image.filepath, library=img_lib)
                        ext = os.path.splitext(path)[1].lower()
                        if ext in self.IMAGE_EXTS:
                            seq = self.detect_image_sequence(path)
                            if seq:
                                assets['sequences'].extend(seq)
                            else:
                                assets['images'].append(path)
                        elif ext in self.VIDEO_EXTS:
                            assets['videos'].append(path)
                        else:
                            assets['other'].append(path)
            if hasattr(camera, 'background_clips'):
                for bg_clip in camera.background_clips:
                    if bg_clip.clip and bg_clip.clip.filepath:
                        clip_lib = getattr(bg_clip.clip, 'library', cam_lib)
                        path = norm_path(bg_clip.clip.filepath, library=clip_lib)
                        ext = os.path.splitext(path)[1].lower()
                        if ext in self.VIDEO_EXTS:
                            assets['videos'].append(path)
                        elif ext in self.IMAGE_EXTS:
                            seq = self.detect_image_sequence(path)
                            if seq:
                                assets['sequences'].extend(seq)
                            else:
                                assets['images'].append(path)
                        else:
                            assets['other'].append(path)
        
        # --- World environments ---
        self.report({'INFO'}, "Scanning world environments...")
        for world in bpy.data.worlds:
            world_lib = getattr(world, 'library', None)
            if world.node_tree:
                for node in world.node_tree.nodes:
                    if node.type == 'TEX_ENVIRONMENT' and hasattr(node, 'image'):
                        if node.image and not node.image.packed_file and node.image.filepath:
                            img_lib = getattr(node.image, 'library', world_lib)
                            path = norm_path(node.image.filepath, library=img_lib)
                            ext = os.path.splitext(path)[1].lower()
                            if ext in self.IMAGE_EXTS:
                                assets['images'].append(path)
                            else:
                                assets['other'].append(path)
        
        # --- Material movie texture nodes ---
        self.report({'INFO'}, "Scanning material textures...")
        for material in bpy.data.materials:
            mat_lib = getattr(material, 'library', None)
            if material.node_tree:
                for node in material.node_tree.nodes:
                    if node.type == 'TEX_MOVIE' and hasattr(node, 'movie'):
                        if node.movie and node.movie.filepath:
                            movie_lib = getattr(node.movie, 'library', mat_lib)
                            path = norm_path(node.movie.filepath, library=movie_lib)
                            ext = os.path.splitext(path)[1].lower()
                            if ext in self.VIDEO_EXTS:
                                assets['videos'].append(path)
                            else:
                                assets['other'].append(path)

        wm.progress_update(30)

        # --- VSE ---
        self.report({'INFO'}, "Scanning Video Sequence Editor...")
        vse_strips = get_vse_sequences(context.scene)
        if vse_strips:
            for strip in vse_strips:
                if hasattr(strip, 'filepath') and strip.filepath:
                    path = norm_path(strip.filepath)
                    ext = os.path.splitext(path)[1].lower()
                    if ext in self.VIDEO_EXTS:
                        assets['videos'].append(path)
                    elif ext in self.IMAGE_EXTS:
                        seq = self.detect_image_sequence(path)
                        if seq:
                            assets['sequences'].extend(seq)
                        else:
                            assets['images'].append(path)
                    else:
                        assets['other'].append(path)
                elif hasattr(strip, 'directory') and strip.directory:
                    if hasattr(strip, 'elements') and strip.elements:
                        first_elem = strip.elements[0]
                        if hasattr(first_elem, 'filename') and first_elem.filename:
                            first_path = os.path.join(norm_path(strip.directory), first_elem.filename)
                            if os.path.exists(first_path):
                                ext = os.path.splitext(first_path)[1].lower()
                                if ext in self.IMAGE_EXTS:
                                    full_seq = self.detect_image_sequence(first_path)
                                    if full_seq:
                                        assets['sequences'].extend(full_seq)
                                    else:
                                        for element in strip.elements:
                                            if hasattr(element, 'filename') and element.filename:
                                                ep = os.path.join(norm_path(strip.directory), element.filename)
                                                if os.path.exists(ep):
                                                    assets['sequences'].append(ep)

        # --- Compositor ---
        self.report({'INFO'}, "Scanning Compositor nodes...")
        comp_tree = get_compositor_tree()
        if comp_tree:
            for node in comp_tree.nodes:
                if node.type == 'MOVIE_CLIP' and hasattr(node, 'clip'):
                    if node.clip and node.clip.filepath:
                        clip_lib = getattr(node.clip, 'library', None)
                        path = norm_path(node.clip.filepath, library=clip_lib)
                        ext = os.path.splitext(path)[1].lower()
                        if ext in self.VIDEO_EXTS:
                            assets['videos'].append(path)
                        elif ext in self.IMAGE_EXTS:
                            seq = self.detect_image_sequence(path)
                            if seq:
                                assets['sequences'].extend(seq)
                            else:
                                assets['images'].append(path)
                        else:
                            assets['other'].append(path)

        # --- Volumes & Cache files ---
        self.report({'INFO'}, "Scanning volumes and cache files...")
        for volume in getattr(bpy.data, 'volumes', []):
            if volume.filepath:
                vol_lib = getattr(volume, 'library', None)
                path = norm_path(volume.filepath, library=vol_lib)
                if os.path.isdir(path):
                    assets['folders'].append(path)
                else:
                    d = os.path.dirname(path)
                    if os.path.exists(d):
                        assets['folders'].append(d)
        for cache_file in getattr(bpy.data, 'cache_files', []):
            if cache_file.filepath:
                cf_lib = getattr(cache_file, 'library', None)
                path = norm_path(cache_file.filepath, library=cf_lib)
                if os.path.isdir(path):
                    assets['folders'].append(path)
                else:
                    d = os.path.dirname(path)
                    if os.path.exists(d):
                        assets['folders'].append(d)

        # --- Simulation caches ---
        self.report({'INFO'}, "Scanning simulation caches...")
        def add_cache_folder(p, library=None):
            if not p:
                return
            n = norm_path(p, library=library)
            if os.path.exists(n) and os.path.isdir(n):
                assets['folders'].append(n)
            elif os.path.exists(os.path.dirname(n)):
                assets['folders'].append(os.path.dirname(n))
        
        if blend_filepath:
            blend_dir = os.path.dirname(blend_filepath)
            base_name = os.path.splitext(os.path.basename(blend_filepath))[0]
            default_cache = os.path.join(blend_dir, f"blendcache_{base_name}")
            if os.path.exists(default_cache) and os.path.isdir(default_cache):
                assets['folders'].append(default_cache)
        
        for obj in bpy.data.objects:
            obj_lib = getattr(obj, 'library', None)
            for mod in obj.modifiers:
                if mod.type == 'FLUID' and hasattr(mod, 'domain_settings') and mod.domain_settings:
                    ds = mod.domain_settings
                    add_cache_folder(getattr(ds, 'cache_directory', ''), library=obj_lib)
                    add_cache_folder(getattr(ds, 'noise_cache_directory', ''), library=obj_lib)
                    add_cache_folder(getattr(ds, 'mesh_cache_directory', ''), library=obj_lib)
                    add_cache_folder(getattr(ds, 'particles_cache_directory', ''), library=obj_lib)
                elif mod.type == 'NODES':
                    add_cache_folder(getattr(mod, 'bake_directory', ''), library=obj_lib)
                elif mod.type == 'CLOTH' and getattr(mod, 'point_cache', None) and getattr(mod.point_cache, 'use_external', False):
                    add_cache_folder(getattr(mod.point_cache, 'filepath', ''), library=obj_lib)
                elif mod.type == 'SOFT_BODY' and getattr(mod, 'point_cache', None) and getattr(mod.point_cache, 'use_external', False):
                    add_cache_folder(getattr(mod.point_cache, 'filepath', ''), library=obj_lib)
                elif mod.type == 'DYNAMIC_PAINT' and hasattr(mod, 'canvas_settings') and mod.canvas_settings:
                    for surface in mod.canvas_settings.canvas_surfaces:
                        if getattr(surface, 'point_cache', None) and getattr(surface.point_cache, 'use_external', False):
                            add_cache_folder(getattr(surface.point_cache, 'filepath', ''), library=obj_lib)
            for psys in obj.particle_systems:
                if getattr(psys, 'point_cache', None) and getattr(psys.point_cache, 'use_external', False):
                    add_cache_folder(getattr(psys.point_cache, 'filepath', ''), library=obj_lib)
        for scene in bpy.data.scenes:
            if hasattr(scene, 'rigidbody_world') and scene.rigidbody_world:
                if getattr(scene.rigidbody_world, 'point_cache', None) and getattr(scene.rigidbody_world.point_cache, 'use_external', False):
                    add_cache_folder(getattr(scene.rigidbody_world.point_cache, 'filepath', ''))
        assets['folders'] = list(set(assets['folders']))

        # --- Libraries ---
        if getattr(props, 'include_libraries', True):
            self.report({'INFO'}, "Scanning linked libraries...")
            for lib in getattr(bpy.data, 'libraries', []):
                if lib.filepath:
                    parent_lib = getattr(lib, 'library', None)
                    assets['libraries'].append(norm_path(lib.filepath, library=parent_lib))
            assets['libraries'] = list(set(assets['libraries']))

        # --- Fonts & Sounds ---
        if getattr(props, 'include_fonts_sounds', True):
            self.report({'INFO'}, "Scanning fonts & sounds...")
            for font in getattr(bpy.data, 'fonts', []):
                if not getattr(font, 'packed_file', None) and font.filepath and font.filepath != "<builtin>":
                    font_lib = getattr(font, 'library', None)
                    assets['fonts'].append(norm_path(font.filepath, library=font_lib))
            assets['fonts'] = list(set(assets['fonts']))
            for sound in getattr(bpy.data, 'sounds', []):
                if not getattr(sound, 'packed_file', None) and sound.filepath:
                    sound_lib = getattr(sound, 'library', None)
                    assets['sounds'].append(norm_path(sound.filepath, library=sound_lib))
            assets['sounds'] = list(set(assets['sounds']))

        # --- Node groups (TEX_ENVIRONMENT only) ---
        for ng in getattr(bpy.data, 'node_groups', []):
            ng_lib = getattr(ng, 'library', None)
            if getattr(ng, 'nodes', None):
                for node in ng.nodes:
                    if node.type == 'TEX_ENVIRONMENT' and hasattr(node, 'image') and node.image:
                        if not node.image.packed_file and node.image.filepath:
                            img_lib = getattr(node.image, 'library', ng_lib)
                            path = norm_path(node.image.filepath, library=img_lib)
                            ext = os.path.splitext(path)[1].lower()
                            if ext in self.IMAGE_EXTS:
                                assets['images'].append(path)
                            else:
                                assets['other'].append(path)

        # --- Lights (IES) ---
        for light in getattr(bpy.data, 'lights', []):
            light_lib = getattr(light, 'library', None)
            if getattr(light, 'node_tree', None):
                for node in light.node_tree.nodes:
                    if node.type == 'TEX_IES' and hasattr(node, 'filepath') and node.filepath:
                        assets['other'].append(norm_path(node.filepath, library=light_lib))

        # Final dedup
        for key in assets:
            assets[key] = list(set(assets[key]))
        
        return assets

    def execute(self, context):
        props = context.scene.asset_packer_props
        
        if not props.output_dir:
            self.report({'ERROR'}, "Please select an output directory")
            return {'CANCELLED'}
        
        if not os.path.exists(props.output_dir):
            self.report({'ERROR'}, "Output directory does not exist")
            return {'CANCELLED'}
        
        # Auto save if enabled
        if props.auto_save and bpy.data.is_dirty:
            bpy.ops.wm.save_mainfile()
            self.report({'INFO'}, "File auto-saved before packing")
        
        # Get current blend file path
        blend_filepath = bpy.data.filepath
        if not blend_filepath:
            self.report({'ERROR'}, "Please save the .blend file first")
            return {'CANCELLED'}
        
        # Determine scene scope
        scene_scope = getattr(props, 'scene_scope', 'ALL')
        target_scene = None
        if scene_scope == 'ACTIVE':
            target_scene = context.scene
            self.report({'INFO'}, f"Scene scope: Active Scene — '{target_scene.name}'")
        elif scene_scope == 'SELECTED':
            scene_name = getattr(props, 'target_scene_name', '')
            if scene_name and scene_name in bpy.data.scenes:
                target_scene = bpy.data.scenes[scene_name]
                self.report({'INFO'}, f"Scene scope: Selected Scene — '{target_scene.name}'")
            else:
                self.report({'ERROR'}, f"Selected scene '{scene_name}' not found")
                return {'CANCELLED'}
        else:
            self.report({'INFO'}, "Scene scope: All Scenes (Entire File)")
        
        # Create output directory
        os.makedirs(props.output_dir, exist_ok=True)
        
        # Initialize counters and lists
        assets = {
            "images": [], 
            "videos": [], 
            "other": [], 
            "sequences": [], 
            "folders": [],
            "libraries": [],
            "fonts": [],
            "sounds": []
        }
        copied = 0
        missing = 0
        
        # Start progress
        wm = context.window_manager
        wm.progress_begin(0, 100)
        
        try:
            if target_scene is not None:
                self.report({'INFO'}, f"Scanning assets for scene: {target_scene.name}...")
                wm.progress_update(10)
                assets = self.collect_scene_assets(target_scene, props)
                wm.progress_update(40)
            
            # Full-file scan (only when scope is ALL)
            if target_scene is None:
                assets = self._scan_all_assets(context, props, blend_filepath, wm)
            
            # Addons scanning is always done after asset scanning (regardless of scope)
            addons_modules = []
            addon_files = []
            builtin_modules = set()
            if props.include_addons:
                self.report({'INFO'}, "Scanning enabled add-ons...")
                try:
                    # Determine user vs system addon paths
                    try:
                        user_addons_dir = bpy.utils.user_resource('SCRIPTS', path='addons', create=True)
                    except Exception:
                        user_addons_dir = None
                    user_addons_nc = os.path.normcase(user_addons_dir) if user_addons_dir else None
                    sys_addon_paths = []
                    try:
                        for p in (bpy.utils.script_paths('addons') or []):
                            if user_addons_nc and os.path.normcase(p) == user_addons_nc:
                                continue
                            sys_addon_paths.append(p)
                    except Exception:
                        pass
                    try:
                        for p in (bpy.utils.script_paths('addons_contrib') or []):
                            sys_addon_paths.append(p)
                    except Exception:
                        pass
                    sys_addon_paths_nc = [os.path.normcase(p) for p in sys_addon_paths]

                    for mod in addon_utils.modules():
                        try:
                            enabled, loaded = addon_utils.check(mod.__name__)
                        except Exception:
                            enabled = False
                        if not enabled:
                            continue
                        mod_file = getattr(mod, "__file__", None)
                        if not mod_file:
                            continue
                        mod_name = getattr(mod, "__name__", os.path.splitext(os.path.basename(mod_file))[0])
                        mod_file_nc = os.path.normcase(mod_file)
                        # Determine root path (package folder or single file)
                        if os.path.basename(mod_file) == "__init__.py":
                            root_path = os.path.dirname(mod_file)
                            is_pkg = True
                        else:
                            root_path = os.path.dirname(mod_file)
                            is_pkg = False
                        addons_modules.append((mod_name, root_path, is_pkg))
                        # Check if built-in (path under any system addon path)
                        is_builtin = False
                        for sys_base_nc in sys_addon_paths_nc:
                            try:
                                if mod_file_nc.startswith(sys_base_nc + os.sep) or os.path.commonpath([mod_file_nc, sys_base_nc]) == sys_base_nc:
                                    is_builtin = True
                                    break
                            except Exception:
                                # Fallback simple prefix
                                if mod_file_nc.startswith(sys_base_nc):
                                    is_builtin = True
                                    break
                        if is_builtin:
                            builtin_modules.add(mod_name)
                            continue  # skip packing built-in addons
                        # Collect files
                        if is_pkg:
                            for dirpath, dirnames, filenames in os.walk(root_path):
                                # Skip cache dirs
                                dirnames[:] = [d for d in dirnames if d != "__pycache__"]
                                for fn in filenames:
                                    if fn.endswith((".pyc", ".pyo")):
                                        continue
                                    srcf = os.path.join(dirpath, fn)
                                    addon_files.append((mod_name, root_path, srcf))
                        else:
                            # Single-file addon
                            addon_files.append((mod_name, root_path, mod_file))
                    self.report({'INFO'}, f"Found {len(addons_modules)} enabled add-ons, {len(addon_files)} files (excluding {len(builtin_modules)} built-in modules)")
                except Exception as e:
                    self.report({'WARNING'}, f"Add-on scan failed: {e}")


            
            # Copy blend file if requested
            blend_copied = False
            blend_dest = ""
            if props.include_blend:
                self.report({'INFO'}, "Copying .blend file...")
                wm.progress_update(40)
                
                blend_name = os.path.basename(blend_filepath)
                blend_dest = os.path.join(props.output_dir, blend_name)
                try:
                    shutil.copy2(blend_filepath, blend_dest)
                    blend_copied = True
                    self.report({'INFO'}, f"Blend file copied to: {blend_dest}")
                except Exception as e:
                    self.report({'WARNING'}, f"Failed to copy blend file: {e}")
                    blend_dest = f"Failed: {blend_name}"
            
            # Copy all assets
            all_files = (
                assets.get("images", []) + 
                assets.get("videos", []) + 
                assets.get("other", []) + 
                assets.get("sequences", []) + 
                assets.get("folders", []) +
                assets.get("libraries", []) +
                assets.get("fonts", []) +
                assets.get("sounds", [])
            )
            
            if not all_files:
                self.report({'INFO'}, "No external assets found to pack")
                wm.progress_end()
                return {'FINISHED'}
            
            self.report({'INFO'}, f"Copying {len(all_files)} asset files...")
            
            # Setup log
            log_name = f"asset_pack_log_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.txt"
            log_path = Path(props.output_dir) / log_name
            log_lines = [
                f"📦 Blender Asset Pack Log",
                f"Blend file: {blend_filepath}",
                f"Output: {props.output_dir}",
                f"Time: {datetime.now()}",
                "-" * 60
            ]
            
            if props.include_blend:
                if blend_copied:
                    log_lines.append(f"✅ Blend file copied: {blend_dest}")
                else:
                    log_lines.append(f"❌ Failed to copy blend file: {blend_dest}")
            
            # Copy files with progress and track mapping for relinking
            asset_mapping = {}  # old_path (normcase) -> new_path
            
            for i, src in enumerate(all_files):
                progress = 50 + int((i / len(all_files)) * 30)  # Reserve 10% for relinking
                wm.progress_update(progress)
                
                if not os.path.exists(src):
                    missing += 1
                    log_lines.append(f"[MISSING] {src}")
                    continue
                
                src_path = Path(src)
                drive = src_path.drive.replace(":", "") or "NO_DRIVE"
                rel_path = src_path.relative_to(src_path.anchor)
                dest = Path(props.output_dir) / drive / rel_path
                
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if os.path.isdir(src):
                        if dest.exists():
                            shutil.rmtree(dest)
                        shutil.copytree(src, dest)
                    else:
                        shutil.copy2(src, dest)
                    copied += 1
                    if os.path.isdir(src):
                        log_lines.append(f"[OK DIRECTORY] {src}  →  {dest}")
                    else:
                        log_lines.append(f"[OK] {src}  →  {dest}")
                    
                    # Track mapping for relinking (normalize case and path on Windows to ignore trailing slashes)
                    asset_mapping[os.path.normcase(os.path.normpath(src))] = str(dest)
                    
                except Exception as e:
                    log_lines.append(f"[ERROR] {src}: {e}")
            
            # Copy enabled add-ons if requested
            addons_copied = 0
            addons_missing = 0
            copied_modules = set()
            if props.include_addons and addon_files:
                self.report({'INFO'}, f"Copying add-on files ({len(addon_files)})...")
                for i, (mod_name, root_path, src) in enumerate(addon_files):
                    try:
                        try:
                            wm.progress_update(50 + int(((i+1) / max(1, len(addon_files))) * 10))
                        except Exception:
                            pass
                        if not os.path.exists(src):
                            addons_missing += 1
                            log_lines.append(f"[ADDON MISSING] {mod_name} :: {src}")
                            continue
                        rel_inside = os.path.relpath(src, root_path)
                        dest = Path(props.output_dir) / "_addons" / mod_name / rel_inside
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dest)
                        addons_copied += 1
                        copied_modules.add(mod_name)
                        log_lines.append(f"[ADDON OK] {mod_name} :: {src}  →  {dest}")
                    except Exception as e:
                        log_lines.append(f"[ADDON ERROR] {mod_name} :: {src}: {e}")

            # Write add-on manifest (copied + built-in)
            if props.include_addons:
                try:
                    addons_dir = Path(props.output_dir) / "_addons"
                    addons_dir.mkdir(parents=True, exist_ok=True)
                    manifest = {
                        "generated_at": datetime.now().isoformat(),
                        "blender_version": getattr(bpy.app, 'version_string', str(getattr(bpy.app, 'version', ''))),
                        "copied_modules": sorted(copied_modules),
                        "builtin_modules": sorted(list(builtin_modules)) if 'builtin_modules' in locals() else [],
                    }
                    with open(addons_dir / "addons_manifest.json", "w", encoding="utf-8") as mf:
                        json.dump(manifest, mf, ensure_ascii=False, indent=2)
                    log_lines.append(f"[ADDON MANIFEST] {addons_dir / 'addons_manifest.json'}")
                except Exception as e:
                    log_lines.append(f"[ADDON MANIFEST ERROR] {e}")

            # Relink assets if enabled - only in the copied blend file
            relink_count = 0
            current_filepath = bpy.data.filepath  # Store original file path
            
            if props.relink_assets and asset_mapping and props.include_blend and blend_copied:
                self.report({'INFO'}, "Relinking assets in copied blend file...")
                try:
                    wm.progress_update(85)
                except:
                    pass  # WindowManager might be invalidated
                
                try:
                    # Save current file first to preserve user's work
                    if bpy.data.is_dirty:
                        bpy.ops.wm.save_mainfile()
                    
                    # Open the copied blend file
                    bpy.ops.wm.open_mainfile(filepath=blend_dest)
                    
                    # Relink assets in the copied file (passing the original file's dir to resolve its internal paths)
                    relink_count = self.relink_assets_to_packed_file(blend_dest, asset_mapping, os.path.dirname(current_filepath))
                    
                    # Save the copied file with new links
                    bpy.ops.wm.save_mainfile()
                    
                    # Reopen original file
                    bpy.ops.wm.open_mainfile(filepath=current_filepath)
                    
                    log_lines.append(f"🔗 Relinked {relink_count} assets in copied blend file: {blend_dest}")
                    self.report({'INFO'}, f"Relinked {relink_count} assets in copied file")
                    
                except Exception as e:
                    log_lines.append(f"❌ Relink failed: {e}")
                    self.report({'WARNING'}, f"Asset relinking failed: {e}")
                    # Try to reopen original file if something went wrong
                    try:
                        if current_filepath:
                            bpy.ops.wm.open_mainfile(filepath=current_filepath)
                    except:
                        pass
            elif props.relink_assets and not props.include_blend:
                log_lines.append("⚠️ Relink skipped: Include .blend file must be enabled")
                self.report({'WARNING'}, "Relink skipped: Enable 'Include .blend File' to relink assets")
            
            # Write log file
            log_lines.append("-" * 60)
            log_lines.append(f"📊 SUMMARY:")
            if props.include_blend:
                log_lines.append(f"   • Blend File: {'✅ Copied' if blend_copied else '❌ Failed'}")
            log_lines.append(f"   • Single Images: {len(assets.get('images', []))}")
            log_lines.append(f"     (includes: textures, camera backgrounds, HDRI environments, VSE images, compositor images)")
            log_lines.append(f"   • Image Sequences: {len(assets.get('sequences', []))}")
            log_lines.append(f"     (includes: texture sequences, camera background sequences, VSE sequences, compositor sequences, UDIMs)")
            log_lines.append(f"   • Videos: {len(assets.get('videos', []))}")
            log_lines.append(f"     (includes: movie clips, camera background videos, material videos, VSE videos, compositor videos)")
            log_lines.append(f"   • Folders / Caches: {len(assets.get('folders', []))}")
            log_lines.append(f"     (includes: Alembic, VDB Volumes, Point Caches, Fluid Domains, Geo Nodes bake directories)")
            if getattr(props, 'include_libraries', True):
                log_lines.append(f"   • Linked Libraries (.blend): {len(assets.get('libraries', []))}")
            if getattr(props, 'include_fonts_sounds', True):
                log_lines.append(f"   • 3D Fonts: {len(assets.get('fonts', []))}")
                log_lines.append(f"   • Audio / Sounds: {len(assets.get('sounds', []))}")
            log_lines.append(f"   • Other Files: {len(assets.get('other', []))}")
            if props.include_addons:
                builtin_count = len(builtin_modules) if 'builtin_modules' in locals() else 0
                copied_mod_count = len(copied_modules) if 'copied_modules' in locals() else 0
                log_lines.append(f"   • Add-ons: {len(addons_modules)} modules → Copied modules: {copied_mod_count}, Built-in skipped: {builtin_count}")
            log_lines.append(f"✅ Copied: {copied}/{len(all_files)} | ⚠️ Missing: {missing}")
            if props.relink_assets:
                log_lines.append(f"🔗 Assets Relinked: {relink_count}")
            
            with open(log_path, "w", encoding="utf-8") as logf:
                logf.write("\n".join(log_lines))
            
            # Update progress - handle WindowManager invalidation
            try:
                # Try current context first
                if hasattr(context, 'window_manager') and context.window_manager:
                    context.window_manager.progress_update(100)
                # Fallback to bpy.context
                elif hasattr(bpy.context, 'window_manager') and bpy.context.window_manager:
                    bpy.context.window_manager.progress_update(100)
            except Exception as progress_error:
                print(f"DEBUG: Progress update skipped: {progress_error}")
            
            # Report results
            sequences_count = len(assets.get('sequences', []))
            images_count = len(assets.get('images', []))
            libraries_count = len(assets.get('libraries', []))
            fonts_count = len(assets.get('fonts', []))
            sounds_count = len(assets.get('sounds', []))
            
            self.report({'INFO'}, f"✅ Packed {copied}/{len(all_files)} assets")
            self.report({'INFO'}, f"📸 Images: {images_count} | 🎞️ Sequences: {sequences_count} | 📚 Libraries: {libraries_count}")
            if props.relink_assets:
                self.report({'INFO'}, f"🔗 Relinked: {relink_count} assets")
            if missing > 0:
                self.report({'WARNING'}, f"⚠️ Missing: {missing} files")
            self.report({'INFO'}, f"📄 Log saved: {log_path}")
            
            # Show popup with results - handle context safely
            try:
                def draw_popup(self, context):
                    layout = self.layout
                    layout.label(text=f"Asset Packing Complete!", icon='CHECKMARK')
                    layout.separator()
                    layout.label(text=f"Copied: {copied}/{len(all_files)} assets (including {len(assets.get('folders', []))} folders)")
                    layout.label(text=f"Images: {images_count} | Sequences: {sequences_count}")
                    if libraries_count > 0:
                        layout.label(text=f"Linked Libraries: {libraries_count}", icon='LINKED')
                    if fonts_count > 0 or sounds_count > 0:
                        layout.label(text=f"Fonts: {fonts_count} | Sounds: {sounds_count}", icon='FILE_FONT')
                    if props.relink_assets:
                        layout.label(text=f"Relinked: {relink_count} assets", icon='LINKED')
                    if missing > 0:
                        layout.label(text=f"Missing: {missing}", icon='ERROR')
                    if props.include_blend:
                        layout.label(text=f"Blend file: {'Copied' if blend_copied else 'Failed'}")
                    layout.separator()
                    layout.label(text="Check console for detailed log")
                
                # Use current context's window manager safely
                current_context = context if hasattr(context, 'window_manager') else bpy.context
                if current_context and hasattr(current_context, 'window_manager') and current_context.window_manager:
                    current_context.window_manager.popup_menu(draw_popup, title="Asset Packer", icon='INFO')
                else:
                    print("INFO: Popup skipped - window context not available")
            except Exception as popup_error:
                print(f"INFO: Popup failed: {popup_error}")
            
        except Exception as e:
            # Handle context errors gracefully
            error_msg = str(e)
            if "context" in error_msg.lower() and "window" in error_msg.lower():
                print(f"INFO: Context window error (expected during file operations): {error_msg}")
                # Still report success if we got this far
                self.report({'INFO'}, "Asset packing completed successfully")
            else:
                self.report({'ERROR'}, f"Packing failed: {error_msg}")
                print(f"ERROR: Packing failed: {error_msg}")
            
            # Try to end progress if wm is still valid
            try:
                if hasattr(context, 'window_manager') and context.window_manager:
                    context.window_manager.progress_end()
                elif hasattr(bpy.context, 'window_manager') and bpy.context.window_manager:
                    bpy.context.window_manager.progress_end()
            except:
                pass
            
            # Don't return CANCELLED if it's just a context error
            if "context" in error_msg.lower() and "window" in error_msg.lower():
                return {'FINISHED'}
            else:
                return {'CANCELLED'}
        
        # End progress - use current context's window manager safely
        try:
            # Try current context first
            if hasattr(context, 'window_manager') and context.window_manager:
                context.window_manager.progress_end()
            # Fallback to bpy.context
            elif hasattr(bpy.context, 'window_manager') and bpy.context.window_manager:
                bpy.context.window_manager.progress_end()
        except Exception as end_progress_error:
            print(f"DEBUG: Progress end skipped: {end_progress_error}")
        
        return {'FINISHED'}

class ASSETPACKER_OT_select_output_dir(Operator):
    """Select output directory"""
    bl_idname = "assetpacker.select_output_dir"
    bl_label = "Select Output Directory"
    
    # Use annotation style so Blender registers and resolves this to a string value
    directory: StringProperty(subtype="DIR_PATH")
    
    def execute(self, context):
        context.scene.asset_packer_props.output_dir = self.directory
        return {'FINISHED'}
    
    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

class ASSETPACKER_OT_install_packed_addons(Operator):
    """Install packed add-ons from the selected output folder (_addons or _addon)"""
    bl_idname = "assetpacker.install_packed_addons"
    bl_label = "Install Packed Add-ons"
    bl_options = {'REGISTER', 'UNDO'}

    # Let user pick a folder directly (independent from main Output selection)
    directory: StringProperty(name="Packed Folder", subtype="DIR_PATH")

    def execute(self, context):
        # Prefer the directory picked for this operator; do not depend on main panel
        out_dir = self.directory
        if not out_dir:
            self.report({'ERROR'}, "Please choose the folder that contains _addons")
            return {'CANCELLED'}

        candidates = [
            Path(out_dir) / "_addons",
            Path(out_dir) / "_addon",
        ]
        src_root = None
        for c in candidates:
            if c.exists() and c.is_dir():
                src_root = c
                break
        if not src_root:
            self.report({'ERROR'}, "No _addons folder found in output directory")
            return {'CANCELLED'}

        # Resolve user add-ons directory
        try:
            user_addons_dir = bpy.utils.user_resource('SCRIPTS', path='addons', create=True)
        except Exception as e:
            self.report({'ERROR'}, f"Cannot resolve user addons dir: {e}")
            return {'CANCELLED'}

        installed = 0
        enabled = 0
        skipped_existing = 0
        skipped_extension = 0
        errors = 0
        modules_to_enable = []

        try:
            # Build sets of already installed add-on names (from registry and disk)
            try:
                registry_mods = {m.__name__ for m in addon_utils.modules()}
            except Exception:
                registry_mods = set()
            addon_search_paths = []
            try:
                addon_search_paths = bpy.utils.script_paths("addons") or []
            except Exception:
                pass
            # Attempt to discover extension paths (best-effort; API may vary by Blender version)
            extension_paths = []
            try:
                for p in (bpy.utils.script_paths("extensions") or []):
                    extension_paths.append(p)
            except Exception:
                pass
            disk_mods = set()
            for ap in addon_search_paths:
                try:
                    for name in os.listdir(ap):
                        p = os.path.join(ap, name)
                        if os.path.isdir(p):
                            if os.path.exists(os.path.join(p, "__init__.py")):
                                disk_mods.add(name)
                        elif os.path.isfile(p) and name.lower().endswith('.py'):
                            disk_mods.add(os.path.splitext(name)[0])
                except Exception:
                    continue

            # Copy into user addons dir (skip if already installed anywhere)
            for entry in src_root.iterdir():
                try:
                    dest = Path(user_addons_dir) / entry.name
                    if entry.is_dir():
                        mod_name = entry.name
                        if (mod_name in registry_mods) or (mod_name in disk_mods) or dest.exists():
                            skipped_existing += 1
                            modules_to_enable.append(mod_name)
                            # Heuristic: treat as extension if module file path is under any extension path
                            try:
                                mod_ref = next((m for m in addon_utils.modules() if m.__name__ == mod_name), None)
                                mod_file = getattr(mod_ref, "__file__", "") if mod_ref else ""
                                mod_file_nc = os.path.normcase(mod_file)
                                if any(mod_file_nc.startswith(os.path.normcase(p) + os.sep) for p in extension_paths):
                                    skipped_extension += 1
                                    self.report({'INFO'}, f"Skipping extension add-on (will enable): {mod_name}")
                                else:
                                    self.report({'INFO'}, f"Skipping already installed add-on: {mod_name}")
                            except Exception:
                                self.report({'INFO'}, f"Skipping already installed add-on: {mod_name}")
                        else:
                            shutil.copytree(entry, dest)
                            installed += 1
                            modules_to_enable.append(mod_name)
                            self.report({'INFO'}, f"Copied add-on: {mod_name}")
                    elif entry.is_file():
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        if entry.suffix.lower() == '.py':
                            mod_name = entry.stem
                            if (mod_name in registry_mods) or (mod_name in disk_mods) or dest.exists():
                                skipped_existing += 1
                                modules_to_enable.append(mod_name)
                                try:
                                    mod_ref = next((m for m in addon_utils.modules() if m.__name__ == mod_name), None)
                                    mod_file = getattr(mod_ref, "__file__", "") if mod_ref else ""
                                    mod_file_nc = os.path.normcase(mod_file)
                                    if any(mod_file_nc.startswith(os.path.normcase(p) + os.sep) for p in extension_paths):
                                        skipped_extension += 1
                                        self.report({'INFO'}, f"Skipping extension add-on (will enable): {mod_name}")
                                    else:
                                        self.report({'INFO'}, f"Skipping already installed add-on: {mod_name}")
                                except Exception:
                                    self.report({'INFO'}, f"Skipping already installed add-on: {mod_name}")
                            else:
                                shutil.copy2(entry, dest)
                                installed += 1
                                modules_to_enable.append(mod_name)
                                self.report({'INFO'}, f"Copied add-on: {mod_name}")
                        else:
                            # Skip non .py files at top-level
                            continue
                    else:
                        continue
                except Exception as copy_err:
                    errors += 1
                    self.report({'WARNING'}, f"Copy failed for {entry.name}: {copy_err}")

            # Also load manifest to enable built-in modules (not packed)
            builtin_from_manifest = []
            try:
                manifest_path = src_root / "addons_manifest.json"
                if manifest_path.exists():
                    with open(manifest_path, "r", encoding="utf-8") as mf:
                        data = json.load(mf)
                        builtin_from_manifest = list(set(data.get("builtin_modules", []) or []))
            except Exception as e:
                self.report({'WARNING'}, f"Manifest read failed: {e}")

            # Refresh and enable
            try:
                addon_utils.modules_refresh()
            except Exception:
                pass

            # Merge built-in modules to enable
            for mod_name in builtin_from_manifest:
                if mod_name not in modules_to_enable:
                    modules_to_enable.append(mod_name)

            for mod_name in modules_to_enable:
                try:
                    # Enable only if not already enabled
                    try:
                        is_enabled, _ = addon_utils.check(mod_name)
                    except Exception:
                        is_enabled = False
                    if not is_enabled:
                        addon_utils.enable(mod_name, default_set=True, persistent=True)
                        enabled += 1
                except Exception as en_err:
                    errors += 1
                    self.report({'WARNING'}, f"Enable failed for {mod_name}: {en_err}")

            if skipped_extension:
                self.report({'INFO'}, f"Installed {installed}; Skipped (existing: {skipped_existing}, extensions: {skipped_extension}); Enabled {enabled}; Errors {errors}")
            else:
                self.report({'INFO'}, f"Installed {installed}; Skipped existing {skipped_existing}; Enabled {enabled}; Errors {errors}")
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Install failed: {e}")
            return {'CANCELLED'}

    def invoke(self, context, event):
        # Open a folder picker; user selects the packed root (that contains _addons)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}


# ==============================================================================
# USER INTERFACE & PREFERENCES
# ==============================================================================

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
    bl_idname = __name__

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

# ==============================================================================
# REGISTRATION
# ==============================================================================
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

if __name__ == "__main__":
    register()
