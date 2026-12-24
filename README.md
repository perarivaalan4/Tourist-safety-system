# SAFORA — Smart Tourist Safety Monitoring System

Flask + MongoDB application for tourist safety, nearby essential services, SOS alerts, incident reporting, danger-zone warnings and authority monitoring.

## Project organization

- `app.py` is the development entry point; `wsgi.py` exposes the production WSGI app.
- `safora/` contains the application factory, configuration, MongoEngine documents, and runtime code.
- `safora/routes/` groups the same `main` blueprint handlers by authentication, tourist features, account settings, administration, and APIs. Existing URLs and `main.*` endpoint names are preserved.
- `safora/services/` contains external provider integrations; `safora/utils/` contains shared validation and upload helpers.
- `safora/templates/` and `safora/static/` retain the original pages, styles, scripts, and images.
- `tests/` contains the regression suite; `uploads/` is the runtime upload directory.

The original application remains outside this directory and is not modified. The new copy uses the same templates and static assets, MongoDB collections and document fields, API integrations, and route behavior; changes are limited to packaging and route organization.

## Requirements
- Python 3.10+ (3.11/3.12 recommended)
- MongoDB Atlas or MongoDB server
- Google Maps JavaScript API key for map views
- Google Places API (New) key for nearby-service and attraction search

Set `GOOGLE_PLACES_API_KEY` and, optionally, `GOOGLE_PLACES_API_KEY_FALLBACK` in `.env`. Server-side Places searches, reviews and photos try the primary key first, then the fallback key; the existing Maps key is also used as a final compatibility fallback. Configure both Places keys with Places API (New) access and appropriate server-side restrictions. Google Maps JavaScript map rendering continues to use `GOOGLE_MAPS_API_KEY`.

## Local setup
1. Create and activate a virtual environment.
2. Install dependencies: `pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and configure `SECRET_KEY`, `MONGODB_URI`, `MONGODB_DB`, and API keys.
4. From this directory, run `python app.py` (local development server; binds to 127.0.0.1).
5. Create the first admin account: `flask --app app create-admin`.
6. Register tourist accounts through the application.

Run the regression suite with `python -m unittest discover -s tests -v`.

No default administrator or tourist credentials are created. Do not reintroduce predictable demo credentials. `SEED_DEMO_DATA=1` may add sample places and danger zones in development only; it does not create user accounts.

## Production deployment
- Set `APP_ENV=production`.
- Set a long, unique `SECRET_KEY` and a restricted MongoDB Atlas database user.
- Set `COOKIE_SECURE=1` and terminate HTTPS at a trusted reverse proxy.
- Keep `.env`, uploads and database credentials out of source control.
- Run with Waitress, for example: `waitress-serve --listen=127.0.0.1:8080 app:app`, behind an HTTPS reverse proxy.
- Configure firewall rules, backups, monitoring, log rotation, rate limiting at the reverse proxy, and an explicit retention policy for location and incident data.
- Restrict MongoDB Atlas network access to the application server's egress IP where practical.
- Review privacy notices, consent, data retention, emergency escalation and legal requirements before handling real tourist data.

## Security and reliability changes in this revision
- State-changing requests require a session-bound CSRF token; forms and same-origin fetch requests receive it from the shared layout.
- Logout uses POST.
- Inactive accounts cannot authenticate through Flask-Login.
- Predictable demo accounts are no longer seeded; administrators are created with the interactive CLI.
- Production requires an explicit secret key; debug mode is disabled.
- Security response headers, safer upload names, file signature checks and an 8 MB request limit are enabled.
- SOS input coordinates are validated, alerts are committed before admin notifications, and API failures return useful status codes.
- Current tourist location is updated in place instead of adding a new location document every 30 seconds; old duplicate records for that tourist are pruned.
- Danger-zone notifications are deduplicated for 30 minutes per zone.
- Admin dashboard highlights active SOS alerts instead of mixing resolved alerts into the emergency summary.
- Tourist navigation is simplified: nearby services is the primary nearby/safety entry point; map and nearby-place pages remain accessible through links/routes.
- Authenticated users can manage personal information, profile images, passwords, in-app notification preferences, location sharing, accessibility preferences, emergency contacts and account deletion from Profile & Settings. Profile uploads are signature-checked images stored under randomized names in `uploads/`.
- In-app feedback is saved to MongoDB; no support email delivery or support inbox is implemented. Legal pages describe the repository's current behavior and require review by the deployment operator before production.
- `APP_VERSION`, `SAFORA_TEAM_NAME` and `SAFORA_SUPPORT_EMAIL` are optional environment settings for truthful About/support details. Keep them blank or use the defaults until the values are verified.

## Important limitations before real-world deployment
This is not a certified emergency-response platform. SOS delivery currently means the alert is stored in MongoDB and visible in the authority dashboard; it does not guarantee that an authority has received, acknowledged or acted on it. There is no SMS/telephony dispatch, push-notification service, guaranteed real-time event stream, multi-region failover, formal audit trail, comprehensive automated test suite or independent security assessment. Browser location depends on HTTPS, device permissions and connectivity. Turning off location sharing clears stored live-location records, but coordinates already attached to SOS alerts or incident reports remain with those records until they are deleted. Safety scores and danger-zone checks are advisory and must not be presented as guarantees of safety.

Before production use, add automated integration tests against a dedicated test database, load tests, persistent rate limiting (e.g. Redis-backed), audit logging, operational alerting, formal privacy/data-retention controls and an incident-response process.

### Google Places photos

Nearby attractions and nearby services request `places.photos` from Places API (New). SAFORA keeps the photo resource name server-side and serves images through `/api/google-place-photo`; the Google API key is not exposed in image URLs rendered in the browser. Photo author attributions are displayed when Google supplies them. Places without a Google photo show a neutral placeholder. Ensure Places API (New) / Place Photos is enabled for each configured Places key and that the keys' restrictions allow the server-side Places requests.
