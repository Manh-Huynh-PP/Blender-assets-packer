import bpy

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

