# Yaponcha Anime Cafe

## Kelishilgan talablar

- Mehmonlar sayti kafe, menyu, manzil va aloqa ma'lumotlarini ko'rsatadi. Stol QR-kodi kelajakdagi yaponcha-anime-cafe.uz bosh sahifasini ochadi.
- Prototip dizayni, to'rt til va har ochilishdagi kirish oynasi saqlanadi. Dastlabki til o'zbekcha. Gacha animatsiyasi kassadagi apparatga yo'naltiradi.
- Django REST Framework menyuni taqdim etadi. React va Vite mehmonlar sayti hamda `/admin/` manzilidagi maxsus boshqaruv panelini ishlatadi.
- Category majburiy, SubCategory ixtiyoriy va tanlangan kategoriyaga tegishli. Issiq va muzli variantlar alohida mahsulot. Mahsulot narxi, cover rasmi, to'rt tildagi nomi va tavsifi, draft/public holati bor.
- Mahsulot biriktirilgan kategoriya faqat mahsulot ko'chirilganidan yoki o'chirilganidan keyin o'chiriladi. Draft mahsulot API orqali berilmaydi.
- Mahalliy ish muhiti ishlatiladi. Buyurtma, to'lov, bron, yetkazish va kassa integratsiyasi hajmga kirmaydi.

## Implementatsiya rejasi

- [x] Backend konfiguratsiyasi, modellar, migratsiya, admin va ommaviy menyu API.
- [x] Prototip menyusini boshlang'ich katalog sifatida import qilish.
- [x] React sahifasi, menyu, tarjimalar, kirish oynasi va Gacha.
- [x] Admin/API va frontend oqimlarini localhostda tekshirish, ishga tushirish yo'riqnomasini yozish.

## O'zgarishlar

