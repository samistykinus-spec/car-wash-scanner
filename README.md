# WashFlow

WashFlow is a local car-wash website and operations app. Customers can review wash services and request appointments; an admin can review requests, confirm or complete them, and record vehicle arrivals and departures.

## Run locally

Requires Python 3.10+ with SQLite support.

1. Create the first admin from the project terminal:

   ```bash
   python3 server.py create-admin
   ```

   Choose a username from 3–64 letters, numbers, spaces, dots, dashes, or underscores. It must start and end with a letter or number; for example, `KENYA CARWASH` is valid. Choose a password of at least 12 characters. Password input is hidden. It is stored as a PBKDF2-SHA256 hash.

2. Start the website:

   ```bash
   python3 server.py serve
   ```

3. Open `http://127.0.0.1:8000`. The public home page is `/`, customer booking is `/book`, and admin sign-in is `/login`.

WashFlow pages require the Python server for their API; static hosting such as GitHub Pages alone cannot provide sign-in, bookings, or visit records.

Change the admin password with `python3 server.py change-password`; active sessions are then signed out. Run backend tests with `python3 -m unittest discover -s tests`.

## Included

- Public home page with a service list and appointment-request form
- Customer booking references and pending/confirmed/completed/cancelled status
- Admin-only booking and vehicle-visit records, with server-generated arrival/departure times
- Password hashing, HTTP-only sessions, CSRF/same-origin checks, and sign-in throttling
- SQLite storage in `washflow.sqlite3` (excluded from Git)

The current service descriptions and options are starter content; pricing, business hours, contact channels, and service-area details have not been configured. Booking requests are not automatically confirmed, and this prototype does not send SMS or email.

## Homepage image

The hero car photo (`assets/hero-car.jpg`) is from [Unsplash](https://images.unsplash.com/photo-1552519507-da3b142c6e3d) and is used under the [Unsplash License](https://unsplash.com/license).

## Camera and deployment

After admin sign-in, use **Scan plate** to scan a still photo from a phone camera or the live camera preview. OCR runs locally in the browser; the photo is not uploaded or saved. Check and correct the plate field before recording because OCR can misread characters. OCR code and model files are bundled and served by WashFlow, not an external OCR service.

The scanner uses Tesseract.js 5.1.1 and its English model. The first scan loads about 13 MB of bundled OCR assets into the browser; subsequent scans reuse the cached model. To refresh the bundled OCR assets, run `npm install` and `npm run vendor:ocr`. The browser camera preview requires HTTPS or localhost; on a phone, **Scan plate** can also open the native camera/photo picker.

Direct CCTV/RTSP integration and continuous automatic entry/exit detection are not included; those need the camera/ANPR model and supported feed protocol.

The built-in Python server is for local development, not direct public deployment. For remote use, put it behind a maintained HTTPS reverse proxy, bind the app to a private interface, set `WASHFLOW_COOKIE_SECURE=1`, and configure backups, access controls, and a retention policy for plate and customer contact data. The SQLite database contains sensitive vehicle and booking information.
