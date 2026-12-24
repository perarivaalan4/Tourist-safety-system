import os
import secrets

from flask import current_app
from werkzeug.utils import secure_filename


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in current_app.config["ALLOWED_EXTENSIONS"]


def save_upload(file, prefix="file", max_bytes=None):
    if not file or not allowed_file(file.filename):
        return None
    if max_bytes is not None:
        file.stream.seek(0, os.SEEK_END)
        if file.stream.tell() > max_bytes:
            file.stream.seek(0)
            return None
        file.stream.seek(0)
    header = file.stream.read(12)
    file.stream.seek(0)
    extension = file.filename.rsplit(".", 1)[1].lower()
    signature_extension = (
        "png" if header.startswith(b"\x89PNG\r\n\x1a\n")
        else "jpg" if header.startswith(b"\xff\xd8\xff")
        else "webp" if header.startswith(b"RIFF") and header[8:12] == b"WEBP"
        else None
    )
    valid_extensions = {"jpg", "jpeg"} if signature_extension == "jpg" else {signature_extension}
    if not signature_extension or extension not in valid_extensions:
        return None
    original = secure_filename(file.filename)
    if not original:
        return None
    filename = secure_filename(f"{prefix}_{secrets.token_hex(12)}_{original}")
    path = os.path.join(current_app.config["UPLOAD_FOLDER"], filename)
    file.save(path)
    return filename


def delete_upload(filename, required_prefix=None):
    if not filename or os.path.basename(filename) != filename:
        return
    if required_prefix and not filename.startswith(required_prefix):
        return
    upload_folder = os.path.realpath(current_app.config["UPLOAD_FOLDER"])
    path = os.path.realpath(os.path.join(upload_folder, filename))
    if os.path.commonpath([upload_folder, path]) != upload_folder:
        return
    try:
        os.remove(path)
    except FileNotFoundError:
        return
    except OSError:
        current_app.logger.exception("Could not remove uploaded file %s", filename)
