# Public Health Assistant

A Flask-based public-health education portal with a multilingual AI chat option, symptom warning guidance, local weather/AQI, nearby care search, saved alert preferences, and SQLite-backed accounts.

## Run locally (Windows)

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set a long random `FLASK_SECRET_KEY` in `.env`. Add an `OPENROUTER_API_KEY` to enable AI-generated answers; without it, the assistant uses the local health reference data. Do not commit `.env` or share API keys. Start the server:

```powershell
.\.venv\Scripts\python.exe app.py
```

Open <http://127.0.0.1:5000>. The SQLite database is created automatically under `database/`.

## Data providers and limitations

- Weather and air quality are requested live from Open-Meteo.
- Nearby hospitals are searched within a 5 km radius through OpenStreetMap Overpass, with Nominatim as a fallback. Listings are included when phone numbers or opening hours are missing; status is shown only when published hours can be interpreted.
- Disease education comes from `disease_data.json` and shows its source references.
- Disease Watch links to the official Integrated Disease Surveillance Programme (IDSP) weekly outbreak report archive published by India’s Ministry of Health and Family Welfare. The app does not import the PDF reports as live case counts, so the dashboard does not infer totals.
- Symptom Checker can read heart rate from Bluetooth devices exposing the standard Heart Rate service, in secure browsers that support Web Bluetooth. Proprietary smartwatch services are not supported. If enabled, a reading is saved periodically to the signed-in account; readings are not used for diagnosis.
- Symptom checks are saved to the signed-in account only when “Save this symptom check” is selected. Alert preferences and language settings are account-specific. The My Account Data view shows saved records and can clear them without deleting the sign-in account.
- Health records are private to the owning account; there is no admin access to individual health records. AI chat messages are not saved. Saved records remain until the user clears them; clearing does not delete the sign-in account.
- To enable the admin overview, set `ADMIN_EMAILS` in `.env` to a comma-separated allowlist of account email addresses, then restart the app. It displays only the total number of registered accounts, not online users or personal details. Leave it empty to disable admin access.
- Account data is stored separately by normalized account email. The account page shows up to 50 recent symptom checks and 25 recent wearable check-ins; all saved records are removed by the account-data clear action.
- The frontend uses Leaflet and OpenStreetMap tiles via CDN; these require internet access.

## Health and security notes

This tool is for general education only and cannot diagnose, prescribe, or replace a qualified healthcare professional. Call local emergency services for potentially life-threatening symptoms. Account health records are stored in the configured SQLite database without field-level encryption; restrict access to the server and database file. Accounts use Werkzeug password hashing and session cookies; configure HTTPS and set `COOKIE_SECURE=true` behind HTTPS before deployment. This development server is not intended for production.
