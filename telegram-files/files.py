"""파일 이름 정리, 종류 분류, 저장 위치 결정. (텔레그램과 무관한 순수 함수)"""
import re
from pathlib import Path

KINDS = {
    "video": "동영상", "photo": "사진", "doc": "문서",
    "audio": "음악·음성", "archive": "압축파일", "etc": "기타",
}
_EXT = {
    "video": "mp4 mkv avi mov wmv webm m4v flv ts",
    "photo": "jpg jpeg png gif webp bmp heic tif tiff svg",
    "doc": "pdf hwp hwpx doc docx ppt pptx xls xlsx csv txt md rtf epub odt key pages numbers",
    "audio": "mp3 m4a wav flac ogg oga opus aac wma",
    "archive": "zip rar 7z tar gz bz2 xz alz egg",
}
EXT_KIND = {e: k for k, exts in _EXT.items() for e in exts.split()}
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10))}


def kind_of(name, mime=""):
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in EXT_KIND:
        return EXT_KIND[ext]
    top = (mime or "").split("/")[0]
    return {"video": "video", "image": "photo", "audio": "audio", "text": "doc"}.get(top, "etc")


def match_chat(titles, peer):
    """텔레그램 웹이 쓰는 대화방 번호를 앱의 번호로 바꾼다. 없으면 None.

    K 버전은 채널을 -123으로, 앱과 A 버전은 -1000000000123으로 적는다.
    """
    return next((i for i in (peer, peer - 10**12) if i in titles and (i == peer or peer < 0)), None)


def safe_name(name, fallback="이름없음", limit=150):
    """남이 붙인 이름을 어느 운영체제에서도 안전한 '파일 이름 한 개'로 바꾼다."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]', "_", name or "")
    name = name.strip().lstrip(".").rstrip(". ")
    if not name:
        return fallback
    if name.split(".")[0].strip().upper() in _RESERVED:
        name = "_" + name
    # 리눅스·맥은 이름을 255바이트로 제한한다. 한글은 한 글자가 3바이트.
    stem, dot, ext = name.rpartition(".")
    if not dot or len(ext) > 10:
        stem, dot, ext = name, "", ""
    room = limit - len((dot + ext).encode())
    stem = stem.encode()[:room].decode(errors="ignore").rstrip(". ") or fallback
    return stem + dot + ext


def folder_for(root, chat_title, item, layout):
    base = Path(root) / safe_name(chat_title, "대화방")
    if layout == "topic":
        if item.get("topic_name"):
            base /= safe_name(item["topic_name"], "주제")
        return base / KINDS[item["kind"]]
    if layout == "type":
        return base / KINDS[item["kind"]]
    if layout == "month":
        return base / item["date"][:7]
    return base


def pick_path(folder, name, size, reserved):
    """(저장 경로, 이미 받았는지). 이름과 크기가 같은 파일이 있으면 다시 받지 않는다.

    reserved는 지금 받고 있는 경로들. 윈도우는 대소문자를 구분하지 않아 소문자로 비교한다."""
    first = Path(folder) / name
    path, n = first, 2
    while True:
        if str(path).casefold() not in reserved:
            if not path.exists():
                return path, False
            if path.is_file() and path.stat().st_size == size:
                return path, True
        path = first.with_name(f"{first.stem} ({n}){first.suffix}")
        n += 1
