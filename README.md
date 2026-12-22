# 🚀 BoostTube — YouTube nakrutka Telegram boti

Bitta Telegram bot ichida YouTube uchun eng kerakli vositalar (o'zbek tilida, faqat egasi uchun):

| Bo'lim | Nima qiladi |
|---|---|
| 👁 **Ko'rishlar** | Video yoki Shorts ga brauzer orqali ko'rish yuboradi (har biri ~45 soniya tomosha qiladi) |
| ⏱ **Watch time** | Bir nechta sessiya uzoq vaqt (daqiqalab) tomosha qiladi — watch hours uchun |
| 🔴 **Live tomoshabin** | Live stream ga tomoshabin qo'shadi va belgilangan daqiqalar davomida ushlab turadi |
| 👥 **Obunachilar** | YouTube akkauntlarining cookie fayllari orqali kanalga obuna bo'ladi (1 akkaunt = 1 obunachi) |
| 🧩 **Proksilar** | Proksi qo'shish (ko'pini birdaniga), tekshirish, o'liklarni tozalash/qayta tiklash |
| 📋 **Vazifalar** | Navbat, jonli progress (3 soniyada yangilanadi), sabablar statistikasi, bekor qilish |
| ⚙️ **Sozlamalar** | Workerlar soni, standart tomosha vaqti |
| 🏪 **SMM** (ixtiyoriy) | Tayyor SMM panel API si orqali obunachi/ko'rish/layk buyurtma qilish |

---

## ⚠️ Muhim — halol ogohlantirish

Bu loyiha **real brauzer (Playwright Chromium)** orqali ishlaydi va hammasi ochiq kod. Lekin natija YouTube ning bot himoyasiga bog'liq:

