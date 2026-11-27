# Zuno CAD MCP Server (`mcp_zunocad`)

**Model Context Protocol (MCP) Server toàn diện kết nối các hệ thống AI (Antigravity, Claude Desktop, Cursor, VS Code Copilot) với phần mềm Photron 図脳RAPID CAD (Zuno CAD / `.zsd` / `.zsdx`) thông qua Windows OLE/COM Automation (`zwDrawCAD.Application`).**

---

## 1. Giới thiệu Tổng quan

`mcp_zunocad` là một máy chủ giao thức **Model Context Protocol (MCP)** độc lập được thiết kế để trao quyền cho các tác nhân AI (AI Agents / LLMs) khả năng đọc hiểu, truy vấn, vẽ mới, chỉnh sửa hình học, quản lý chú thích/kích thước, kiểm tra BOM/Cross-Reference và xuất bản vẽ PDF trực tiếp trên phần mềm **Photron 図脳RAPID CAD (Zuno CAD)**.

### Điểm nổi bật về Kiến trúc Kỹ thuật
- **Bộ điều phối Luồng đơn STA (`STAWorker`)**: Giải quyết triệt để xung đột giữa vòng lặp sự kiện bất đồng bộ (`asyncio` của `FastMCP`) và mô hình **Single-Threaded Apartment (STA)** của Windows COM (`pythoncom.CoInitialize()`), loại bỏ hoàn toàn lỗi `RPC_E_WRONG_THREAD (0x8001010E)`.
- **Vòng đời Giao dịch Thực thể An toàn (`Edit` ➔ `Validate` ➔ `Edit=False`)**: Tuân thủ nghiêm ngặt cơ chế khóa thực thể của `DrawCAD.tlb`, kết hợp tự động sao lưu `.bak` và hoàn tác (rollback) tức thì khi có ngoại lệ.
- **Tương thích Đa Phiên bản Zuno CAD (`DISPID` Direct Invocation)**: Gọi trực tiếp qua bảng `DISPID` (`2049` Close, `2050` Save, `2051` SaveAs, `2066` ChangeDataBase) và con trỏ `VARIANT(VT_BYREF | VT_I4)` để vượt qua giới hạn thiếu thông tin TypeInfo ở một số bản dựng RapidCAD.
- **8 Phân hệ Công cụ (46 Tools) + Khả năng Phản xạ COM Động (`Introspection & Dynamic Scripting`)**: Bao phủ cả các tác vụ chuẩn hóa lẫn khả năng tự động dò tìm và gọi bất kỳ phương thức nào trong `DrawCAD.tlb`.

---

## 2. Cấu trúc Thư mục Dự án

```text
D:\Git\Tool\mcp_zunocad\
├── pyproject.toml                          # Cấu hình đóng gói Python package & dependencies
├── mcp_config.example.json                 # Mẫu cấu hình kết nối cho AI Clients
├── README.md                               # Tài liệu hướng dẫn cài đặt và sử dụng
├── src/
│   └── mcp_zunocad/
│       ├── __init__.py
│       ├── server.py                       # Điểm vào FastMCP Server & đăng ký 8 nhóm Tools
│       ├── core/
│       │   ├── __init__.py
│       │   ├── exceptions.py               # Hệ thống ngoại lệ chuẩn hóa cho AI
│       │   ├── models.py                   # Pydantic schemas (Point2D, BoundingBox, EntitySummary...)
│       │   ├── sta_worker.py               # Bộ điều phối STA Thread Queue (CoInitialize)
│       │   ├── safety.py                   # Tự động sao lưu (.bak) & giao dịch Edit/Validate
│       │   ├── tlb_inspector.py            # Bộ dò tìm & phản xạ Type Library (DrawCAD.tlb)
│       │   └── com_driver.py               # COM Driver trung tâm giao tiếp zwDrawCAD.Application
│       └── tools/
│           ├── __init__.py
│           ├── document_tools.py           # Nhóm 1: Quản lý bản vẽ (Open, Save, SaveAs, Close, PDF)
│           ├── structure_tools.py          # Nhóm 2: Quản lý Sheet (DataBase), Layer, Viewport
│           ├── geometry_tools.py           # Nhóm 3: Vẽ hình học 2D (Line, Polyline, Circle, Arc, Hatch...)
│           ├── annotation_tools.py         # Nhóm 4: Văn bản (TextData), Tìm/Thay thế, Kích thước, Leader
│           ├── modify_tools.py             # Nhóm 5: Biến đổi (Move, Copy, Rotate, Scale, Delete, Group)
│           ├── query_tools.py              # Nhóm 6: Truy vấn thực thể, Đo lường, Bóc tách BOM & XRef
│           └── scripting_tools.py          # Nhóm 7: Phản xạ COM, Gọi DISPID thô & Thực thi Script STA
│           ├── zsdx_automation_tools.py    # Nhóm 8: Vẽ hàng loạt, Tìm/Thay thế nhiều file, XRef, PDF
│           └── pdf_external.py             # Trích xuất trang PDF vector
└── tests/
    ├── __init__.py
    ├── test_sta_worker.py                  # Unit test luồng STA & đồng bộ hóa hàng đợi
    ├── test_models_and_safety.py           # Unit test Pydantic models & cơ chế Backup/Rollback
    ├── test_mcp_protocol.py                # Test giao thức MCP (cần cài SDK mcp)
    ├── test_tools_mock.py                  # Unit test các nhóm MCP tools (Mock COM)
    └── test_integration_cad.py             # Integration test trực tiếp với Zuno CAD thực tế
```