- 2026-11-30. Talablar va implementatsiya rejasi yozildi. Keyingi ishlarda bajarilgan o'zgarishlar va tekshiruvlar shu bo'limga qo'shiladi.
- 2026-11-30. Backend, katalog importi va React frontend tayyorlandi. Django testlari va Vite buildi o'tdi. Mobil Chrome'da kirish oynasi, mahsulot rasmi va tafsilotlari, kategoriya va til almashtirish hamda Gacha tekshirildi. Localhost orqali Django admin login sahifasi va menyu API tekshirildi.
- 2026-11-30. Admin mahsulotlar ro'yxatidan holatni bevosita tahrirlash qo'shildi. Test admin orqali yangi kategoriya va rasmli mahsulot yaratishni, mahsulotni e'lon qilish va yashirish natijalarini ochiq API orqali tekshiradi. Jami 5 ta Django testi o'tdi. Migratsiya talab qilinmadi.
- 2026-11-30. Backend lokal `yaponcha` PostgreSQL bazasiga o'tkazildi. Django migratsiyalari qo'llandi va bo'sh bazaga 3 kategoriya, 3 subkategoriya va 42 mahsulot import qilindi. PostgreSQL'da 5 ta Django testi, localhost API va mobil Chrome oqimlari o'tdi.
- 2026-11-30. `seed_local_admin` buyrug'i qo'shildi. Lokal PostgreSQL'da `admin@yaponcha.uz` hisobi yaratildi. Login va buyruqni takror ishga tushirish tekshirildi.
- 2026-11-30. `/admin/` manzilida Yaponcha brendiga mos React admin panel ishga tushirildi. Mahsulotlar hisoblagichi, qidiruv, kategoriya va holat filtrlari, tezkor e'lon/yashirish va to'rt tilli tahrirlash qo'shildi. Django sessiyasi, CSRF va xodim ruxsatlari bilan himoyalangan admin API yaratildi. 7 ta Django testi, Vite buildi va Chrome'dagi login, mahsulot oynasi, kategoriyalar, mobil ko'rinish va chiqish tekshiruvlari o'tdi.
- 2026-11-30. Admin panel dizayni yangilandi. Navigatsiya va katalog alohida komponentlarga ajratildi. Ro'yxatlarga tartiblash, 10 tadan sahifalash va filtrlarni tozalash qo'shildi. Mobil ekranda yozuvlar kartalarda ko'rinadi. Login va tahrirlash oynalari yangilandi, tarjima to'liqligi belgilari qo'shildi. Vite buildi va desktop hamda mobil Chrome tekshiruvlari o'tdi.
- 2026-11-30. Mehmonlar sayti dastlabki och va qorong'i palitra asosida qayta yig'ildi. Bosh ekran, menyu kartalari, galereya, tashrif bo'limi va kirish oynasi yangilandi. Admin va mehmonlar sayti brend, tugma, tanlov, holat belgisi va dialog komponentlaridan birgalikda foydalanadi. Vite buildi, Chrome'da mahsulot oynasi, til tanlash, Gacha, admin login, tahrirlash oynasi, filtrlar, sahifalash va mobil ko'rinish tekshiruvlari o'tdi.
- 2026-11-30. Mobil menyuga to'rt tildagi nomlar bo'yicha qidiruv, guruhlarga tez o'tish va Matcha natijalariga havola qo'shildi. Prototipdagi yuruvchi tasma, mobil menyu karuseli va ikki mavzudagi chiziqli fon qaytarildi. Dialog ochilganda fon mahkamlanadi va yopilganda oldingi skroll joyi tiklanadi. Admin panelda galereya va ish vaqti bo'limlari qo'shildi. PostgreSQL migratsiyalari o'tdi, 8 ta rasm yuklandi. 9 ta Django testi, Vite buildi va Chrome tekshiruvlari o'tdi.
- 2026-11-30. Admin login va boshqaruv paneliga o'zbek, rus, ingliz va yapon tillari qo'shildi. Tanlangan til katalog va galereyadagi nomlarga, formalar, xabarlar va sana formatiga qo'llanadi. Parol ko'rinishi ko'z ikonkasi orqali boshqariladi. Bosh ekran va galereya rasmlariga hover qo'shildi. Yandex Maps iframe Manzil bo'limida kafeni ko'rsatadi va karta kafe manzilini yangi tabda ochadi.
- 2026-11-30. Bosh sahifadagi Irasshaimase salomlashuvi birinchi prototip uslubidagi nutq pufagida, sarlavha ustida ko'rsatiladi. Matn va Midori rasmi kattalashtirildi. Vite buildi va 320, 390, 1440 px Chrome tekshiruvi o'tdi.
- 2026-11-30. Rasmiy `images/logo.jpg` bosh sahifa headeri va footeriga, admin paneliga hamda brauzer ikonkasiga ulandi. Lokal build rasmni o'zgartirmasdan `dist/images/logo.jpg` manziliga chiqaradi.
- 2026-12-03. Lokal 8000-port band bo‘lgani uchun Django 8001-portda, Vite odatdagi 5173-portda ishga tushirildi. Vite backend manzilini `YAPONCHA_BACKEND_URL` orqali qabul qiladi. Sayt, admin va API javoblari tekshirildi.
- 2026-12-03. Anjira loyihasidagi sakura animatsiyasi bosh sahifaga CSS orqali moslandi. Gulbarglar yorug‘ va qorong‘i mavzularda ko‘rinadi, mobil ekranda soni kamayadi va qurilmaning animatsiyani kamaytirish sozlamasiga moslashadi. Vite buildi va Chrome tekshiruvi o‘tdi.
- 2026-12-03. Mehmonlar saytiga ikkita original piksel maskot qo'shildi. Momo mushugi Desksprite fizikasi bilan sudraladi va qo'yib yuborilganda uloqtiriladi. Sora kuchugi Webmeji orqali pastda yuradi va ekran yon chetlariga chiqib o'rmalaydi. O'ng pastdagi panja tugmasi ikkisini yashiradi yoki ko'rsatadi. Harakatni kamaytirish yoqilganida maskotlar dastlab yashiriladi. Chrome'da sudrash, uloqtirish, o'rmalash, yashirish va mobil o'lcham tekshirildi.
- 2026-12-03. Momo va Sora ekran pikseliga mos butun o‘lchamda chiziladi. Yumshoq soyalar olib tashlandi va Momo qorong‘i fonda yaxshiroq ajralishi uchun rangi ochildi. Chrome’da DPR 1, 1.25, 1.5 va 2, sudrash, uloqtirish hamda o‘rmalash tekshirildi. Vite buildi o‘tdi.
- 2026-12-04. `YAPONCHA_Refined_English.pdf` bo‘yicha `seed_refined_menu` yozildi. PDFning 3–20-betlaridagi 75 ta menyu pozitsiyasi va qo‘shimcha 3 kategoriya hamda 18 subkategoriyaga joylandi. 9 ta ichimlikning issiq va muzli variantlari ajratilgach, jami 84 ta ommaviy yozuv hosil bo‘ladi. Nomlar va tavsiflar to‘rt tilda, narxlar so‘mda. Barchasi `images/logo.jpg` dan ko‘chirilgan bitta test rasmini ishlatadi. Import vaqtinchalik PostgreSQL test bazasida tekshirildi, 11 ta Django testi o‘tdi. Amaldagi lokal menyu o‘z joyida qoldi.
- 2026-12-04. Lokal `yaponcha` PostgreSQL bazasidagi 43 ta eski mahsulot va menyu tuzilmasidan zaxira olindi. `seed_refined_menu` bir tranzaksiyada eski katalogni PDF menyusi bilan almashtirdi. `Test` kategoriyasi va prototipdagi ichimlik subkategoriyalari olib tashlandi. API 3 kategoriya va 18 subkategoriya bo‘yicha jami 84 ta mahsulot qaytaradi. Ichimliklar 57, taomlar 13, shirinliklar 14 ta. API javobidagi narxlar, nomlar va bo‘limlar seed bilan mosligi hamda barcha kartalar `/media/products/refined-menu-placeholder.jpg` rasmini ochishi tekshirildi. Eski menyuning vaqtinchalik zaxirasi `/tmp/yaponcha-menu-before-import-9lc6tb7h.json` faylida.
- 2026-12-04. Django `127.0.0.1:8000` va Vite `127.0.0.1:5173` manzillarida ishga tushirildi. Vite orqali bosh sahifa, admin manzili, menyu API va umumiy JPEG rasm HTTP orqali tekshirildi.
- 2026-12-04. `images/yaponcha_logo.svg` mehmonlar sayti, admin paneli, brauzer faviconi va sayt metama’lumotlariga ulandi. iOS bosh ekrani uchun shu SVG’dan 180×180 PNG ikonka chiqarildi. Vite buildi hamda Chrome’da 1440 va 390 px sahifalarda logo yuklanishi va o‘lchami tekshirildi.
- 2026-12-04. Sayt va admin panelidagi umumiy logo komponentining oq foni olib tashlandi. SVG qorong‘i mavzuda ochroq ranglarda chiziladi. Vite buildi o‘tdi, Chrome’da bosh sahifa va admin loginida ikkala mavzu tekshirildi.
- 2026-12-04. [deployment_rejasi.md](deployment_rejasi.md) yozildi. Hetzner Cloud, Ubuntu, PostgreSQL, Gunicorn va systemd, Vite build va PM2, Nginx, DNS/TLS, PDF menyusini yuklash, yangi reliz va rollback bosqichlari amaldagi repo hamda Kanri deploymentiga asoslandi. WSGI, collectstatic, systemd unit va Nginx orqali frontend, API, admin hamda rasm yo‘llari vaqtinchalik lokal muhitda tekshirildi. VPS o‘zgarishlari deploy bosqichiga qoldirildi.
- 2026-12-08. Hetzner VPS’da SSH, PostgreSQL, Nginx, PM2 va production env sozlash yakunlandi. Lokal repoga Gunicorn WSGI va production Django sozlamalari, systemd, PM2 va Nginx konfiguratsiyalari qo‘shildi. Vite buildi, Django production moduli va PM2 konfiguratsiyasi lokal tekshirildi.

