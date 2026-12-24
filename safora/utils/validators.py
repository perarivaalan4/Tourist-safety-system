import math
import re


def validate_email(value, required=True):
    email = (value or "").strip().lower()
    if not email and not required:
        return ""
    if len(email) > 120 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^\s@]+", email):
        raise ValueError("Enter a valid email address.")
    return email


def validate_phone(value, required=False):
    phone = (value or "").strip()
    if not phone and not required:
        return ""
    digits = re.sub(r"\D", "", phone)
    if (
        len(phone) > 20
        or not re.fullmatch(r"\+?[0-9\s().-]+", phone)
        or not 7 <= len(digits) <= 15
    ):
        raise ValueError("Enter a valid phone number with 7 to 15 digits.")
    return phone


def password_strength_error(password):
    if len(password) < 12:
        return "Use at least 12 characters."
    if not any(char.isalpha() for char in password) or not any(char.isdigit() for char in password):
        return "Include at least one letter and one number."
    return None


def haversine(lat1, lon1, lat2, lon2):
    radius = 6371000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    value = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    return radius * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))
