# Decker Field App 2.0

Septic field app for Decker Engineering: perc tests, deep holes, design, setbacks, site sketch, photos, plan notes, drone log, time & expenses, checklist and report.

New in 2.0
- Google sign-in; jobs and photos sync between phone and laptop through Firebase (project `decker-field-app`), and work offline in the field.
- Map tab: NYS aerial imagery, phone GPS, address search, NYS public tax parcels (tap a parcel to fill tax map #, address, county), draggable test pins.
- "Use this view for the sketch": sends the map view to the sketch already to scale, with the parcel line and pins.
- Installable on the phone home screen (Add to Home Screen); opens offline and keeps map tiles you have viewed.

Files
- `index.html` – the app
- `sw.js`, `manifest.webmanifest`, `icon-*.png` – offline / installable app
- `firestore.rules` – security rules (paste into Firebase console → Firestore → Rules)

Hosting: GitHub Pages (Settings → Pages → Deploy from branch → main / root). Add the Pages domain to Firebase → Authentication → Settings → Authorized domains.

Parcel lines and imagery: NYS ITS Geospatial Services. Parcel data is only available for counties that share it with the state; lines are approximate and for reference only.
