# Ecowitt Weather Station Integration Plan (`family-center-ecowitt`)

## 1. Repository Background
- **Why this repo is separate:** `family-center-ecowitt` was split into its own independent repository (`https://github.com/cwburress/family-center-ecowitt.git`) so `family-center` (`upstream`) stays clean for users without an Ecowitt weather station.
- **Syncing general fixes from `upstream`:**
  ```bash
  git fetch upstream
  git cherry-pick <commit-hash>
  ```

---

## 2. Planned Hardware
- **Gateway:** Ecowitt **GW1200BU** (Wi-Fi indoor gateway)
- **Outdoor Array:** Ecowitt **WS90** (Wittboy 7-in-1 ultrasonic weather station)

### Measurements Available
- **WS90 (Outdoor, 7-in-1):**
  1. Outdoor Temperature
  2. Outdoor Humidity
  3. Wind Speed (ultrasonic; sampled every **2s**, transmitted every **~8.5–8.8s**)
  4. Wind Gust (maximum wind speed over the past **28s**)
  5. Wind Direction ($0^\circ\text{–}360^\circ$)
  6. Solar Radiation ($\text{W/m}^2$) & UV Index
  7. Piezo Rain (Rain Rate + Event / Hourly / Daily / Weekly / Monthly / Yearly totals)
- **GW1200 (Indoor Gateway):**
  8. Indoor Temperature
  9. Indoor Humidity
  10. Barometric Pressure (Absolute & Relative — useful for storm pressure-drop trends)
- **Derived Values:** Dew Point, Feels Like (Wind Chill / Heat Index), and WS90 capacitor/battery voltage.

---

## 3. Data Collection & Real-Time Architecture
- **100% Local LAN (no cloud required):**
  - Poll the GW1200 local endpoint (`http://<GW1200_IP>/get_livedata_info`) from a background thread every **5–10 seconds** to catch every ~8.5s WS90 transmission (faster than the GW1200's 16s minimum Customized HTTP push).
  - Keep the latest reading in memory so `/api/ecowitt/live` responds instantaneously.
- **Instant Dashboard Updates:**
  - Poll `/api/ecowitt/live` every **5 seconds** from the frontend to update **only** the live wind speed, gust, direction, temp, and rain numbers without waiting for the 5-minute full-dashboard refresh.

---

## 4. Database & Historical Events (`ecowitt.db`)
- **SQLite Database** (`~/family_center/ecowitt.db`, added to the nightly Google Drive `rclone` backup):
  - **`samples` table:** 1-minute downsampled rollups for smooth **24h / 7d / 30d** line and bar graphs with a minimal SD-card footprint.
  - **`weather_events` table:** Automatically logs notable weather records and events (peak wind gusts, storm rainfall totals, rapid barometric pressure drops, daily high/low temperatures, UV peaks).

---

## 5. Dashboard UI Design
- **Current Conditions Source (Station-First):**
  - Replace the current NWS/API current conditions already on the Family Center (current outdoor temp, humidity, wind speed/direction, feels like, etc.) with live **WS90 + GW1200** readings—falling back to NWS automatically only if the station is unreachable.
  - Keep **5-day forecast**, **radar**, and **NWS severe weather alerts** coming from NWS.
- **Compact Widget (in the open dashboard slot):**
  - Displays the essentials at a glance from across the kitchen: **Outdoor Temp**, **Wind Speed + Direction**, and **Rain Rate / Daily Rain** (updating every ~5 seconds).
- **Full-Screen Technical View (tap the compact widget to open):**
  - Live grid of all 10+ indoor/outdoor sensors, derived metrics (Dew Point, Feels Like), and a live wind compass.
  - **Line Graphs:** Temperature / Dew Point, Wind Speed & Gust, Barometric Pressure trend.
  - **Bar Graphs:** Hourly / Daily Rainfall totals.
  - **Time Range Switcher:** `24h` / `7d` / `30d`.
  - **Events & Records Log:** Historical view of recorded weather events and peaks.

---

## 6. Next Steps When Hardware Arrives
1. Connect the **GW1200BU** + **WS90** to Wi-Fi using the WSView Plus app and assign/note the GW1200's local IP (ideally a DHCP reservation on the router).
2. Add `ECOWITT_GW_IP=<gw1200-ip>` to `.env`.
3. Implement the `ecowitt.db` SQLite schema, 5s poller, `/api/ecowitt/live` + `/api/ecowitt/history` endpoints, compact widget, and full-screen technical/graph modal.
4. Add `family_center/ecowitt.db` to `~/bin/backup_gdrive.sh` on `blackberry`.
5. **Mirror to `www.swadofel.com` (Mobile/Remote View):** Add a Weather Station page/card on `www.swadofel.com` (`swadofel`) that proxies or pulls the same live Ecowitt readouts and historical graphs from `blackberry` (or the GW1200) so everything is viewable from your phone anywhere.