---

## 3. Yêu cầu Hệ thống & Cài đặt

### Yêu cầu Hệ thống
- **Hệ điều hành**: Windows 10 / Windows 11 (bắt buộc để hỗ trợ Windows OLE/COM Automation).
- **Phần mềm CAD**: Photron 図脳RAPID / 図脳RAPIDPRO (Zuno CAD, đăng ký COM ProgID `zwDrawCAD.Application`).
- **Python**: Phiên bản `>= 3.10`.
- **Thư viện chính**: `mcp >= 1.10, < 2` (`FastMCP`; mcp 2.x đã đổi tên FastMCP nên chưa hỗ trợ), `pywin32` (`win32com`, `pythoncom`), `pydantic >= 2.0`.

### Cài đặt trong môi trường phát triển (Editable Mode)

```powershell
cd D:\Git\Tool\mcp_zunocad
pip install -e ".[dev]"
```

Hoặc chạy trực tiếp với `PYTHONPATH`:

```powershell
$env:PYTHONPATH = "D:\Git\Tool\mcp_zunocad\src"
python -m mcp_zunocad.server
```

---

## 4. Cấu hình Tích hợp với AI Clients

> **Dự án phụ thuộc:** `cad_scan_and_replace_files`, `cad_auto_cross_reference`, `cad_split_pdf` và một phần chức năng nhóm 8 dùng các module `core.*` của dự án `zsdx_find_replace` (không nằm trong repo này). Đặt thư mục đó cạnh repo hoặc khai báo biến `ZSDX_FIND_REPLACE_PATH`.

Sao chép cấu hình trong file [`mcp_config.example.json`](mcp_config.example.json) vào tệp cấu hình của AI Client tương ứng:

- **Claude Desktop**: `%APPDATA%\Claude\claude_desktop_config.json`
- **Cursor**: `.cursor/mcp.json`
- **Antigravity / VS Code**: Cấu hình trong mục MCP Servers.

```json
{
  "mcpServers": {
    "zunocad": {
      "command": "python",
      "args": ["-m", "mcp_zunocad.server"],
      "cwd": "D:\\Git\\Tool\\mcp_zunocad",
      "env": {
        "PYTHONPATH": "D:\\Git\\Tool\\mcp_zunocad\\src",
        "ZSDX_FIND_REPLACE_PATH": "D:\\Git\\Tool\\zsdx_find_replace",
        "ZUNOCAD_PROGID": "zwDrawCAD.Application",
        "ZUNOCAD_AUTO_BACKUP": "true",
        "ZUNOCAD_ENABLE_SCRIPT_EXEC": "false"
      }
    }
  }
}
```

> **Lưu ý bảo mật — `cad_execute_com_script`:** tool này chạy mã Python tùy ý trong tiến trình server.
> Danh sách chặn từ khóa chỉ là lớp bảo vệ chống thao tác nhầm, **không phải sandbox**. Tool bị tắt mặc định;
> chỉ đặt `ZUNOCAD_ENABLE_SCRIPT_EXEC` thành `"true"` khi bạn tin tưởng client AI đang dùng.

