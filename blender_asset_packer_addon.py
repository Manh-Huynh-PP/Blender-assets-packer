bl_info = {
    "name": "Asset Packer",
    "author": "Manh Huynh",
    "version": (1, 6),
    "blender": (2, 80, 0),
    "location": "View3D > Sidebar > Asset Packer",
    "description": "Pack all external assets: images, sequences, camera backgrounds, HDRI environments, material textures",
    "category": "Import-Export",
}

import bpy
import os
import json
import shutil
import glob
import re
from pathlib import Path
from datetime import datetime
from bpy.props import StringProperty, BoolProperty
from bpy.types import Panel, Operator, PropertyGroup, AddonPreferences
import addon_utils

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

class ASSETPACKER_OT_scan_assets(Operator):
    """Scan and pack all external assets"""
    bl_idname = "assetpacker.scan_assets"
    bl_label = "Scan & Pack Assets"
    bl_options = {'REGISTER', 'UNDO'}
    
    def detect_image_sequence(self, filepath):
        """Detect if a file is part of an image sequence and return all files in sequence"""
        if not os.path.exists(filepath):
            return [filepath]
            
        dir_path = os.path.dirname(filepath)
        filename = os.path.basename(filepath)
        
        # Common image sequence patterns - fixed regex
        patterns = [
            r'(.+?)(\d{4,})(\.[^.]+)$',  # file.0001.ext (4+ digits)
            r'(.+?)_(\d{3,})(\.[^.]+)$',  # file_001.ext (underscore + 3+ digits)
            r'(.+?)(\d{3,})(\.[^.]+)$'    # file001.ext (3+ digits)
        ]
        
        for pattern in patterns:
            match = re.match(pattern, filename)
            if match:
                prefix = match.group(1)
                number_part = match.group(2)
                suffix = match.group(3)
                
                # Create search pattern for glob
                if '_' in pattern:  # underscore pattern
                    search_pattern = f"{prefix}_*{suffix}"
                else:
                    search_pattern = f"{prefix}*{suffix}"
                
                search_path = os.path.join(dir_path, search_pattern)
                potential_files = glob.glob(search_path)
                
                # Filter files that match the exact pattern
                sequence_files = []
                for pf in potential_files:
                    pf_name = os.path.basename(pf)
                    if re.match(pattern, pf_name):
                        sequence_files.append(pf)
                
                # If we found more than 1 file, it's a sequence
                if len(sequence_files) > 1:
                    return sorted(sequence_files)
        
        # Not a sequence, return original file
        return [filepath]
    
    def relink_assets_to_packed_file(self, blend_file_path, asset_mapping):
        """Relink all assets using Blender's built-in find missing files functionality"""
        blend_dir = os.path.dirname(blend_file_path)
        
        print(f"DEBUG: Relinking assets in {blend_file_path}")
        print(f"DEBUG: Blend directory: {blend_dir}")
        
        try:
            # Method 1: Use Blender's find_missing_files operator
            # This will automatically search in subdirectories for missing files
            print("DEBUG: Using Blender's find_missing_files...")
            
            # Set search path to the packed assets directory
            search_paths = []
            for old_path, new_path in asset_mapping.items():
                search_dir = os.path.dirname(new_path)
                if search_dir not in search_paths:
                    search_paths.append(search_dir)
            
            print(f"DEBUG: Search paths: {search_paths}")
            
            # Try to find missing files automatically
            # This operator will search in common subdirectories
            missing_files_found = 0
            
            # Override context for file operations
            with bpy.context.temp_override():
                try:
                    # Find missing files - this will look in current directory and subdirectories
                    result = bpy.ops.file.find_missing_files(
                        find_all=True,
                        directory=blend_dir
                    )
                    if result == {'FINISHED'}:
                        print("DEBUG: find_missing_files completed successfully")
                        missing_files_found += 1
                    else:
                        print(f"DEBUG: find_missing_files result: {result}")
                except Exception as e:
                    print(f"DEBUG: find_missing_files failed: {e}")
            
            # Method 2: If find_missing_files doesn't work perfectly, 
            # manually update search paths and try again
            if missing_files_found == 0:
                print("DEBUG: Trying manual search path method...")
                
                # Add search paths to Blender's file search paths
                for search_path in search_paths:
                    try:
                        # Use file.select_all and file.find_missing_files with specific directory
                        with bpy.context.temp_override():
                            bpy.ops.file.find_missing_files(directory=search_path)
                        print(f"DEBUG: Searched in: {search_path}")
                    except Exception as e:
                        print(f"DEBUG: Manual search failed for {search_path}: {e}")
            
            # Method 3: Make all paths relative to the blend file
            try:
                print("DEBUG: Making paths relative...")
                with bpy.context.temp_override():
                    result = bpy.ops.file.make_paths_relative()
                    print(f"DEBUG: make_paths_relative result: {result}")
            except Exception as e:
                print(f"DEBUG: make_paths_relative failed: {e}")
            
            # Count how many assets are now properly linked
            relink_count = 0
            missing_count = 0
            
            # Helper: resolve new packed path for an original absolute path
            def _resolve_new_path(old_abs_path: str):
                # Normalize for case-insensitive lookup on Windows
                old_abs_nc = os.path.normcase(old_abs_path)
                # Exact match first
                if old_abs_nc in asset_mapping:
                    cand = asset_mapping[old_abs_nc]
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
                    if img.filepath.startswith("//"):
                        # Relative path - check if file exists
                        abs_path = bpy.path.abspath(img.filepath)
                        if os.path.exists(abs_path):
                            relink_count += 1
                            print(f"RELINK SUCCESS: {img.name} → {img.filepath}")
                        else:
                            missing_count += 1
                            print(f"RELINK MISSING: {img.name} → {img.filepath}")
                    else:
                        # Still absolute path - try to make relative if file exists in packed location
                        old_abs = os.path.abspath(bpy.path.abspath(img.filepath))
                        new_mapped = _resolve_new_path(old_abs)
                        if new_mapped:
                            try:
                                rel_path = os.path.relpath(new_mapped, blend_dir)
                                img.filepath = "//" + rel_path.replace("\\", "/")
                                relink_count += 1
                                print(f"MANUAL RELINK: {img.name} → {img.filepath}")
                            except Exception as e:
                                print(f"MANUAL RELINK ERROR: {e}")
            
            # Check movie clips
            for clip in getattr(bpy.data, 'movieclips', []):
                if clip.filepath:
                    if clip.filepath.startswith("//"):
                        abs_path = bpy.path.abspath(clip.filepath)
                        if os.path.exists(abs_path):
                            relink_count += 1
                            print(f"RELINK CLIP SUCCESS: {clip.name} → {clip.filepath}")
                        else:
                            missing_count += 1
                            print(f"RELINK CLIP MISSING: {clip.name} → {clip.filepath}")
                    else:
                        old_abs = os.path.abspath(bpy.path.abspath(clip.filepath))
                        new_mapped = _resolve_new_path(old_abs)
                        if new_mapped:
                            try:
                                rel_path = os.path.relpath(new_mapped, blend_dir)
                                clip.filepath = "//" + rel_path.replace("\\", "/")
                                relink_count += 1
                                print(f"MANUAL RELINK CLIP: {clip.name} → {clip.filepath}")
                            except Exception as e:
                                print(f"MANUAL RELINK CLIP ERROR: {e}")
            
            # Check camera background images and videos
            for camera in bpy.data.cameras:
                if hasattr(camera, 'background_images'):
                    for bg_img in camera.background_images:
                        if bg_img.image and not bg_img.image.packed_file and bg_img.image.filepath:
                            if bg_img.image.filepath.startswith("//"):
                                abs_path = bpy.path.abspath(bg_img.image.filepath)
                                if os.path.exists(abs_path):
                                    relink_count += 1
                                    print(f"RELINK CAMERA BG SUCCESS: {bg_img.image.name} → {bg_img.image.filepath}")
                                else:
                                    missing_count += 1
                                    print(f"RELINK CAMERA BG MISSING: {bg_img.image.name} → {bg_img.image.filepath}")
                            else:
                                old_abs = os.path.abspath(bpy.path.abspath(bg_img.image.filepath))
                                new_mapped = _resolve_new_path(old_abs)
                                if new_mapped:
                                    try:
                                        rel_path = os.path.relpath(new_mapped, blend_dir)
                                        bg_img.image.filepath = "//" + rel_path.replace("\\", "/")
                                        relink_count += 1
                                        print(f"MANUAL RELINK CAMERA BG: {bg_img.image.name} → {bg_img.image.filepath}")
                                    except Exception as e:
                                        print(f"MANUAL RELINK CAMERA BG ERROR: {e}")
                
                # Check for camera background clips/videos (newer Blender versions)
                if hasattr(camera, 'background_clips'):
                    for bg_clip in camera.background_clips:
                        if bg_clip.clip and bg_clip.clip.filepath:
                            if bg_clip.clip.filepath.startswith("//"):
                                abs_path = bpy.path.abspath(bg_clip.clip.filepath)
                                if os.path.exists(abs_path):
                                    relink_count += 1
                                    print(f"RELINK CAMERA CLIP SUCCESS: {bg_clip.clip.name} → {bg_clip.clip.filepath}")
                                else:
                                    missing_count += 1
                                    print(f"RELINK CAMERA CLIP MISSING: {bg_clip.clip.name} → {bg_clip.clip.filepath}")
                            else:
                                old_abs = os.path.abspath(bpy.path.abspath(bg_clip.clip.filepath))
                                new_mapped = _resolve_new_path(old_abs)
                                if new_mapped:
                                    try:
                                        rel_path = os.path.relpath(new_mapped, blend_dir)
                                        bg_clip.clip.filepath = "//" + rel_path.replace("\\", "/")
                                        relink_count += 1
                                        print(f"MANUAL RELINK CAMERA CLIP: {bg_clip.clip.name} → {bg_clip.clip.filepath}")
                                    except Exception as e:
                                        print(f"MANUAL RELINK CAMERA CLIP ERROR: {e}")
            
            # Check world environment textures
            for world in bpy.data.worlds:
                if world.node_tree:
                    for node in world.node_tree.nodes:
                        if node.type == 'TEX_ENVIRONMENT' and hasattr(node, 'image'):
                            if node.image and not node.image.packed_file and node.image.filepath:
                                if node.image.filepath.startswith("//"):
                                    abs_path = bpy.path.abspath(node.image.filepath)
                                    if os.path.exists(abs_path):
                                        relink_count += 1
                                        print(f"RELINK WORLD ENV SUCCESS: {node.image.name} → {node.image.filepath}")
                                    else:
                                        missing_count += 1
                                        print(f"RELINK WORLD ENV MISSING: {node.image.name} → {node.image.filepath}")
            
            # Check material texture nodes
            for material in bpy.data.materials:
                if material.node_tree:
                    for node in material.node_tree.nodes:
                        if node.type == 'TEX_IMAGE' and hasattr(node, 'image'):
                            if node.image and not node.image.packed_file and node.image.filepath:
                                if node.image.filepath.startswith("//"):
                                    abs_path = bpy.path.abspath(node.image.filepath)
                                    if os.path.exists(abs_path):
                                        relink_count += 1
                                        print(f"RELINK MATERIAL TEX SUCCESS: {node.image.name} → {node.image.filepath}")
                                    else:
                                        missing_count += 1
                                        print(f"RELINK MATERIAL TEX MISSING: {node.image.name} → {node.image.filepath}")
                                else:
                                    old_abs = os.path.abspath(bpy.path.abspath(node.image.filepath))
                                    new_mapped = _resolve_new_path(old_abs)
                                    if new_mapped:
                                        try:
                                            rel_path = os.path.relpath(new_mapped, blend_dir)
                                            node.image.filepath = "//" + rel_path.replace("\\", "/")
                                            relink_count += 1
                                            print(f"MANUAL RELINK MATERIAL TEX: {node.image.name} → {node.image.filepath}")
                                        except Exception as e:
                                            print(f"MANUAL RELINK MATERIAL TEX ERROR: {e}")
                        
                        # Check for movie texture nodes (newer Blender versions)
                        elif node.type == 'TEX_MOVIE' and hasattr(node, 'movie'):
                            if node.movie and node.movie.filepath:
                                if node.movie.filepath.startswith("//"):
                                    abs_path = bpy.path.abspath(node.movie.filepath)
                                    if os.path.exists(abs_path):
                                        relink_count += 1
                                        print(f"RELINK MATERIAL MOVIE SUCCESS: {node.movie.name} → {node.movie.filepath}")
                                    else:
                                        missing_count += 1
                                        print(f"RELINK MATERIAL MOVIE MISSING: {node.movie.name} → {node.movie.filepath}")
                                else:
                                    old_abs = os.path.abspath(bpy.path.abspath(node.movie.filepath))
                                    new_mapped = _resolve_new_path(old_abs)
                                    if new_mapped:
                                        try:
                                            rel_path = os.path.relpath(new_mapped, blend_dir)
                                            node.movie.filepath = "//" + rel_path.replace("\\", "/")
                                            relink_count += 1
                                            print(f"MANUAL RELINK MATERIAL MOVIE: {node.movie.name} → {node.movie.filepath}")
                                        except Exception as e:
                                            print(f"MANUAL RELINK MATERIAL MOVIE ERROR: {e}")
            
            # Check Video Sequence Editor strips (safe across versions)
            vse_strips = get_vse_sequences(bpy.context.scene)
            if vse_strips:
                for strip in vse_strips:
                    if hasattr(strip, 'filepath') and strip.filepath:
                        if strip.filepath.startswith("//"):
                            abs_path = bpy.path.abspath(strip.filepath)
                            if os.path.exists(abs_path):
                                relink_count += 1
                                print(f"RELINK VSE SUCCESS: {strip.name} → {strip.filepath}")
                            else:
                                missing_count += 1
                                print(f"RELINK VSE MISSING: {strip.name} → {strip.filepath}")
                        else:
                            old_abs = os.path.abspath(bpy.path.abspath(strip.filepath))
                            new_mapped = _resolve_new_path(old_abs)
                            if new_mapped:
                                try:
                                    rel_path = os.path.relpath(new_mapped, blend_dir)
                                    strip.filepath = "//" + rel_path.replace("\\", "/")
                                    relink_count += 1
                                    print(f"MANUAL RELINK VSE: {strip.name} → {strip.filepath}")
                                except Exception as e:
                                    print(f"MANUAL RELINK VSE ERROR: {e}")
                    
                    # Check for image strips with directory (image sequences)
                    elif hasattr(strip, 'directory') and strip.directory:
                        if strip.directory.startswith("//"):
                            abs_path = bpy.path.abspath(strip.directory)
                            if os.path.exists(abs_path):
                                relink_count += 1
                                print(f"RELINK VSE DIR SUCCESS: {strip.name} → {strip.directory}")
                            else:
                                missing_count += 1
                                print(f"RELINK VSE DIR MISSING: {strip.name} → {strip.directory}")
                        else:
                            # Still absolute path - try to make relative if directory exists in packed location
                            old_abs = os.path.abspath(bpy.path.abspath(strip.directory))
                            for old_mapped, new_mapped in asset_mapping.items():
                                new_dir = os.path.dirname(new_mapped)
                                if (old_abs == os.path.dirname(old_mapped) and 
                                    os.path.exists(new_dir)):
                                    try:
                                        rel_path = os.path.relpath(new_dir, blend_dir)
                                        strip.directory = "//" + rel_path.replace("\\", "/") + "/"
                                        relink_count += 1
                                        print(f"MANUAL RELINK VSE DIR: {strip.name} → {strip.directory}")
                                        break
                                    except Exception as e:
                                        print(f"MANUAL RELINK VSE DIR ERROR: {e}")
            
            # Check Compositor nodes (safe for Blender 5.0)
            comp_tree = get_compositor_tree()
            if comp_tree:
                for node in comp_tree.nodes:
                    if node.type == 'IMAGE' and hasattr(node, 'image'):
                        if node.image and not node.image.packed_file and node.image.filepath:
                            if node.image.filepath.startswith("//"):
                                abs_path = bpy.path.abspath(node.image.filepath)
                                if os.path.exists(abs_path):
                                    relink_count += 1
                                    print(f"RELINK COMP IMAGE SUCCESS: {node.image.name} → {node.image.filepath}")
                                else:
                                    missing_count += 1
                                    print(f"RELINK COMP IMAGE MISSING: {node.image.name} → {node.image.filepath}")
                            else:
                                old_abs = os.path.abspath(bpy.path.abspath(node.image.filepath))
                                new_mapped = _resolve_new_path(old_abs)
                                if new_mapped:
                                    try:
                                        rel_path = os.path.relpath(new_mapped, blend_dir)
                                        node.image.filepath = "//" + rel_path.replace("\\", "/")
                                        relink_count += 1
                                        print(f"MANUAL RELINK COMP IMAGE: {node.image.name} → {node.image.filepath}")
                                    except Exception as e:
                                        print(f"MANUAL RELINK COMP IMAGE ERROR: {e}")
                    
                    elif node.type == 'MOVIE_CLIP' and hasattr(node, 'clip'):
                        if node.clip and node.clip.filepath:
                            if node.clip.filepath.startswith("//"):
                                abs_path = bpy.path.abspath(node.clip.filepath)
                                if os.path.exists(abs_path):
                                    relink_count += 1
                                    print(f"RELINK COMP CLIP SUCCESS: {node.clip.name} → {node.clip.filepath}")
                                else:
                                    missing_count += 1
                                    print(f"RELINK COMP CLIP MISSING: {node.clip.name} → {node.clip.filepath}")
                            else:
                                old_abs = os.path.abspath(bpy.path.abspath(node.clip.filepath))
                                new_mapped = _resolve_new_path(old_abs)
                                if new_mapped:
                                    try:
                                        rel_path = os.path.relpath(new_mapped, blend_dir)
                                        node.clip.filepath = "//" + rel_path.replace("\\", "/")
                                        relink_count += 1
                                        print(f"MANUAL RELINK COMP CLIP: {node.clip.name} → {node.clip.filepath}")
                                    except Exception as e:
                                        print(f"MANUAL RELINK COMP CLIP ERROR: {e}")
            
            print(f"DEBUG: Total relinked: {relink_count}, Missing: {missing_count}")
            print(f"DEBUG: Breakdown - Images: data.images, Camera BGs, World Envs, Material Textures")
            return relink_count
            
        except Exception as e:
            print(f"RELINK ERROR: {e}")
            return 0
    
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
        
        # Create output directory
        os.makedirs(props.output_dir, exist_ok=True)
        
        # Initialize counters and lists
        assets = {"images": [], "videos": [], "other": [], "sequences": []}
        copied = 0
        missing = 0
        
        # Start progress
        wm = context.window_manager
        wm.progress_begin(0, 100)
        
        try:
            # Scan all images
            self.report({'INFO'}, "Scanning image assets...")
            wm.progress_update(10)
            
            def norm_path(p): 
                return os.path.abspath(bpy.path.abspath(p))
            
            for img in bpy.data.images:
                if not img.packed_file and img.filepath:
                    path = norm_path(img.filepath)
                    ext = os.path.splitext(path)[1].lower()
                    
                    if ext in ['.png', '.jpg', '.jpeg', '.tif', '.tga', '.exr', '.dpx', '.cin', '.hdr']:
                        # Check if it's part of an image sequence
                        sequence_files = self.detect_image_sequence(path)
                        
                        if len(sequence_files) > 1:
                            # It's a sequence - add all files
                            assets['sequences'].extend(sequence_files)
                            self.report({'INFO'}, f"Found image sequence: {len(sequence_files)} files starting with {os.path.basename(sequence_files[0])}")
                            print(f"DEBUG: Image sequence detected for {path}")
                            print(f"DEBUG: Found {len(sequence_files)} files in sequence")
                        else:
                            # Single image
                            assets['images'].append(path)
                            print(f"DEBUG: Single image: {path}")
                            
                    elif ext in ['.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v']:
                        assets['videos'].append(path)
                    else:
                        assets['other'].append(path)
            
            # Remove duplicates from sequences
            assets['sequences'] = list(set(assets['sequences']))
            
            # Scan movie clips
            self.report({'INFO'}, "Scanning movie clips...")
            for clip in getattr(bpy.data, 'movieclips', []):
                if clip.filepath:
                    path = norm_path(clip.filepath)
                    ext = os.path.splitext(path)[1].lower()
                    
                    if ext in ['.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v', '.flv', '.wmv']:
                        assets['videos'].append(path)
                        print(f"DEBUG: Movie clip: {path}")
                    elif ext in ['.png', '.jpg', '.jpeg', '.tif', '.tga', '.exr', '.dpx', '.cin', '.hdr']:
                        # Check if it's part of an image sequence
                        sequence_files = self.detect_image_sequence(path)
                        
                        if len(sequence_files) > 1:
                            assets['sequences'].extend(sequence_files)
                            self.report({'INFO'}, f"Found movie clip sequence: {len(sequence_files)} files")
                            print(f"DEBUG: Movie clip sequence detected for {path}")
                        else:
                            assets['images'].append(path)
                            print(f"DEBUG: Movie clip image: {path}")
                    else:
                        assets['other'].append(path)
            
            # Scan camera background images
            self.report({'INFO'}, "Scanning camera background images...")
            for camera in bpy.data.cameras:
                if hasattr(camera, 'background_images'):
                    for bg_img in camera.background_images:
                        if bg_img.image and not bg_img.image.packed_file and bg_img.image.filepath:
                            path = norm_path(bg_img.image.filepath)
                            ext = os.path.splitext(path)[1].lower()
                            
                            if ext in ['.png', '.jpg', '.jpeg', '.tif', '.tga', '.exr', '.dpx', '.cin', '.hdr']:
                                # Check if it's part of an image sequence
                                sequence_files = self.detect_image_sequence(path)
                                
                                if len(sequence_files) > 1:
                                    assets['sequences'].extend(sequence_files)
                                    self.report({'INFO'}, f"Found camera background sequence: {len(sequence_files)} files")
                                    print(f"DEBUG: Camera background sequence detected for {path}")
                                else:
                                    assets['images'].append(path)
                                    print(f"DEBUG: Camera background image: {path}")
                            elif ext in ['.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v', '.flv', '.wmv']:
                                assets['videos'].append(path)
                                print(f"DEBUG: Camera background video: {path}")
                            else:
                                assets['other'].append(path)
                
                # Check for camera background clips/videos (newer Blender versions)
                if hasattr(camera, 'background_clips'):
                    for bg_clip in camera.background_clips:
                        if bg_clip.clip and bg_clip.clip.filepath:
                            path = norm_path(bg_clip.clip.filepath)
                            ext = os.path.splitext(path)[1].lower()
                            
                            if ext in ['.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v', '.flv', '.wmv']:
                                assets['videos'].append(path)
                                print(f"DEBUG: Camera background clip: {path}")
                            elif ext in ['.png', '.jpg', '.jpeg', '.tif', '.tga', '.exr', '.dpx', '.cin', '.hdr']:
                                # Check if it's part of an image sequence
                                sequence_files = self.detect_image_sequence(path)
                                
                                if len(sequence_files) > 1:
                                    assets['sequences'].extend(sequence_files)
                                    self.report({'INFO'}, f"Found camera clip sequence: {len(sequence_files)} files")
                                    print(f"DEBUG: Camera clip sequence detected for {path}")
                                else:
                                    assets['images'].append(path)
                                    print(f"DEBUG: Camera clip image: {path}")
                            else:
                                assets['other'].append(path)
            
            # Scan world background images (HDRI environments)
            self.report({'INFO'}, "Scanning world environments...")
            for world in bpy.data.worlds:
                if world.node_tree:
                    for node in world.node_tree.nodes:
                        if node.type == 'TEX_ENVIRONMENT' and hasattr(node, 'image'):
                            if node.image and not node.image.packed_file and node.image.filepath:
                                path = norm_path(node.image.filepath)
                                ext = os.path.splitext(path)[1].lower()
                                
                                if ext in ['.png', '.jpg', '.jpeg', '.tif', '.tga', '.exr', '.dpx', '.cin', '.hdr']:
                                    assets['images'].append(path)
                                    print(f"DEBUG: World environment image: {path}")
                                else:
                                    assets['other'].append(path)
            
            # Scan material node textures
            self.report({'INFO'}, "Scanning material textures...")
            for material in bpy.data.materials:
                if material.node_tree:
                    for node in material.node_tree.nodes:
                        if node.type == 'TEX_IMAGE' and hasattr(node, 'image'):
                            if node.image and not node.image.packed_file and node.image.filepath:
                                path = norm_path(node.image.filepath)
                                ext = os.path.splitext(path)[1].lower()
                                
                                if ext in ['.png', '.jpg', '.jpeg', '.tif', '.tga', '.exr', '.dpx', '.cin', '.hdr']:
                                    # Check if it's part of an image sequence
                                    sequence_files = self.detect_image_sequence(path)
                                    
                                    if len(sequence_files) > 1:
                                        assets['sequences'].extend(sequence_files)
                                        self.report({'INFO'}, f"Found material texture sequence: {len(sequence_files)} files")
                                        print(f"DEBUG: Material texture sequence detected for {path}")
                                    else:
                                        assets['images'].append(path)
                                        print(f"DEBUG: Material texture: {path}")
                                elif ext in ['.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v', '.flv', '.wmv']:
                                    assets['videos'].append(path)
                                    print(f"DEBUG: Material video texture: {path}")
                                else:
                                    assets['other'].append(path)
                        
                        # Check for movie texture nodes (newer Blender versions)
                        elif node.type == 'TEX_MOVIE' and hasattr(node, 'movie'):
                            if node.movie and node.movie.filepath:
                                path = norm_path(node.movie.filepath)
                                ext = os.path.splitext(path)[1].lower()
                                
                                if ext in ['.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v', '.flv', '.wmv']:
                                    assets['videos'].append(path)
                                    print(f"DEBUG: Material movie texture: {path}")
                                else:
                                    assets['other'].append(path)
            
            wm.progress_update(30)

            # Optionally scan enabled Blender add-ons
            addons_modules = []   # list of (module_name, root_path, is_package)
            addon_files = []      # list of (module_name, root_path, src_file) - only non built-in
            builtin_modules = set()  # set of built-in enabled addon module names (skipped from packing)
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
            
            # Scan Video Sequence Editor strips (safe across versions)
            self.report({'INFO'}, "Scanning Video Sequence Editor...")
            vse_strips = get_vse_sequences(bpy.context.scene)
            if vse_strips:
                for strip in vse_strips:
                    if hasattr(strip, 'filepath') and strip.filepath:
                        path = norm_path(strip.filepath)
                        ext = os.path.splitext(path)[1].lower()
                        
                        if ext in ['.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v', '.flv', '.wmv']:
                            assets['videos'].append(path)
                            print(f"DEBUG: VSE video strip: {path}")
                        elif ext in ['.png', '.jpg', '.jpeg', '.tif', '.tga', '.exr', '.dpx', '.cin', '.hdr']:
                            # Check if it's part of an image sequence
                            sequence_files = self.detect_image_sequence(path)
                            
                            if len(sequence_files) > 1:
                                assets['sequences'].extend(sequence_files)
                                self.report({'INFO'}, f"Found VSE image sequence: {len(sequence_files)} files")
                                print(f"DEBUG: VSE sequence detected for {path}")
                            else:
                                assets['images'].append(path)
                                print(f"DEBUG: VSE image strip: {path}")
                        else:
                            assets['other'].append(path)
                    
                    # Check for image strips with directory (image sequences)
                    elif hasattr(strip, 'directory') and strip.directory:
                        if hasattr(strip, 'elements'):
                            for element in strip.elements:
                                if hasattr(element, 'filename') and element.filename:
                                    path = os.path.join(norm_path(strip.directory), element.filename)
                                    if os.path.exists(path):
                                        ext = os.path.splitext(path)[1].lower()
                                        
                                        if ext in ['.png', '.jpg', '.jpeg', '.tif', '.tga', '.exr', '.dpx', '.cin', '.hdr']:
                                            assets['sequences'].append(path)
                                            print(f"DEBUG: VSE sequence element: {path}")
            
            # Scan Compositor nodes (safe for Blender 5.0)
            self.report({'INFO'}, "Scanning Compositor nodes...")
            comp_tree = get_compositor_tree()
            if comp_tree:
                for node in comp_tree.nodes:
                    if node.type == 'IMAGE' and hasattr(node, 'image'):
                        if node.image and not node.image.packed_file and node.image.filepath:
                            path = norm_path(node.image.filepath)
                            ext = os.path.splitext(path)[1].lower()
                            
                            if ext in ['.png', '.jpg', '.jpeg', '.tif', '.tga', '.exr', '.dpx', '.cin', '.hdr']:
                                # Check if it's part of an image sequence
                                sequence_files = self.detect_image_sequence(path)
                                
                                if len(sequence_files) > 1:
                                    assets['sequences'].extend(sequence_files)
                                    self.report({'INFO'}, f"Found compositor sequence: {len(sequence_files)} files")
                                    print(f"DEBUG: Compositor sequence detected for {path}")
                                else:
                                    assets['images'].append(path)
                                    print(f"DEBUG: Compositor image: {path}")
                            elif ext in ['.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v', '.flv', '.wmv']:
                                assets['videos'].append(path)
                                print(f"DEBUG: Compositor video: {path}")
                            else:
                                assets['other'].append(path)
                    
                    elif node.type == 'MOVIE_CLIP' and hasattr(node, 'clip'):
                        if node.clip and node.clip.filepath:
                            path = norm_path(node.clip.filepath)
                            ext = os.path.splitext(path)[1].lower()
                            
                            if ext in ['.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v', '.flv', '.wmv']:
                                assets['videos'].append(path)
                                print(f"DEBUG: Compositor movie clip: {path}")
                            elif ext in ['.png', '.jpg', '.jpeg', '.tif', '.tga', '.exr', '.dpx', '.cin', '.hdr']:
                                # Check if it's part of an image sequence
                                sequence_files = self.detect_image_sequence(path)
                                
                                if len(sequence_files) > 1:
                                    assets['sequences'].extend(sequence_files)
                                    self.report({'INFO'}, f"Found compositor clip sequence: {len(sequence_files)} files")
                                    print(f"DEBUG: Compositor clip sequence detected for {path}")
                                else:
                                    assets['images'].append(path)
                                    print(f"DEBUG: Compositor clip image: {path}")
                            else:
                                assets['other'].append(path)
            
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
            all_files = assets.get("images", []) + assets.get("videos", []) + assets.get("other", []) + assets.get("sequences", [])
            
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
                    shutil.copy2(src, dest)
                    copied += 1
                    log_lines.append(f"[OK] {src}  →  {dest}")
                    
                    # Track mapping for relinking (normalize case on Windows)
                    asset_mapping[os.path.normcase(src)] = str(dest)
                    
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
                    
                    # Relink assets in the copied file
                    relink_count = self.relink_assets_to_packed_file(blend_dest, asset_mapping)
                    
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
            log_lines.append(f"     (includes: texture sequences, camera background sequences, VSE sequences, compositor sequences)")
            log_lines.append(f"   • Videos: {len(assets.get('videos', []))}")
            log_lines.append(f"     (includes: movie clips, camera background videos, material videos, VSE videos, compositor videos)")
            log_lines.append(f"   • Other Files: {len(assets.get('other', []))}")
            if props.include_addons:
                builtin_count = len(builtin_modules) if 'builtin_modules' in locals() else 0
                copied_mod_count = len(copied_modules) if 'copied_modules' in locals() else 0
                log_lines.append(f"   • Add-ons: {len(addons_modules)} modules → Copied modules: {copied_mod_count}, Built-in skipped: {builtin_count}")
            log_lines.append(f"✅ Copied: {copied}/{len(all_files)} | ⚠️ Missing: {missing}")
            if props.relink_assets:
                log_lines.append(f"🔗 Assets Relinked: {relink_count}")
            
            with open(log_path, "w", encoding="utf-8") as logf:
                logf.write("\\n".join(log_lines))
            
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
            
            self.report({'INFO'}, f"✅ Packed {copied}/{len(all_files)} assets")
            self.report({'INFO'}, f"📸 Images: {images_count} | 🎞️ Sequences: {sequences_count}")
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
                    layout.label(text=f"Copied: {copied}/{len(all_files)} assets")
                    layout.label(text=f"Images: {images_count} | Sequences: {sequences_count}")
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
        box.prop(props, "include_addons")
        
        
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
        col.label(text="• All external images (with sequences)")
        col.label(text="• Camera background images & videos")
        col.label(text="• Movie clips & video strips")
        col.label(text="• World environment (HDRI)")
        col.label(text="• Material node textures & videos")
        col.label(text="• Video Sequence Editor assets")
        col.label(text="• Compositor node assets")
        col.label(text="• Other linked assets")
        col.label(text="• Enabled Blender add-ons (optional)")
        
        layout.separator()
        tip = layout.box()
        tip.label(text="Notes:", icon='DOT')
        tip.label(text="• Image sequences are detected by common numbering patterns (e.g. file_0001, file0001)")
        tip.label(text="• Relinking updates paths to relative in the copied .blend file (if enabled)")
        tip.label(text="• Add-ons are copied into _addons/ and are not relinked")

# Registration
classes = [
    AssetPackerProperties,
    ASSETPACKER_OT_scan_assets,
    ASSETPACKER_OT_select_output_dir,
    ASSETPACKER_OT_install_packed_addons,
    ASSETPACKER_PT_main_panel,
    ASSETPACKER_PT_install_panel,
    ASSETPACKER_AddonPreferences,
]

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