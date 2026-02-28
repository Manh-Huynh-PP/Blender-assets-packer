# Blender Asset Packer

A comprehensive Blender add-on that reliably scans, collects, and packs all external assets from your scene into a single folder containing the `.blend` file. 

Designed to overcome the limitations of Blender's native "Pack Resources", this tool accurately remaps absolute/relative paths for textures, sequences, video files, HDRI environments, and correctly handles complex simulation caches (Fluid, Cloth, Alembic, VDB, Geo Nodes).

## Features

- **Packs All Assets**: Grabs all external referenced files: Image Sequences, VSE Strips, Movie Clips, Compositor Images, Background Camera plates.
- **Cache Support**: Locates and grabs Fluid domains, Cloth/Physics point caches, Alembic files, and VDB volume directories.
- **Add-on Bundling**: Optionally backs up and exports your manually installed add-ons to a `_addons/` folder so the person receiving the file can install them.
- **Fail-proof Relinking**: Writes absolute matching paths instead of relying on Blender's native `make_paths_relative` function which can corrupt paths during export. 
- **Auto Dependency Update**: The newly copied `.blend` file is fully independent and ready to render on another machine or render farm.

## Installation

### For Blender 4.2+ (Extension Support)
1. Download the latest release `.zip` file from the [Releases page](#).
2. Open Blender > **Edit > Preferences > Get Extensions**.
3. Click the downward arrow (Install from Disk) and select the `asset_packer.zip` file.
4. Enable the extension.

### For Blender 2.80+ - 4.1 (Legacy Add-on)
1. Download the `asset_packer.zip` file.
2. Open Blender > **Edit > Preferences > Add-ons**.
3. Click **Install...** and select the zip file.
4. Check the box to enable "Import-Export: Asset Packer".

## Usage
1. Open your 3D view and press `N` to open the Sidebar. 
2. Go to the **Asset Packer** tab.
3. Click **Select Output Directory** to choose where the self-contained folder will be created.
4. Customize settings: 
    - `Include .blend File`: Copies your current project.
    - `Relink Assets`: Edits the *copied* blend file to flawlessly point to the copied assets.
    - `Include Add-ons`: Packs a copy of any active python add-ons your project uses.
5. Click **Scan & Pack Assets**. 

## License

This add-on is licensed under the [GPL-3.0 License](LICENSE).