### Kiểm tra tuân thủ giao thức MCP

`tests/test_mcp_protocol.py` chạy một client MCP thật (trong bộ nhớ) để kiểm tra danh sách tool, JSON Schema,
tool annotations và cờ `isError`. Test này tự bỏ qua nếu chưa cài `mcp`; hãy cài `pip install -e ".[dev]"` để chạy.

---

## 5. Danh mục 8 Nhóm Công cụ MCP (MCP Tool Catalog)

| Nhóm | Module | Các Tools cung cấp | Mô tả chức năng chính |
| :--- | :--- | :--- | :--- |
| **1. Quản lý Bản vẽ** | `document_tools.py` | `cad_get_status`, `cad_new_document`, `cad_open_document`, `cad_save_document`, `cad_save_as_document`, `cad_close_document`, `cad_export_pdf` | Kiểm tra kết nối phiên Zuno CAD, mở/lưu/đóng file `.zsdx`/`.zsd` qua DISPID `2049`/`2050`/`2051`, tự động in/xuất PDF. |
| **2. Quản lý Cấu trúc** | `structure_tools.py` | `cad_list_sheets`, `cad_switch_sheet`, `cad_list_layers`, `cad_set_layer_state`, `cad_create_layer`, `cad_zoom_extents` | Duyệt và chuyển đổi `DataBase` (trang bản vẽ) qua DISPID `2066`, bật/tắt/khóa Layer, tạo Layer mới, điều chỉnh khung nhìn. |
| **3. Vẽ Hình học 2D** | `geometry_tools.py` | `cad_draw_line`, `cad_draw_polyline`, `cad_draw_rectangle`, `cad_draw_circle`, `cad_draw_arc`, `cad_draw_point`, `cad_create_hatch` | Khởi tạo các thực thể hình học cơ bản và mặt cắt (Hatch) trực tiếp vào `DataBase` hiện hành. |
| **4. Chú thích & Kích thước** | `annotation_tools.py` | `cad_list_texts`, `cad_find_text_at_point`, `cad_add_text`, `cad_find_replace_text`, `cad_convert_text_width`, `cad_add_dimension_linear`, `cad_add_leader` | Trích xuất văn bản (`zwText = 0x20`), tìm và thay thế hàng loạt bảo toàn điểm neo (`BasePoints`), chuyển đổi Fullwidth ⇄ Halfwidth, ghi kích thước & đường dẫn. |
| **5. Biến đổi Thực thể** | `modify_tools.py` | `cad_move_entities`, `cad_copy_entities`, `cad_rotate_entities`, `cad_scale_entities`, `cad_delete_entities`, `cad_inspect_groups` | Di chuyển, sao chép, xoay, thu phóng, xóa đối tượng trong giao dịch `Edit`/`Validate` và phân rã cấu trúc nhóm (`zwGroup = 0x400`). |
| **6. Truy vấn & Đo lường** | `query_tools.py` | `cad_query_entities`, `cad_get_entity_detail`, `cad_measure_distance`, `cad_extract_bom_and_xref` | Lọc thực thể theo `ClassType` và vùng `BoundingBox`, đo khoảng cách/diện tích, bóc tách danh mục linh kiện (BOM) và tham chiếu chéo (Cross-Reference). |
| **7. Phản xạ & Script Động** | `scripting_tools.py` | `cad_introspect_com_object`, `cad_invoke_dispid`, `cad_execute_com_script` | Phản xạ danh sách Methods/Properties/DISPID từ `DrawCAD.tlb`, gọi trực tiếp hàm COM qua DISPID hoặc thực thi script COM trong luồng STA. |
| **8. Tự động hóa ZSDX & PDF** | `zsdx_automation_tools.py` | `cad_draw_batch`, `cad_draw_from_pdf_page`, `cad_update_texts`, `cad_scan_and_replace_files`, `cad_auto_cross_reference`, `cad_split_pdf` | Vẽ hàng loạt, vẽ lại trang PDF vào CAD, cập nhật văn bản, tìm/thay thế nhiều file, tham chiếu chéo, tách PDF. |

---

## 6. Kiểm thử (Testing)

Chạy toàn bộ bộ kiểm thử tự động (Unit Tests & Integration Tests) bằng `pytest`:

```powershell
$env:PYTHONPATH = "D:\Git\Tool\mcp_zunocad\src"
pytest tests -v
```