1. **Proksisiz ko'rishlar odatda hisoblanmaydi.** YouTube bir xil IP dan kelgan ko'rishlarni "spam" deb hisoblaydi. Sifatli **residential/mobile proksi** kerak. Datacenter proksilar ko'pincha "Sign in to confirm you're not a bot" tekshiruviga tushadi — bot buni aniqlab, proksini o'lik deb belgilaydi.
2. **Ko'rish = ~30+ soniya tomosha.** Shuning uchun standart vaqt 45 soniya (kamida 10 soniya qilib sozlash mumkin, lekin qisqa vaqt ko'rish sifatida hisoblanmasligi mumkin).
3. **Obunachilar (subs)** uchun haqiqiy YouTube akkauntlarining cookie fayllari kerak. Cookie'lar vaqt o'tib eskiradi (`login` sababi bilan "invalid" bo'ladi), akkauntlar esa YouTube tomonidan bloklanishi mumkin. Yangi/bo'sh akkauntlar obunani tez "tashlab" qo'yishi mumkin.
4. **Eng ishonchli "obunachi" yo'li — SMM panel** (`SMM_API_URL`, `SMM_API_KEY`). SMM bo'limi faqat kalit kiritilganda ko'rinadi.
5. **Bepul serverlar kichik:** Render free — 512 MB RAM, 0.1 CPU, 15 daqiqa harakatsizlikdan keyin uxlaydi (webhook uni uyg'otadi, birinchi javob 30–60 soniya kechikishi mumkin). Shu sababli `MAX_WORKERS=1` tavsiya etiladi. 256 MB li hostlarda Chromium og'ir bo'lishi mumkin.
6. **Render free da doimiy disk yo'q:** qayta deploy/restart da `/data/boosttube.db` (proksilar, cookie akkauntlar, `owner_id`) o'chib ketadi. `OWNER_ID` ni environment variable sifatida qo'ysangiz egasi saqlanadi. Doimiy saqlash kerak bo'lsa — doimiy diski bor hostdan foydalaning (pastga qarang).
7. **YouTube qoidalari:** sun'iy ko'rish/obunachi YouTube foydalanish shartlarini buzadi — kanal ogohlantirish, ko'rishlarni o'chirish yoki bloklanishi mumkin. Javobgarlik foydalanuvchida.

---

## 🧱 Texnologiyalar

- Python 3.9+ (Docker da 3.11), [aiogram 3](https://docs.aiogram.dev/) (polling yoki webhook)
- SQLite ([aiosqlite](https://github.com/omnilib/aiosqlite)) — proksilar, vazifalar, akkauntlar, sozlamalar
- [Playwright](https://playwright.dev/python/) 1.49.1 + Chromium headless shell
- httpx (proksi tekshirish, oEmbed, SMM API)

---

## 🖥 Lokal ishga tushirish (Windows / Linux / macOS)

```bash
# 1) Virtual muhit va kutubxonalar
python -m venv .venv
# Windows:  .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt

# 2) Chromium (faqat bir marta)
playwright install chromium --only-shell     # yoki: playwright install chromium

# 3) Sozlamalar
cp .env.example .env       # Windows: copy .env.example .env
# .env faylida BOT_TOKEN=... ni yozing

# 4) Tekshirish (Telegramsiz)
python bot.py --self-test

# 5) Ishga tushirish
python bot.py
```

> Windows da brauzerlarni loyiha ichida saqlash uchun: `set PLAYWRIGHT_BROWSERS_PATH=.browsers` (PowerShell: `$env:PLAYWRIGHT_BROWSERS_PATH=".browsers"`) — `.env` yonida `.browsers` papkasi bo'lsa, bot uni avtomatik ishlatadi.

### Testlar

```bash
pip install pytest pytest-asyncio
python -m pytest -q                 # 86 ta test: parsing, DB, handlerlar, navbat, webhook, to'liq stack

# Haqiqiy YouTube ga qarshi smoke testlar (qo'lda):
python scripts/smoke_engine.py      # bitta ko'rish urinishi + diagnostika
python scripts/smoke_job.py         # run_view_job (2 ko'rish) + subscribe_one (yaroqsiz cookie -> "login")
```

---

## ⚙️ `.env` sozlamalari

| O'zgaruvchi | Majburiy | Tavsif |
|---|---|---|
| `BOT_TOKEN` | ✅ | @BotFather dan olingan token |
| `OWNER_ID` | — | Ruxsat berilgan Telegram user ID lar, vergul bilan (`123,456`). **Bo'sh qoldirsangiz:** shaxsiy chatda botga birinchi `/start` yozgan foydalanuvchi egasi bo'ladi va bu DB ga yoziladi. Keyin `/id` bilan ID ni bilib, shu yerga yozib qo'ying. |
| `ALLOW_CLAIM` | — | `1` (standart) — birinchi `/start` yozgan egasi bo'ladi; `0` — faqat `OWNER_ID` ishlaydi |
| `MAX_WORKERS` | — | Bir vaqtda ishlaydigan brauzer (worker) soni, standart `2`. 256–512 MB serverda `1` qiling |
| `DEFAULT_WATCH_SECONDS` | — | Standart tomosha vaqti, soniya (standart `45`, kamida `10`) |
| `DEFAULT_LIVE_MINUTES` | — | Standart live ushlash vaqti (standart `10`) |
| `MAX_VIEWS_PER_JOB` | — | Bitta vazifada maksimal ko'rish/tomoshabin (standart `200`) |
| `LOW_BANDWIDTH` | — | `1` — rasm va shriftlarni bloklab trafikni tejaydi |
| `AUTO_INSTALL_BROWSER` | — | `1` — Chromium topilmasa avtomatik o'rnatadi. Docker da `0` |
| `DATA_DIR` | — | Ma'lumotlar papkasi (SQLite + akkaunt cookie fayllari). Docker da `/data` |
| `PUBLIC_URL` | — | Webhook uchun tashqi HTTPS manzil. Render da `RENDER_EXTERNAL_URL` avtomatik olinadi |
| `WEBHOOK_SECRET` | — | Webhook uchun maxfiy token (Render blueprint avtomatik generatsiya qiladi) |
| `PORT` | — | Webhook server porti (Render o'zi beradi) |
| `FORCE_POLLING` | — | `1` — polling boshlashdan oldin mavjud webhook ni majburan o'chiradi. Standart `0`: webhook o'rnatilgan bo'lsa polling ishga tushmaydi (Render'dagi nusxani tasodifan o'chirib qo'ymaslik uchun) |
| `SMM_API_URL` / `SMM_API_KEY` | — | SMM panel (Perfect Panel / standart API v2) — yoqilsa menyuda «🏪 SMM» paydo bo'ladi |
| `PROXY_TEST_CONCURRENCY` | — | Proksilarni bir vaqtda tekshirish soni (standart `15`) |
| `LOG_LEVEL` | — | `INFO` (standart), `DEBUG` |

---

## ☁️ Bepul serverga joylashtirish

### 1-variant: Render.com (bepul, webhook rejimi) — tavsiya etiladi

Render free: 512 MB RAM, HTTPS domen avtomatik, `RENDER_EXTERNAL_URL` avtomatik → bot **webhook rejimida** ishlaydi (polling emas). 15 daqiqa xabar bo'lmasa uxlaydi; Telegram keyingi xabarni webhook orqali yuborganda uyg'onadi (birinchi javob 30–60 s).

**Blueprint orqali (2 daqiqa):**

1. Loyihani GitHub repo ga yuklang (`.env` git ga tushmaydi — `.gitignore` da):
   ```bash
   git init
   git add .
   git commit -m "BoostTube bot"
   git branch -M main
   git remote add origin https://github.com/<SIZNING_LOGIN>/boosttube.git
   git push -u origin main
   ```
2. [dashboard.render.com](https://dashboard.render.com) → **New → Blueprint** → reponi ulang.
3. Render `render.yaml` ni o'qiydi. `BOT_TOKEN` so'ralganda tokenni kiritasiz (u git ga yozilmaydi). `OWNER_ID` hozircha bo'sh — botga birinchi `/start` yozganingizda egasi bo'lasiz (ID ingiz bot xabarida ko'rinadi), keyin Render → Environment → `OWNER_ID` ga qo'shib qo'yasiz (shunda qayta ishga tushganda ham egasi saqlanadi).
4. **Apply** → qurilish ~3–5 daqiqa (Chromium o'rnatiladi) → bot ishga tushadi.
5. Telegramda botingizga `/start` yozing.

**Qo'lda (Blueprint siz):** Render → **New → Web Service** → repo → Language: **Docker** → Instance Type: **Free** → Environment variables:
`BOT_TOKEN=...`, `MAX_WORKERS=1`, `AUTO_INSTALL_BROWSER=0`, `LOW_BANDWIDTH=1`, `ALLOW_CLAIM=1`, `WEBHOOK_SECRET=<ixtiyoriy random>`. `PORT` ni qo'lda kiritmang — Render o'zi beradi. Health check path: `/health`.

> ⚠️ Render free da fayl tizimi vaqtinchalik: har restart/redeploy da proksilar, cookie akkauntlar va DB o'chadi. `OWNER_ID` ni albatta environment variable qilib qo'ying. Doimiy saqlash kerak bo'lsa — pastdagi variantlar.

### 2-variant: Docker (istalgan VPS / FadeHost / bot-hosting.net / Railway)

```bash
docker build -t boosttube .
docker run -d --name boosttube --restart unless-stopped \
  -e BOT_TOKEN=... -e OWNER_ID=123456789 -e MAX_WORKERS=1 \
  -v boosttube_data:/data \
  boosttube
```

- Konteyner ichida Chromium allaqachon o'rnatilgan (`AUTO_INSTALL_BROWSER=0`), ma'lumotlar `/data` volumida saqlanadi.
- `PUBLIC_URL` berilmasa bot **polling** rejimida ishlaydi (FadeHost, bot-hosting.net, VPS uchun qulay — 24/7, uyqu yo'q).
- `PUBLIC_URL=https://domen` berilsa — webhook rejimida ishlaydi.

**FadeHost / bot-hosting.net kabi ZIP yuklash hostlari:** `dist/` papkasida 2 ta tayyor arxiv bor:

- `dist/boosttube-ready.zip` — kod + **to'ldirilgan `.env`** (BOT_TOKEN bor, `MAX_WORKERS=1`, `AUTO_INSTALL_BROWSER=1`). Panelga shu faylni yuklasangiz, qo'shimcha sozlashsiz darhol ishga tushadi. ⚠️ Ichida bot tokeni bor — hech kimga yubormang va ochiq joyga qo'ymang!
- `dist/boosttube-deploy.zip` — `.env` siz toza kod (GitHub / Docker / ochiq joy uchun). Bunda `BOT_TOKEN` ni panelning Environment Variables bo'limiga kiritasiz.

Start buyrug'i: `python bot.py` (yoki Docker bo'lsa avtomatik `Dockerfile`). Bunday hostlarda RAM 256 MB bo'lishi mumkin — `MAX_WORKERS=1` qiling; ba'zi hostlar Chromium uchun yetarli RAM bermasa yoki kerakli tizim kutubxonalari bo'lmasa, bot ishga tushmasligi mumkin (loglarni tekshiring; Docker varianti ishonchliroq).

**Railway (CLI orqali tekshirilgan yo'l):** Railway `docker VOLUME` ni qabul qilmaydi — shuning uchun `Dockerfile` da volume yo'q, `/data` ga Railway Volume ulanadi. `PUBLIC_URL` berilmasa bot **polling** rejimida 24/7 ishlaydi (webhook bilan uxlab qolish yo'q). Bir vaqtda faqat bitta nusxa Telegram webhookiga egalik qilishi mumkin: Render nusxasi ishlayotgan bo'lsa, Railway'ga o'tishdan oldin uni **Suspend** qiling va eski webhookni o'chiring (`deleteWebhook`).

1. Railway CLI ni o'rnating va kiring: `npm i -g @railway/cli` → `railway login --browserless` (chiqqan havola/kodni brauzerda tasdiqlang).
2. Loyiha papkasida: `railway init --name boosttube` → `railway up -y --name boosttube --detach` (birinchi marta service yaratiladi).
3. Volume: `railway volume add --mount-path /data`.
4. Variables (`railway variable set ... --skip-deploys`): `BOT_TOKEN=...`, `OWNER_ID=<Telegram ID>`, `MAX_WORKERS=1`, `AUTO_INSTALL_BROWSER=0`, `LOW_BANDWIDTH=1`, `ALLOW_CLAIM=1`, `DATA_DIR=/data`. `PUBLIC_URL` bermang — polling rejimi ishlatiladi.
5. `railway up -y --detach` → `railway logs` da `Polling rejimida ishlayapti…` va `Brauzer tayyor` chiqishini tekshiring.

> Railway trial reja odatda cheklangan kredit beradi (masalan $5 / 30 kun) — tugasa servis to'xtaydi, shuning uchun Usage bo'limini kuzatib turing.

---

## 🤖 Botdan foydalanish

1. Botga `/start` → menyu chiqadi. (Agar `OWNER_ID` bo'sh bo'lsa, siz egasi bo'lasiz va ID ingiz ko'rsatiladi.)
2. **🧩 Proksilar → ➕ Qo'shish** — proksilarni tashlang (bir nechta qator yoki bo'sh joy bilan):
   ```
   185.1.2.3:8080
   185.1.2.4:8080:user:pass
   user:pass@185.1.2.5:8080
   socks5://user:pass@185.1.2.6:1080
   ```
   → **🔍 Tekshirish** — ishlaydiganlari yashil (✅), o'liklari ❌ bo'ladi. O'liklarni 🧹 tozalash yoki ♻️ qayta tekshirishga qaytarish mumkin.
3. **👁 Ko'rishlar** → YouTube havolasi (video, `youtu.be`, Shorts, live) → sonni tanlash (10/25/50/100 yoki o'zingiz yozasiz) → vazifa navbatga tushadi.
   - Vazifa xabari har 3 soniyada yangilanadi: bajarildi/bor, ✅/❌, workerlar, proksilar, vaqt, progress bar.
   - Tugallangach sabablar ko'rsatiladi (masalan: «YouTube bot tekshiruvi: 3», «Sahifa yuklanmadi: 1»).
   - **⏹ Bekor qilish** istalgan paytda ishlaydi (navbatdagi yoki ishlayotgan vazifani to'xtatadi).
4. **⏱ Watch time** → havola → sessiyalar soni → har biri necha daqiqa (5/10/30/60 yoki o'zingiz).
5. **🔴 Live tomoshabin** → live havola → tomoshabinlar soni → necha daqiqa ushlab turish.
6. **👥 Obunachilar**:
   - **👥 Akkauntlar → ➕ Akkaunt qo'shish** → YouTube akkaunt cookie faylini yuboring:
     - `.json` — Playwright `storage_state` (`{"cookies": [...], "origins": [...]}`) yoki oddiy cookie ro'yxati `[{...}]`
     - `cookies.txt` — Netscape formatidagi cookie fayli (brauzer kengaytmalari eksport qiladi)
   - **🚀 Obunachi yuborish** → kanal havolasi (`https://www.youtube.com/@handle` yoki `/channel/UC...`) → tasdiqlash. Bot har bir akkauntni alohida brauzer sessiyasida ochib, «Subscribe» tugmasini bosadi va «Subscribed» bo'lganini tekshiradi. Bir kanalga bir akkaunt faqat bir marta obuna bo'ladi.
   - Cookie ishlamasa (`Sign in` ko'rinsa) akkaunt 🚫 invalid bo'ladi. O'chirish: akkaunt yonidagi 🗑 tugmasi.
7. **⚙️ Sozlamalar** → workerlar (1–`MAX_WORKERS`), standart tomosha vaqti.
8. **📋 Vazifalar** → oxirgi 10 vazifa holati, faol vazifalarni bekor qilish.

### Nega ba'zi ko'rishlar «xato» bo'ladi?

| Sabab | Ma'nosi | Nima qilish kerak |
|---|---|---|
| YouTube bot tekshiruvi | YouTube «Sign in to confirm you're not a bot» ko'rsatdi | Proksi o'lik deb belgilanadi; residential/mobile proksi ishlating |
| Sahifa yuklanmadi | Proksi sekin yoki o'lik | Proksini tekshiring, o'ldini o'chiring |
| Proksi xatosi | Ulanish uzildi | Proksi almashtiring |
| Video ijro etilmadi | Pleer ishga tushmadi (yosh chegarasi, hudud bloki, o'chirilgan video) | Boshqa video bilan sinab ko'ring |
| Akkaunt kirmagan | Cookie eskirgan | Yangi cookie yuklang |
| Obuna tugmasi topilmadi | Kanal sahifasi yuklanmadi yoki tugma o'zgardi | Qayta urinib ko'ring / yangilanishni kuting |

---

## 🏪 SMM provayder (ixtiyoriy)

`.env` ga qo'shing:

```
SMM_API_URL=https://panel.example.com/api/v2
SMM_API_KEY=xxxxxxxxxxxxxxxx
```

Bot Perfect Panel / standart SMM API v2 bilan ishlaydi: `balance`, `services`, `add`, `status`. Yoqilgach menyuda «🏪 SMM» bo'limi paydo bo'ladi: balans, xizmat qidirish (kalit so'z), buyurtma berish (xizmat → havola → miqdor → tasdiqlash) va buyurtma holati. Bu — obunachi/ko'rishlarni **kafolatlangan** yetkazib berishning eng barqaror yo'li, lekin provayder hisobi va balansi talab qilinadi.

---

## 📁 Loyiha tuzilishi

```
bot.py                     # Kirish nuqtasi: polling / webhook, AccessMiddleware, startup/shutdown
boosttube/
  config.py                # .env va muhit o'zgaruvchilari
  db.py                    # SQLite: proxies, jobs, accounts, subs_log, settings, owner
  yt.py                    # YouTube havola tahlili + oEmbed (title, author)
  texts.py                 # Barcha o'zbekcha matnlar, progress/final xabarlar
  keyboards.py             # Inline klaviaturalar
  handlers.py              # FSM oqimlari: views, watch, live, subs, proxies, jobs, settings, SMM, help
  jobs.py                  # JobManager: navbat, ticker (3 s), bekor qilish, DB yangilash
  cookies.py               # Cookie normalizatsiyasi (storage_state / JSON ro'yxati / Netscape)
  smm.py                   # SMM API mijozi
  engine/
    proxy.py               # Proksi parsing, ipify orqali tekshirish, ProxyPool
    browser.py             # Chromium ishga tushirish, stealth, avto-o'rnatish
    views.py               # Ko'rish / watch time / live engine (resurs bloklash, reklama o'tkazish)
    subs.py                # Kanalga obuna bo'lish engine (cookie + proksi)
scripts/
  smoke_engine.py          # Haqiqiy YouTube da bitta urinish + diagnostika
  smoke_job.py             # run_view_job va subscribe_one smoke testlari
tests/                     # pytest: core, middleware, flows, e2e, webhook
Dockerfile, render.yaml, .dockerignore, requirements.txt, .env.example
```

---

## 🔐 Xavfsizlik

- `BOT_TOKEN` faqat `.env` yoki hosting Environment Variables da saqlanadi; `.env` `.gitignore` va `.dockerignore` ga kiritilgan.
- Bot faqat `OWNER_ID` / DB dagi egasi uchun ishlaydi. Boshqalar `/start` yozsa, ID si ko'rsatiladi va hech qanday amal bajarilmaydi.
- Cookie fayllar `DATA_DIR/accounts/` da saqlanadi (git ga tushmaydi). Ularni boshqalarga bermang.
- `WEBHOOK_SECRET` o'rnatilsa, webhook faqat Telegram yuboradigan maxfiy sarlavha bilan qabul qilinadi.

---

## ❓ Tez-tez so'raladigan savollar

**Bot ishga tushdimi?** — `python bot.py --self-test` (DB + brauzer) yoki webhook rejimida `GET /health` → `BoostTube OK`.

**«Chromium topilmadi» xatosi?** — `playwright install chromium --only-shell` yoki `AUTO_INSTALL_BROWSER=1` qoldiring.

**Render da birinchi xabar 30–60 soniya javobsiz qoldimi?** — Free servis uxlagan bo'ladi, webhook uni uyg'otadi; Telegram keyinroq qayta yuboradi. Biroz kuting yoki doimiy ishlaydigan host (FadeHost/bot-hosting.net/VPS) ishlating.

**Ko'rishlar «ok» bo'ldi, lekin YouTube hisoblagichida ko'rinmayapti?** — Proksisiz yoki datacenter proksi bilan yuborilgan ko'rishlar hisoblanmaydi. Residential proksi va 45+ soniya tomosha ishlating; hisoblagich har doim ham real vaqtda yangilanmaydi.

**Bir vaqtda nechta ko'rish ketadi?** — `MAX_WORKERS` ta (standart 2, Render free uchun 1). Har bir ko'rish ~45 s + yuklanish vaqti, ya'ni 1 worker bilan soatiga ~60–70 ko'rish.