## Localhostda ishga tushirish

1. PostgreSQL serverini ishga tushiring. Yangi checkoutda `backend/.env.example` faylidan `backend/.env` nusxasini yarating va baza parolini shu yerda kiriting. Standart lokal manzil `127.0.0.1:5432`, baza nomi `yaponcha`. PDF menyusini yuklash ixtiyoriy va faqat bo‘sh katalogda ishlaydi. `seed_refined_menu --dry-run` PDF bo‘limlari va yozuvlar sonini bazaga murojaat qilmasdan chiqaradi.

   ```sh
   cd backend
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   .venv/bin/python manage.py migrate
   .venv/bin/python manage.py seed_refined_menu
   .venv/bin/python manage.py seed_cafe_gallery
   .venv/bin/python manage.py seed_local_admin
   .venv/bin/python manage.py runserver 127.0.0.1:8000
   ```

2. Alohida terminalda loyiha ildizidan frontendni yoqing.

   ```sh
   cd frontend
   npm ci
   npm run dev -- --host 127.0.0.1
   ```

3. Mehmonlar sayti [127.0.0.1:5173](http://127.0.0.1:5173), admin panel [127.0.0.1:5173/admin/](http://127.0.0.1:5173/admin/) va ommaviy API [127.0.0.1:5173/api/menu/](http://127.0.0.1:5173/api/menu/) manzillarida ochiladi. Seed uchun `LOCAL_ADMIN_EMAIL` va `LOCAL_ADMIN_PASSWORD` qiymatlarini `backend/.env` faylida belgilang. Admin login maydonida email ishlatiladi.

## Tekshiruv buyruqlari

```sh
backend/.venv/bin/python backend/manage.py test menu
backend/.venv/bin/python backend/manage.py makemigrations --check --dry-run
npm --prefix frontend run build
```

## Implementatsiya qarorlari

- Backend PostgreSQL sozlamalarini `backend/.env` faylidan oladi. Shu fayl Git ro'yxatidan chiqarilgan. Vite yagona manzildan ishlash uchun Django admin, menyu API, statik fayllar va yuklangan rasmlarni Django'ga yo'naltiradi.
- Django'ning standart paneli xodim hisoblari va ruxsatlarini boshqarish uchun `/django-admin/` manzilida. Menyu uchun xodimlar React paneldagi `/admin/` manzilidan foydalanadi.
- Galereya va ish vaqti `/api/cafe/` orqali olinadi. Migratsiya haftalik 09:00–23:00 jadvalini kiritadi. `seed_cafe_gallery` bo'sh galereyaga 8 ta boshlang'ich rasm yuklaydi. Maxsus sana Toshkent vaqti bilan haftalik jadvaldan ustun turadi. Ochilish va yopilish vaqtlari bitta kalendar kuniga tegishli.
- `import_prototype_menu` eski prototipdan 3 kategoriya, 3 subkategoriya va 42 mahsulotni yuklaydi. Restoranning yangi katalogi uchun `seed_refined_menu` va `backend/menu/refined_menu.json` ishlatiladi. Seed bazadagi menyuni almashtirib yubormaslik uchun bo‘sh katalogni talab qiladi.
- Prototipdagi ichimlik qo'shish haqidagi lavha tahririy kontent sifatida qoldi. Mahsulot kartalari va ularning narxlari admin orqali boshqariladi.

- Maskot manbalari lokal saqlanadi. DeskSprite 2.1.0 MIT litsenziyali va `43c7437672ea589a0f184284f0900299be004e67` versiyasidan olingan. Webmeji Unlicense litsenziyali va `1300e8dd8a12daa646ef272d271fbe8bd25b6748` versiyasidan olingan. Webmeji React komponenti yopilganda taymer va tinglovchilarni tozalash uchun moslandi. [DeskSprite](https://github.com/welltilln/desksprite) · [Webmeji](https://github.com/lars-rooij/webmeji)
