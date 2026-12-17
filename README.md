# SAFORA — Smart Tourist Safety Monitoring System

Flask + MongoDB application for tourist safety, nearby essential services, SOS alerts, incident reporting, danger-zone warnings and authority monitoring.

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
4. Run `python app.py` (local development server; binds to 127.0.0.1).
5. Create the first admin account: `flask --app app create-admin`.
6. Register tourist accounts through the application.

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

## Important limitations before real-world deployment
This is not a certified emergency-response platform. SOS delivery currently means the alert is stored in MongoDB and visible in the authority dashboard; it does not guarantee that an authority has received, acknowledged or acted on it. There is no SMS/telephony dispatch, push-notification service, guaranteed real-time event stream, multi-region failover, formal audit trail, comprehensive automated test suite or independent security assessment. Browser location depends on HTTPS, device permissions and connectivity. Safety scores and danger-zone checks are advisory and must not be presented as guarantees of safety.

Before production use, add automated integration tests against a dedicated test database, load tests, persistent rate limiting (e.g. Redis-backed), audit logging, operational alerting, formal privacy/data-retention controls and an incident-response process.

### Google Places photos

Nearby attractions and nearby services request `places.photos` from Places API (New). SAFORA keeps the photo resource name server-side and serves images through `/api/google-place-photo`; the Google API key is not exposed in image URLs rendered in the browser. Photo author attributions are displayed when Google supplies them. Places without a Google photo show a neutral placeholder. Ensure Places API (New) / Place Photos is enabled for each configured Places key and that the keys' restrictions allow the server-side Places requests.
