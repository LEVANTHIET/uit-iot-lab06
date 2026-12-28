"""Trích xuất mô hình FaceNet/MTCNN và ảnh mẫu 3 thành viên từ tệp lưu trữ Lab 05."""

import argparse
import os
from pathlib import Path
import zipfile

TARGET_LABELS = ("hohoangtien", "levanthiet", "nguyenvominhtri")
MODEL_ARCHIVE_MAP = (
    ("source/Models/20180402-114759.pb", "models/20180402-114759.pb"),
    ("source/Models/facemodel.pkl", "models/facemodel.pkl"),
    ("source/src/align/det1.npy", "models/align/det1.npy"),
    ("source/src/align/det2.npy", "models/align/det2.npy"),
    ("source/src/align/det3.npy", "models/align/det3.npy"),
)


def _extract_entry(archive: zipfile.ZipFile, src_entry: str, dest_path: Path) -> None:
    """Trích xuất một tệp đơn từ archive ra đường dẫn đích."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(archive.read(src_entry))


def _pick_member_samples(
    names: list[str],
    prefix: str,
    exts: tuple[str, ...],
    limit: int = 2,
) -> list[str]:
    """Chọn ảnh mẫu cho một thành viên, ưu tiên ảnh test và ảnh gốc không augment."""
    candidates = [
        name
        for name in names
        if name.startswith(prefix) and name.lower().endswith(exts)
    ]
    candidates.sort(
        key=lambda item: (
            Path(item).name.lower().startswith("aug_"),
            not Path(item).name.lower().startswith("test_"),
            Path(item).name.lower(),
        )
    )
    return candidates[:limit]


def _extract_sample_group(
    archive: zipfile.ZipFile,
    names: list[str],
    root: Path,
    subset: str,
    exts: tuple[str, ...],
) -> int:
    """Trích xuất ảnh mẫu processed hoặc raw cho 3 thành viên vào samples/faces/."""
    out_ext = "png" if subset == "processed" else "jpg"
    count = 0
    for label in TARGET_LABELS:
        prefix = f"source/Dataset/{subset}/{label}/"
        picked = _pick_member_samples(names, prefix, exts, limit=2)
        for idx, entry in enumerate(picked, start=1):
            dest = root / "samples" / "faces" / subset / f"{label}_{idx}.{out_ext}"
            _extract_entry(archive, entry, dest)
            count += 1
    return count


def extract_lab5_assets(zip_path: Path, project_root: Path) -> dict[str, int]:
    """Giải nén toàn bộ mô hình nhị phân và ảnh mẫu từ gói Lab 05."""
    if not zip_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp zip Lab 05: {zip_path}")
    with zipfile.ZipFile(zip_path, "r") as archive:
        names = archive.namelist()
        for src_entry, rel_dest in MODEL_ARCHIVE_MAP:
            _extract_entry(archive, src_entry, project_root / rel_dest)
        processed_count = _extract_sample_group(
            archive, names, project_root, "processed", (".png",)
        )
        raw_count = _extract_sample_group(
            archive, names, project_root, "raw", (".jpg", ".jpeg")
        )
    return {
        "models": len(MODEL_ARCHIVE_MAP),
        "processed_samples": processed_count,
        "raw_samples": raw_count,
    }


def _build_parser() -> argparse.ArgumentParser:
    """Khởi tạo bộ phân tích tham số dòng lệnh."""
    default_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Trích xuất mô hình và ảnh mẫu Lab 05")
    parser.add_argument(
        "--zip",
        default=os.getenv("LAB5_ZIP_PATH", ""),
        help="Đường dẫn tới tệp .zip báo cáo Lab 05",
    )
    parser.add_argument(
        "--project-root",
        default=str(default_root),
        help="Thư mục gốc dự án uit-iot-lab06",
    )
    return parser


def main() -> None:
    """Điểm vào CLI trích xuất tài nguyên Lab 05."""
    args = _build_parser().parse_args()
    if not args.zip:
        raise SystemExit("Vui lòng truyền --zip <đường dẫn tệp zip Lab 05>.")
    summary = extract_lab5_assets(Path(args.zip), Path(args.project_root))
    print(f"[SETUP] Hoàn tất trích xuất tài nguyên Lab 05: {summary}")


if __name__ == "__main__":
    main()
