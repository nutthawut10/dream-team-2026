# Dream Team 2026 — Android TWA (`.apk`)

โปรเจกต์แยกสำหรับสร้างไฟล์ติดตั้ง Android (`.apk` และ `.aab`) ด้วย **Trusted Web Activity (TWA)** ผ่าน Google Bubblewrap โดยเชื่อมต่อไปยัง `https://dreamteam.nutthawut.dev`

## ไฟล์สำคัญในโฟลเดอร์นี้
- `twa-manifest.json` — ตั้งค่า Package ID (`com.quehome.dreamteam`), ไอคอน, สีธีม, ทางลัด และ URL ปลายทาง
- `android.keystore` — คีย์สำหรับเซ็นไฟล์ `.apk` (**ห้ามลบหรือทำหาย** หากต้องการอัปเดตเวอร์ชันทับแอปเดิมในอนาคต)
- `assetlinks.json` — Digital Asset Links (SHA-256 fingerprint) ซึ่ง Flask route `/.well-known/assetlinks.json` จะนำไปเสิร์ฟให้อัตโนมัติเพื่อให้แอปเปิดเต็มจอโดยไม่มีแถบ URL ของ Chrome
- `app-release-signed.apk` — ไฟล์ `.apk` พร้อมติดตั้งบนมือถือ Android
- `app-release-bundle.aab` — ไฟล์ `.aab` สำหรับอัปโหลดขึ้น Google Play Store
- `build_apk.bat` — สคริปต์สำหรับบิลด์ `.apk` ซ้ำเมื่อมีการแก้ไข `twa-manifest.json`

## วิธีบิลด์ `.apk` ใหม่ในอนาคต
1. แก้ไขค่าใน `twa-manifest.json` (เช่น เพิ่ม `appVersionCode` และ `appVersionName`)
2. รัน `build_apk.bat` (หรือ `npx.cmd bubblewrap update` แล้วตามด้วย `npx.cmd bubblewrap build`)
3. นำไฟล์ `app-release-signed.apk` ไปติดตั้งบนเครื่อง Android ได้ทันที

## หมายเหตุสำคัญเรื่อง Digital Asset Links
- หลัง deploy โค้ดขึ้นเซิร์ฟเวอร์จริง ตรวจสอบว่าเปิด `https://dreamteam.nutthawut.dev/.well-known/assetlinks.json` แล้วแสดง JSON ที่มี `sha256_cert_fingerprints` ตรงกับคีย์ที่ใช้เซ็น `.apk`
- หากอัปโหลดขึ้น Google Play และใช้ Play App Signing ให้เพิ่ม SHA-256 ของ Play App Signing เข้าไปใน `assetlinks.json` ด้วย
