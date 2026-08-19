# Blender Asset Packer

<p align="center">
  <a href="https://manhhuynh.work">Website</a> •
  <a href="https://manhdesigns.gumroad.com">Gumroad</a>
</p>

*Read this in other languages: [English](#english), [Tiếng Việt](#tiếng-việt)*

---

## English

A comprehensive Blender add-on that reliably scans, collects, and packs all external assets from your scene into a single folder containing the `.blend` file. 

Designed to overcome the limitations of Blender's native "Pack Resources", this tool accurately remaps absolute/relative paths for textures, sequences, video files, HDRI environments, and correctly handles complex simulation caches (Fluid, Cloth, Alembic, VDB, Geo Nodes).

### Features

- **Packs All Assets**: Grabs all external referenced files: Image Sequences, UDIM tiles, VSE Strips, Movie Clips, Compositor Images, Background Camera plates, 3D Text Fonts, Audio/Sounds, and Light IES profiles.
- **Linked Libraries Support**: Automatically identifies external linked `.blend` files (`bpy.data.libraries`), copies them to the destination, and relinks library datablocks so complex linked assets and library overrides work seamlessly.
- **Cache Support**: Locates and grabs Fluid domains, Cloth/Physics point caches, Alembic files, and VDB volume directories.
- **Add-on Bundling**: Optionally backs up and exports your manually installed add-ons to a `_addons/` folder so the person receiving the file can install them.
- **Fail-proof Relinking**: Writes absolute matching paths instead of relying on Blender's native `make_paths_relative` function which can corrupt paths during export. 
- **Auto Dependency Update**: The newly copied `.blend` file is fully independent and ready to render on another machine or render farm.

### Installation

**For Blender 4.2+ (Extension Support)**
1. Download the latest release `.zip` file from the [Releases page](https://github.com/Manh-Huynh-PP/Blender-assets-packer/releases).
2. Open Blender > **Edit > Preferences > Get Extensions**.
3. Click the downward arrow (Install from Disk) and select the `asset_packer.zip` file.
4. Enable the extension.

**For Blender 2.80+ - 4.1 (Legacy Add-on)**
1. Download the `asset_packer.zip` file.
2. Open Blender > **Edit > Preferences > Add-ons**.
3. Click **Install...** and select the zip file.
4. Check the box to enable "Import-Export: Asset Packer".

### Usage
1. Open your 3D view and press `N` to open the Sidebar. 
2. Go to the **Asset Packer** tab.
3. Click **Select Output Directory** to choose where the self-contained folder will be created.
4. Customize settings: 
    - `Include .blend File`: Copies your current project.
    - `Relink Assets`: Edits the *copied* blend file to flawlessly point to the copied assets.
    - `Include Linked Libraries`: Copies and relinks linked external `.blend` files.
    - `Include Fonts & Sounds`: Copies and relinks 3D text font files and audio clips.
    - `Include Add-ons`: Packs a copy of any active python add-ons your project uses.
5. Click **Scan & Pack Assets**. 

---

## Tiếng Việt

Một công cụ hỗ trợ (add-on) toàn diện cho Blender giúp quét, thu thập và đóng gói tất cả các tài nguyên (assets) bên ngoài từ scene của bạn vào một thư mục duy nhất chứa file `.blend`.

Được thiết kế để khắc phục những hạn chế của tính năng "Pack Resources" mặc định trong Blender, công cụ này ánh xạ chính xác các đường dẫn tuyệt đối/tương đối cho texture, chuỗi ảnh (sequences), UDIM tiles, file video, môi trường HDRI, font chữ 3D, âm thanh, thư viện `.blend` liên kết (Link/Append), và xử lý chuẩn xác các bộ đệm mô phỏng phức tạp (Fluid, Cloth, Alembic, VDB, Geo Nodes).

### Tính năng chính

- **Đóng gói mọi tài nguyên**: Thu thập tất cả các file tham chiếu bên ngoài: Chuỗi ảnh, UDIM tiles, phân đoạn trong VSE, Movie Clip, ảnh Compositor, ảnh nền Camera, font chữ 3D Text, âm thanh, và đèn IES.
- **Hỗ trợ Linked Libraries**: Tự động nhận diện file `.blend` được liên kết ngoài (`bpy.data.libraries`), sao chép và relink chuẩn xác giúp các asset link và library overrides không bị mất liên kết khi chuyển máy.
- **Hỗ trợ thư mục Cache**: Định vị và thu thập bộ đệm Fluid, điểm đệm (point cache) cho Cloth/Vật lý, file Alembic, và thư mục thể tích (volume) VDB.
- **Đóng gói kèm Add-on**: Tùy chọn sao lưu và xuất các add-on bạn đã cài thủ công ra thư mục con `_addons/` để người nhận file có thể cài đặt dễ dàng.
- **Relink chuẩn xác 100%**: Ghi lại đường dẫn tương đối hoàn toàn chuẩn xác thay vì phụ thuộc vào hàm `make_paths_relative` vốn dễ gây lỗi đường dẫn lúc export của Blender.
- **Tự cập nhật tài nguyên độc lập**: File `.blend` mới được sao chép sẻ hoàn toàn độc lập với mọi file bên ngoài, sẵn sàng để gửi đi render trên máy khác hoặc máy chủ render farm.

### Cài đặt

**Đối với Blender 4.2+ (Hỗ trợ định dạng Extension)**
1. Tải bản mới nhất định dạng `.zip` từ mục [Releases](https://github.com/Manh-Huynh-PP/Blender-assets-packer/releases).
2. Vào Blender > **Edit > Preferences > Get Extensions**.
3. Click vào mũi tên trỏ xuống (Install from Disk) và chọn file `asset_packer.zip`.
4. Stick bật extension lên.

**Đối với Blender từ 2.80+ tới 4.1 (Add-on truyền thống)**
1. Tải file `asset_packer.zip`.
2. Mở Blender > **Edit > Preferences > Add-ons**.
3. Bấm **Install...** và chọn file zip.
4. Stick vào ô để kích hoạt "Import-Export: Asset Packer".

### Cách sử dụng
1. Mở vùng làm việc 3D (3D View), bấm phím `N` để mở thanh Sidebar. 
2. Chuyển sang thẻ **Asset Packer**.
3. Nhấp vào nút **Select Output Directory** để chọn vị trí lưu thư mục tổng hợp và đóng gói.
4. Tùy chỉnh các cài đặt sau: 
    - `Include .blend File`: Cho phép sao chép file project hiện hành của bạn.
    - `Relink Assets`: Cập nhật lại đường dẫn cho file blend *vừa được copy* để định tuyến hoàn hảo tới các tài nguyên được chép tới.
    - `Include Linked Libraries`: Sao chép và relink các file `.blend` liên kết ngoài.
    - `Include Fonts & Sounds`: Sao chép và relink font chữ 3D Text và file âm thanh.
    - `Include Add-ons`: Đóng gói một bản sao của tất cả các add-on python đang kích hoạt trong project.
5. Cuối cùng bấm **Scan & Pack Assets**. 

---

## License

This add-on is licensed under the [GPL-3.0 License](LICENSE).
