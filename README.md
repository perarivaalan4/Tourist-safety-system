# 🛡️ Smart Tourist Safety Monitoring & Incident Response System
### Smart India Hackathon 2025 — Level-1 Prototype

---

## 📋 Overview

A production-quality, full-stack Flask web application for monitoring tourist safety, managing incidents, and providing real-time emergency response — built for the Smart India Hackathon 2025..

---

## 🚀 Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure .env with MONGODB_URI, MONGODB_DB, and SECRET_KEY.
# Keep .env private; never commit database credentials.

# 3. Run the app
python app.py

# 4. Open browser
http://127.0.0.1:5000
```

The application stores its records in the MongoDB database named by
`MONGODB_DB` (defaults to `tourist_safety`). The nearby-services cache remains
local SQLite.

---

## 🔑 Demo Credentials

| Role    | Email                       | Password     |
|---------|-----------------------------|--------------|
| Admin   | admin@tourism.gov.in        | Admin@123    |
| Tourist | tourist@demo.com            | Tourist@123  |

---

## 🗺️ Google Maps Setup

1. Go to [Google Cloud Console](https://console.cloud.google.com)
2. Create a project → Enable **Maps JavaScript API**
3. Get your API key
4. Open `config.py` and replace:
   ```python
   GOOGLE_MAPS_API_KEY = 'YOUR_GOOGLE_MAPS_API_KEY'
   ```
   > **Note:** The app works fully without a Maps key — map pages will show fallback UI. All other features (SOS, incidents, profiles, reports, analytics) work without Maps.

---

## ✨ Features

### 👤 Tourist Features
| Feature | Description |
|---------|-------------|
| 🏠 Dashboard | Welcome card, live location, weather (Open-Meteo), safety score, recent activities |
| 🗺️ Tourist Places | Browse, search, filter places with images, ratings, reviews |
| 🗺️ Map & Routes | Google Maps with tourist place markers, routing, distance, ETA |
| 🛡️ Safe Route | Danger zone detection, safety score calculator |
| 📍 Live Location | Auto-updates GPS every 30 seconds to database |
| 🆘 SOS Alert | One-click SOS + detailed report form, SOS history |
| ⚠️ Incident Report | Report Accident/Theft/Scam/Medical/Lost Item with photo + GPS |
| 📞 Emergency Contacts | CRUD contacts, primary contact flag, direct call link |
| 🚨 Geo Fence | Auto-popup warning when entering danger zones |
| 🏥 Nearby Services | Nearby hospitals, clinics, pharmacies, police, ATMs and fuel stations via Geoapify |
| 🌤️ Weather | Live temperature + condition via Open-Meteo (free, no key needed) |
| ⭐ Reviews | Add/edit/delete place reviews with star ratings |
| ❤️ Favourites | Bookmark and manage favourite places |
| 🔔 Notifications | Real-time alerts for SOS, incidents, geo-fence |
| 📜 Travel History | Auto-logged place visit history |
| 👤 Profile | Update name, phone, password |

### 🔧 Admin Features
| Feature | Description |
|---------|-------------|
| 📊 Dashboard | Stats cards: tourists, active, places, incidents, SOS, pending |
| 👥 Tourist Management | View all tourists, toggle active status, view live location, delete |
| 🗺️ Places Management | Full CRUD with image upload, safety score, coordinates |
| ⚠️ Incident Management | View all incidents, filter by status, update status + admin note |
| 🆘 SOS Management | Live SOS table with resolve button, map link |
| 🚫 Danger Zones | CRUD geo-fences with map picker, risk levels |
| 🗺️ Live Map | Real-time map of all tourist locations + danger zones |
| 📈 Analytics | Chart.js: Tourist trends, Incident types (doughnut), SOS timeline, Popular places |
| 📄 Reports | PDF (incidents via ReportLab) + CSV (tourists, SOS) download |

---

## 🏗️ Project Structure

```
tourist_safety/
├── app.py              # Flask app factory + seed data
├── config.py           # Configuration settings
├── models.py           # MongoDB document models
├── routes.py           # All Flask routes/views
├── requirements.txt    # Python dependencies
├── uploads/            # Uploaded images
├── templates/
│   ├── base.html       # Base layout with sidebar + navbar
│   ├── index.html      # Landing page
│   ├── login.html
│   ├── register.html
│   ├── tourist/        # All tourist-facing pages
│   └── admin/          # All admin pages
└── static/
    ├── css/style.css   # Custom styles (glassmorphism, animations)
    └── js/main.js      # Core JS (location tracking, SOS, toasts)
```

---

## 🗄️ Database Models

- `User` — tourists + admins with role field
- `TouristPlace` — places with location, safety score, images
- `LiveLocation` — periodic GPS updates from tourists
- `SOSAlert` — emergency alerts with coordinates
- `Incident` — reported incidents with photos
- `DangerZone` — geo-fenced restricted areas
- `EmergencyContact` — tourist's emergency contacts
- `Review` — place ratings and comments
- `Favourite` — bookmarked places
- `TravelHistory` — auto-logged visits
- `Notification` — in-app notification system

---

## 📦 Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python 3, Flask, MongoEngine, Flask-Login |
| Database | MongoDB (MongoDB Atlas supported) |
| Frontend | HTML5, CSS3, Bootstrap 5, Bootstrap Icons |
| Maps | Google Maps JavaScript API |
| Charts | Chart.js 4 |
| Weather | Open-Meteo API (free, no key) |
| PDF Reports | ReportLab |
| Security | Werkzeug password hashing, Flask sessions |

---

## 🛡️ Security

- Passwords hashed with Werkzeug (PBKDF2)
- Session-based authentication via Flask-Login
- Admin-only routes protected with custom decorator
- File upload validation (type + size limits)
- CSRF protection via Flask session

---

## 📞 Emergency Numbers (India)

| Number | Service |
|--------|---------|
| 100 | Police |
| 101 | Fire Brigade |
| 102 | Ambulance |
| 112 | National Emergency |
| 1363 | Tourist Helpline |
| 1098 | Child Helpline |

---

*Built for Smart India Hackathon 2025 — SafeTravel India*

## Nearby Services (Geoapify)

Nearby Services and Nearby Tourist Places use Geoapify for place data and keep Google Maps JavaScript API for map rendering. Geoapify requests are proxied through Flask, so the Geoapify key is not exposed in browser JavaScript.

1. Copy `.env.example` to `.env` in the project root.
2. Set `GEOAPIFY_API_KEY` in `.env` to your Geoapify key. Both nearby search pages use this key.
3. Install dependencies with `pip install -r requirements.txt` (this includes `python-dotenv` so the `.env` file is loaded).
4. Start the app with `py app.py`.

The `.env` file is ignored by Git. Do not commit API keys. Google Maps configuration and rendering have not been migrated or replaced. Nearby service markers are inline SVG icons and do not require paid marker assets or another API.
