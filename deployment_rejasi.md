# Yaponcha Anime Cafe uchun Hetzner deploy rejasi

2026-yil 4-dekabr. Reja Ubuntu 24.04 LTS o‘rnatilgan bitta Hetzner Cloud VPS va bitta asosiy domen uchun yozildi. Namunalarda `yaponcha-anime-cafe.uz` ishlatiladi. Agar sotib olingan domen boshqacha bo‘lsa, DNS, Django, Nginx, sertifikat va frontend metama’lumotlarida bir xil domenni ishlating. `VPS_IP`, `ADMIN_IPV4`, `OWNER`, `REPO` va `CERT_EMAIL` qiymatlarini o‘zingiznikiga almashtiring.

Bu hujjatdagi konfiguratsiyalar birinchi deployda yaratiladi. Har bir bo‘limdagi buyruqlarni lokal kompyuter yoki VPS uchun ko‘rsatilgan joyda bajaring va natijani tekshirib keyingisiga o‘ting.

## 1. Ishlash sxemasi va loyiha tahlili

```text
Mehmon yoki xodim → https://yaponcha-anime-cafe.uz → Nginx :443
    / va /admin/     → 127.0.0.1:3000  PM2 ostidagi React build
    /api/            → 127.0.0.1:8000  systemd ostidagi Gunicorn + Django
    /django-admin/   → 127.0.0.1:8000  Django ichki admini
    /static/         → joriy relizning collectstatic natijasi
    /media/          → relizlar o‘rtasida saqlanadigan mahsulot va galereya rasmlari

Django → PostgreSQL 127.0.0.1:5432
```

| Repodagi holat | VPS uchun qaror |
| --- | --- |
| `backend/config/settings.py` da `DEBUG=True`, localhost hostlari va lokal secret ishlatilgan | Alohida `config.settings_production`, VPSdagi yopiq env fayl |
| `config/wsgi.py` va Gunicorn dependency hozir yo‘q | WSGI kirish fayli va Gunicorn qo‘shiladi |
| Vite development proxy orqali API ishlaydi | Nginx bir domen ichida `/api/` va `/django-admin/` ni Django’ga uzatadi |
| React `/admin` va `/admin/` da admin dasturini yuklaydi | PM2 build qilingan `dist` ni SPA rejimida tarqatadi, shuning uchun sahifani bevosita ochish va refresh ishlaydi |
| Admin Django sessiyasi va CSRF tokenini ishlatadi | HTTPS, o‘sha domen va Nginx bergan ishonchli proto header |
| Menu va galereya rasmlari Django `ImageField` orqali saqlanadi | Uploadlar umumiy media papkasida qoladi, Nginx ularni o‘qiydi |
| PDFdan olingan katalog `backend/menu/refined_menu.json` da | Birinchi ishga tushirishda seed yoki mavjud katalogni ko‘chirish varianti tanlanadi |

Kanri loyihasidagi `backend/deploy/kanri-api.service`, `backend/deploy/nginx/kanri.conf` va `frontend/ecosystem.config.js` dagi oqimdan foydalanildi. Yaponchada shu tuzilma Django WSGI, statik Vite build, bir repo va VPSdagi media papkasiga moslandi.

Ubuntu 24.04 LTS va Node.js 24 LTS shu rejaning tanlovi. PostgreSQL ham shu VPSda bo‘lgani uchun boshlanishiga 2 vCPU va 4 GB RAM qulay, ayniqsa build ham VPSda bajarilsa. Mavjud VPS kichikroq bo‘lsa, avval `free -h` va `df -h` ni tekshiring. Build xotiraga sig‘masa, mos Node versiyasida tayyorlangan `frontend/dist` artefaktini relizga ko‘chirish yoki serverni kattalashtirish mumkin. [Vite 7 Node talabi](https://v7.vite.dev/guide/migration.html) · [Vite build va tarqatish](https://vite.dev/guide/static-deploy.html)

## 2. Hetzner Cloud va birinchi SSH kirish

### 2.1. Lokal kompyuterda SSH kaliti

Mavjud maxsus kalit bo‘lsa, shu kalitning ochiq qismini ishlating. Yangi kalit uchun lokal terminalda quyidagini bajaring va passphrase belgilang.

```bash
ssh-keygen -t ed25519 -a 64 -f ~/.ssh/yaponcha_hetzner -C "yaponcha-vps"
cat ~/.ssh/yaponcha_hetzner.pub
```

Hetzner Console’ga `.pub` fayli mazmunini kiriting. Shaxsiy kalit lokal kompyuterda saqlanadi.

### 2.2. Hetzner Console’da VPS

1. Kerakli Cloud Project’ni oching. VPS allaqachon yaratilgan bo‘lsa, `Servers` bo‘limida uni tanlab, OS, Primary IP, firewall va SSH holatini tekshiring. Shu VPS bilan davom eting.
2. Server hali yaratilmagan bo‘lsa, `Servers → Add Server` ni oching. Ubuntu 24.04, mavjud tarifga mos resurs va foydalanuvchilarga mantiqan yaqin lokatsiyani tanlang. Server nomi uchun `yaponcha-prod` ishlating.
3. Public IPv4 biriktiring. Public IPv6’ni ishlatmoqchi bo‘lsangiz, uni ham biriktiring, keyin Nginx va DNS orqali alohida sinang.
4. Yaratishdan oldin SSH kalitini tanlang. Avvaldan yaratilgan VPSga yangi kalit kerak bo‘lsa, mavjud SSH orqali `authorized_keys` ga kiriting yoki Console/Rescue’dan foydalaning. Project’ga kalit qo‘shish mavjud VPSni o‘z-o‘zidan yangilamaydi.
5. `Firewalls` da `yaponcha-web` yarating, qoidalarni kiriting va `Resources` orqali aynan shu VPSga biriktirilganini tekshiring.

| Inbound | Manba |
| --- | --- |
| TCP 22 | Joriy administratorning public IPv4 manzili `ADMIN_IPV4/32`. IPv6 orqali SSH kerak bo‘lsa tegishli `/128` ham |
| TCP 80 | `0.0.0.0/0` va IPv6 ishlatilganda `::/0` |
| TCP 443 | `0.0.0.0/0` va IPv6 ishlatilganda `::/0` |

Outbound dastlab standart holatda qoladi. 3000, 8000 va 5432 ichki portlar. Joriy internetingizning public IP manzili o‘zgarsa, SSH uchun firewall manbasini avval Hetzner Console’da yangilang. Hetzner Backups disk nusxalarini olish uchun yoqilishi mumkin. PostgreSQL va media uchun alohida tekshiriladigan zaxira 11-bo‘limda. [Hetzner server yaratish](https://docs.hetzner.com/cloud/servers/getting-started/creating-a-server/) · [Hetzner firewall](https://docs.hetzner.com/cloud/firewalls/faq/) · [Hetzner Backup va Snapshot](https://docs.hetzner.com/cloud/servers/backups-snapshots/overview/)

### 2.3. Admin va xizmat foydalanuvchilari

Lokal terminaldan kiring. Mavjud VPS boshqa administrator hisobi bilan berilgan bo‘lsa, uning loginidan foydalaning.

```bash
ssh -i ~/.ssh/yaponcha_hetzner root@VPS_IP
```

Yangi Ubuntu VPS’da root sessiyasida quyidagilarni bajaring. `deploy` login, Git, build va PM2 uchun. `yaponcha` Gunicorn uchun alohida system user.

```bash
adduser deploy
usermod -aG sudo deploy
install -d -m 0700 -o deploy -g deploy /home/deploy/.ssh
install -m 0600 -o deploy -g deploy /root/.ssh/authorized_keys /home/deploy/.ssh/authorized_keys
adduser --system --group --no-create-home yaponcha
```

Eski `deploy` foydalanuvchisi mavjud bo‘lsa, uning `authorized_keys` fayliga kerakli ochiq kalitni qo‘shing. Ikkinchi lokal terminaldan `deploy` SSH va sudo ishlashini tekshiring.

```bash
ssh -i ~/.ssh/yaponcha_hetzner deploy@VPS_IP
sudo -v
```

Root ulanishi hali ochiq turganida `/etc/ssh/sshd_config.d/01-yaponcha.conf` faylini `sudoedit` orqali yarating.

```text
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
```

```bash
sudo sshd -t
sudo sshd -T | grep -E '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication) '
sudo systemctl reload ssh
```

Yangi SSH sessiyasi ochilib, `sudo -v` ishlagandan keyin dastlabki root sessiyasini yoping. Ulanish uzilsa, Hetzner Console’dan sozlamani tekshirish mumkin. VPS OS’ida UFW allaqachon faol bo‘lsa, u ham SSH, 80 va 443 uchun mos qoidalarga ega bo‘lsin. [Ubuntu OpenSSH Server](https://documentation.ubuntu.com/server/how-to/security/openssh-server/)

## 3. Ubuntu paketlari va papkalar

Quyidagi va keyingi server buyruqlari `deploy` sessiyasida bajariladi.

```bash
sudo apt update
sudo apt upgrade
sudo apt install -y git curl ca-certificates gnupg openssl rsync dnsutils \
  python3 python3-venv postgresql postgresql-client nginx certbot python3-certbot-nginx
sudo systemctl enable --now postgresql nginx
python3 --version
psql --version
nginx -v
```

`/var/run/reboot-required` mavjud bo‘lsa, birinchi sozlashda qayta yuklash uchun oynani tanlang va keyin qaytadan SSH orqali kiring.

Node.js 24’ni NodeSource APT repozitori orqali o‘rnatish namunasi. Repo kaliti faqat shu manbaga biriktiriladi. Mavjud VPS’da boshqa Node repozitori o‘rnatilgan bo‘lsa, avval `apt-cache policy nodejs` orqali manbalarni tekshiring.

```bash
sudo install -d -m 0755 /etc/apt/keyrings
NODE_KEY="$(mktemp)"
curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key -o "$NODE_KEY"
sudo gpg --batch --yes --dearmor -o /etc/apt/keyrings/nodesource.gpg "$NODE_KEY"
rm -- "$NODE_KEY"
sudo chmod 0644 /etc/apt/keyrings/nodesource.gpg
echo 'deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_24.x nodistro main' | \
  sudo tee /etc/apt/sources.list.d/nodesource.list >/dev/null

sudo apt update
apt-cache policy nodejs
sudo apt install -y nodejs
node --version
npm --version
npm install --global --prefix "$HOME/.local" pm2@6 serve@14
"$HOME/.local/bin/pm2" --version
"$HOME/.local/bin/serve" --version
```

Node versiyasi `v24` bilan boshlanishini va `command -v node` qiymati `/usr/bin/node` ekanini tekshiring. Quyidagi PM2 faylida shu manzil ishlatiladi. [NodeSource tarqatmalari](https://github.com/nodesource/distributions) · [PM2 process konfiguratsiyasi](https://pm2.keymetrics.io/docs/usage/application-declaration/)

```bash
sudo install -d -m 0755 -o deploy -g deploy /srv/yaponcha /srv/yaponcha/releases
sudo install -d -m 0755 /srv/yaponcha/shared
sudo install -d -m 2750 -o yaponcha -g www-data /srv/yaponcha/shared/media
sudo install -d -m 0700 -o deploy -g deploy /srv/yaponcha/backups
sudo install -d -m 0750 -o root -g yaponcha /etc/yaponcha
```

```text
/srv/yaponcha/repo/               Git checkout
/srv/yaponcha/releases/<sha>/     alohida reliz, venv, frontend/dist va staticfiles
/srv/yaponcha/current             faol relizga symlink
/srv/yaponcha/shared/media/       backend yozadi, Nginx o‘qiydi
/srv/yaponcha/backups/            yopiq lokal zaxiralar
/etc/yaponcha/yaponcha.env         maxfiy production sozlamalari
```

## 4. PostgreSQL va maxfiy sozlamalar

PostgreSQL ichidagi alohida login va bazani birinchi marta yarating. Rol superuser vakolatiga ega emas. Parol uchun `openssl rand -hex 32` bilan tasodifiy qiymat yaratib, parol menejeriga yozing.

```bash
sudo -u postgres psql
```

```sql
CREATE ROLE yaponcha_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
\password yaponcha_app
CREATE DATABASE yaponcha OWNER yaponcha_app ENCODING 'UTF8';
\q
```

```bash
psql -h 127.0.0.1 -U yaponcha_app -d yaponcha -W -c 'SELECT current_database(), current_user;'
sudo -u postgres psql -Atc 'SHOW listen_addresses;'
sudo ss -lntp | grep ':5432'
```

Tekshiruvda PostgreSQL faqat loopback manzillarda turganini ko‘ring. Agar yangi VPS configida PostgreSQL barcha interfeyslarga bog‘langan bo‘lsa, `sudo -u postgres psql -c "ALTER SYSTEM SET listen_addresses TO 'localhost'"` buyrug‘idan keyin `sudo systemctl restart postgresql` qiling va qayta tekshiring.

Quyidagi faylni faqat VPS’da yarating. Faylga DB roli uchun yaratilgan parolni va `openssl rand -hex 48` bilan yaratilgan alohida Django secret’ni kiriting. Secret shu muhit uchun barqaror qoladi. Uni almashtirish sessiyalar va imzolangan qiymatlarga ta’sir qiladi.

```bash
sudoedit /etc/yaponcha/yaponcha.env
sudo chown root:yaponcha /etc/yaponcha/yaponcha.env
sudo chmod 0640 /etc/yaponcha/yaponcha.env
```

```dotenv
DJANGO_SECRET_KEY=REPLACE_WITH_NEW_SECRET
DJANGO_ALLOWED_HOSTS=yaponcha-anime-cafe.uz
DJANGO_CSRF_TRUSTED_ORIGINS=https://yaponcha-anime-cafe.uz
DJANGO_HSTS_SECONDS=0
DB_NAME=yaponcha
DB_USER=yaponcha_app
DB_PASSWORD=REPLACE_WITH_DATABASE_PASSWORD
DB_HOST=127.0.0.1
DB_PORT=5432
```

GitHub, frontend env yoki loglarga bu faylni qo‘ymang. Lokal `seed_local_admin` productionda `DEBUG=False` sababli ishlamaydi. Production admini interaktiv Django buyrug‘i bilan yaratiladi. [Django deploy checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)

## 5. Relizdan oldin repoda yaratiladigan fayllar

Quyidagi o‘zgarishlar lokal repoda qilinadi va deploy qilinadigan commitga qo‘shiladi. Kanri’dagi kabi server konfiguratsiyalari uchun bu repoda `deploy/` papkasi tanlandi.

### 5.1. WSGI va Gunicorn

`backend/requirements.txt` ga quyidagi qatorni qo‘shing.

```text
gunicorn>=23,<27
```

`backend/config/wsgi.py` fayli.

```python
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()
```

systemd production modulini environment orqali tanlaydi. Lokal `manage.py` odatdagi `config.settings` bilan ishlashda davom etadi. [Django + Gunicorn](https://docs.djangoproject.com/en/5.2/howto/deployment/wsgi/gunicorn/)

### 5.2. Production Django sozlamalari

`backend/config/settings_production.py` fayli. Env fayli bazaviy modul importidan oldin o‘qiladi, chunki DB sozlamalari bazaviy modul yuklanishida tuziladi.

```python
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

ENV_FILE = Path(os.environ.get("YAPONCHA_ENV_FILE", "/etc/yaponcha/yaponcha.env"))
if not ENV_FILE.is_file():
    raise ImproperlyConfigured(f"Production env file does not exist: {ENV_FILE}")
load_dotenv(ENV_FILE)

REQUIRED_ENV = (
    "DJANGO_SECRET_KEY",
    "DJANGO_ALLOWED_HOSTS",
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
    "DB_HOST",
    "DB_PORT",
)
missing = [
    key for key in REQUIRED_ENV
    if not os.environ.get(key, "").strip() or os.environ[key].startswith("REPLACE_")
]
if missing:
    raise ImproperlyConfigured(f"Fill production settings: {', '.join(missing)}")

from .settings import *  # noqa: E402,F403

DEBUG = False
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
ALLOWED_HOSTS = [host.strip() for host in os.environ["DJANGO_ALLOWED_HOSTS"].split(",") if host.strip()]
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ["DJANGO_CSRF_TRUSTED_ORIGINS"].split(",")
    if origin.strip()
]
WSGI_APPLICATION = "config.wsgi.application"

STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_ROOT = Path(os.environ.get("YAPONCHA_MEDIA_ROOT", "/srv/yaponcha/shared/media"))
FILE_UPLOAD_PERMISSIONS = 0o640
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o2750

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "0"))
```

`ALLOWED_HOSTS` ga domen protokolsiz yoziladi, `CSRF_TRUSTED_ORIGINS` esa `https://` bilan. `/api/` bir domen ostida ishlagani uchun CORS sozlamasi kerak bo‘lmaydi. Nginx `X-Forwarded-Proto` ni o‘zi belgilashi va Gunicorn faqat loopback’da tinglashi muhim. Django’ning lokal `urlpatterns += static(...)` qatori `DEBUG=False` da media tarqatmaydi. VPS’da media va Django static fayllarini 5.5-bo‘limdagi Nginx aliaslari ochadi. [Django production sozlamalari](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)

### 5.3. Backend systemd xizmati

`deploy/yaponcha-api.service` fayli.

```ini
[Unit]
Description=Yaponcha Anime Cafe Django API
After=network.target postgresql.service
Wants=postgresql.service

[Service]
Type=simple
User=yaponcha
Group=yaponcha
WorkingDirectory=/srv/yaponcha/current/backend
Environment=DJANGO_SETTINGS_MODULE=config.settings_production
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/srv/yaponcha/current/backend/.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 2 --timeout 45 --forwarded-allow-ips=127.0.0.1 --access-logfile - --error-logfile -
Restart=on-failure
RestartSec=3
TimeoutStopSec=50
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/srv/yaponcha/shared/media
UMask=0027

[Install]
WantedBy=multi-user.target
```

Ikki worker boshlang‘ich qiymat. VPS yuklamasi va xotira sarfiga qarab o‘lchab o‘zgartiriladi. `ProtectSystem=strict` xizmatga relizni yozish huquqini bermaydi. Upload uchun media papkasi alohida ruxsat bilan ochilgan. `migrate` reliz bosqichida, `collectstatic` xizmatdan tashqarida bajariladi. [systemd.service](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html) · [systemd.exec](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html)

### 5.4. Frontend PM2 konfiguratsiyasi

`deploy/ecosystem.config.cjs` fayli. `/home/deploy/.local/bin/serve` 3-bo‘limdagi npm install bilan paydo bo‘ladi. `--single` yordamida `/admin/` ham `index.html` ni oladi. `--no-port-switching` 3000 band bo‘lsa xatoni ko‘rsatadi, shunda Nginx kutgan port yashirincha almashmaydi.

```javascript
module.exports = {
  apps: [
    {
      name: "yaponcha-frontend",
      cwd: "/srv/yaponcha",
      script: "/home/deploy/.local/bin/serve",
      interpreter: "/usr/bin/node",
      args: [
        "--single",
        "--listen", "tcp://127.0.0.1:3000",
        "--no-clipboard",
        "--no-port-switching",
        "--no-request-logging",
        "/srv/yaponcha/current/frontend/dist",
      ],
      instances: 1,
      exec_mode: "fork",
      autorestart: true,
      restart_delay: 3000,
      env: { NODE_ENV: "production" },
    },
  ],
};
```

Build `npm run build` orqali tayyorlanadi. Vite development yoki preview serveri o‘rniga PM2 tayyor `dist` ni boshqaradi. Frontend Git commitida `package-lock.json`, `images/yaponcha_logo.svg`, `images/logo.jpg` va `frontend/public/images/` dagi symlinklar bo‘lishi kerak. `frontend/index.html` da ijtimoiy tarmoqlar va strukturalangan ma’lumot uchun `/images/og-image.jpg` va `/images/matcha.webp` manzillari ishlatilgan. Ularning `dist/images/` ga chiqishi uchun lokal repo ildizida ushbu ikki manzilni ham public papkaga ulang.

```bash
ln -s ../../../images/og-image.jpg frontend/public/images/og-image.jpg
ln -s ../../../images/matcha.webp frontend/public/images/matcha.webp
```

Agar fayl yoki symlink oldindan mavjud bo‘lsa, nishonini tekshirib, shu qatorni o‘tkazing. `images/logo.jpg` PDF seederidagi umumiy test muqovasining manbai. Seeder PDFni ochmaydi, u repodagi `refined_menu.json` ni o‘qiydi. [serve CLI parametrlarining manbasi](https://github.com/vercel/serve/blob/main/source/utilities/cli.ts) · [Vite static deploy](https://vite.dev/guide/static-deploy.html)

### 5.5. Nginx virtual host

`deploy/yaponcha.nginx.conf` fayli. Dastlab HTTP bilan o‘rnatiladi, Certbot 8-bo‘limda shu hostga TLS qo‘shadi. Bitta edge server bo‘lgani uchun Nginx clientdan kelgan forwarding headerlarni o‘z qiymatlari bilan almashtiradi.

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name yaponcha-anime-cafe.uz;

    client_max_body_size 16m;

    access_log /var/log/nginx/yaponcha.access.log;
    error_log  /var/log/nginx/yaponcha.error.log;

    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 60s;

    location ^~ /api/ {
        proxy_pass http://127.0.0.1:8000;
    }

    location ^~ /django-admin/ {
        proxy_pass http://127.0.0.1:8000;
    }

    location = /django-admin {
        return 308 /django-admin/;
    }

    location ^~ /static/ {
        alias /srv/yaponcha/current/backend/staticfiles/;
        autoindex off;
    }

    location ^~ /media/ {
        alias /srv/yaponcha/shared/media/;
        autoindex off;
        add_header X-Content-Type-Options nosniff always;
        add_header Content-Security-Policy "default-src 'none'; sandbox" always;
    }

    location / {
        proxy_pass http://127.0.0.1:3000;
    }
}
```

`proxy_pass` da portdan keyin slash qo‘shilsa, `/api/` kabi location prefiksi qayta yozilishi mumkin. Namuna Django’ga asl pathni uzatadi. API cache qo‘yilmagan, shuning uchun sessiya va tahrirlardan keyingi o‘zgarishlar shu domen orqali ishlaydi. 16 MB Nginx’ning butun HTTP so‘rov uchun limiti, rasmni shunga mos o‘lchamda yuboring. [Nginx proxy_pass va headerlar](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)

## 6. Git va birinchi relizni tayyorlash

### 6.1. Lokal checkoutni deployga tayyorlash

Avval `git status --short` va `git diff` orqali deploy qilinadigan fayllarni ko‘ring. Reja yozilgan vaqtda backend, frontend va ayrim rasmlar Git’da yangi fayllar sifatida ko‘rinardi. Repo serverdan klonlanganda ular kelishi uchun manbalarni commit qilish kerak. `.gitignore` qo‘llanib, `backend/.env`, virtualenv, `node_modules`, `dist`, lokal media, backup va private kalitlar staged ro‘yxatdan tashqarida ekanini tekshiring. VPS’da ishga tushadigan loyiha `frontend/` ichidagi Vite build.

```bash
backend/.venv/bin/python backend/manage.py check
npm --prefix frontend ci
npm --prefix frontend run build
test -s frontend/dist/images/yaponcha_logo.svg
test -s frontend/dist/images/og-image.jpg
test -s frontend/dist/images/matcha.webp

git status --short
git add .gitignore backend frontend images deploy deployment_rejasi.md context.md
git diff --cached --stat
git diff --cached --name-only
```

Staged ro‘yxatni tekshirgandan so‘ng commit va push qiling. `origin` hali sozlanmagan bo‘lsa, GitHub’da bo‘sh private repo yarating va `git remote add origin git@github.com:OWNER/REPO.git` bilan ulang. Quyidagi namunalarda branch `main`. Branch nomini `git branch --show-current` bilan ko‘ring. Agar u boshqacha bo‘lsa, push, clone, `origin/main` va fetch buyruqlarida shu branch nomini ishlating.

```bash
git commit -m "Prepare Yaponcha Cafe production deployment"
git push -u origin main
```

### 6.2. VPS’da Git kirishi

Private GitHub repo uchun `deploy` sessiyasida repo o‘qish uchun alohida Ed25519 kalit yarating. GitHub repo → Settings → Deploy keys orqali `.pub` qismini qo‘shing va write access’ni yoqmang. Birinchi SSH ulanishida ko‘rsatilgan GitHub host fingerprintini GitHub hujjati bilan tekshiring.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/yaponcha_git -C "yaponcha-prod-read-only"
cat ~/.ssh/yaponcha_git.pub
GIT_SSH_COMMAND="ssh -i $HOME/.ssh/yaponcha_git -o IdentitiesOnly=yes" \
  git clone --branch main git@github.com:OWNER/REPO.git /srv/yaponcha/repo
git -C /srv/yaponcha/repo config core.sshCommand "ssh -i $HOME/.ssh/yaponcha_git -o IdentitiesOnly=yes"
```

Deploy kaliti passphrase bilan yaratilgan bo‘lsa, `git clone/fetch` dan oldin uni joriy `ssh-agent` ga qo‘shing. Public repo uchun HTTPS clone ham mumkin. [GitHub deploy keys](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys) · [GitHub SSH fingerprintlari](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints)

### 6.3. Har bir reliz uchun build

Quyidagi blok Bash’da ishlaydi va kandidatda biror qadam xato bo‘lsa, qobiq buyruqni to‘xtatadi. Relizni tayyorlovchi foydalanuvchi `deploy`. Kod, Python venv va frontend build bitta Git commitdan olinadi.

```bash
set -e
umask 022
DEPLOY_ROOT=/srv/yaponcha

git -C "$DEPLOY_ROOT/repo" fetch origin main
REVISION="$(git -C "$DEPLOY_ROOT/repo" rev-parse origin/main)"
RELEASE="$DEPLOY_ROOT/releases/$REVISION"

git -C "$DEPLOY_ROOT/repo" worktree add --detach "$RELEASE" "$REVISION"

python3 -m venv "$RELEASE/backend/.venv"
"$RELEASE/backend/.venv/bin/python" -m pip install --upgrade pip
"$RELEASE/backend/.venv/bin/python" -m pip install -r "$RELEASE/backend/requirements.txt"

npm --prefix "$RELEASE/frontend" ci --include=dev
npm --prefix "$RELEASE/frontend" run build
test -s "$RELEASE/frontend/dist/index.html"
test -s "$RELEASE/frontend/dist/images/yaponcha_logo.svg"
test -s "$RELEASE/frontend/dist/images/og-image.jpg"

sudo install -d -m 2750 -o yaponcha -g www-data "$RELEASE/backend/staticfiles"
sudo -u yaponcha "$RELEASE/backend/.venv/bin/python" "$RELEASE/backend/manage.py" \
  check --deploy --settings=config.settings_production
sudo -u yaponcha "$RELEASE/backend/.venv/bin/python" "$RELEASE/backend/manage.py" \
  collectstatic --noinput --settings=config.settings_production
sudo -u www-data test -r "$RELEASE/backend/staticfiles/admin/css/base.css"
printf '%s\n' "$RELEASE"
```

`RELEASE` o‘zgaruvchisi keyingi buyruqlarga kerak, shu SSH sessiyasida qoling yoki ekranga chiqarilgan to‘liq yo‘lni qayta belgilang. Bir xil commit uchun worktree allaqachon bo‘lsa, avval uning aynan o‘sha commitda ekanini `git -C "$RELEASE" rev-parse HEAD` bilan tekshiring. Build yakunlangan bo‘lsa, shu relizdan foydalaning. `check --deploy` sertifikat qo‘yilishidan oldin `DJANGO_HSTS_SECONDS=0` uchun `security.W004` chiqarishi mumkin. HSTS yoqilgach, namuna subdomen va preload uchun `W005` va `W021` chiqarishi mumkin. Bu ikkisi maqsadli ravishda alohida qaror sifatida qoldirilgan. Boshqa xatolarni yoki kutilmagan ogohlantirishlarni deploydan oldin tahlil qiling.

## 7. Migratsiya, menyu, systemd va PM2

### 7.1. Birinchi baza va menyu

```bash
sudo -u yaponcha "$RELEASE/backend/.venv/bin/python" "$RELEASE/backend/manage.py" \
  migrate --noinput --settings=config.settings_production
sudo -u yaponcha "$RELEASE/backend/.venv/bin/python" "$RELEASE/backend/manage.py" \
  showmigrations --settings=config.settings_production
```

Bo‘sh katalogdan boshlansa, quyidagi seedlarni birinchi marta qo‘llang. `--dry-run` bo‘limlar va sonni ko‘rsatadi. Oddiy seed **3 kategoriya, 18 subkategoriya, 84 ta public mahsulot** va bitta umumiy test rasmini yaratadi. Galereya seedida 8 ta boshlang‘ich rasm bor. Haftalik ish vaqti migratsiya orqali hosil bo‘ladi.

```bash
sudo -u yaponcha "$RELEASE/backend/.venv/bin/python" "$RELEASE/backend/manage.py" \
  seed_refined_menu --dry-run --settings=config.settings_production
sudo -u yaponcha "$RELEASE/backend/.venv/bin/python" "$RELEASE/backend/manage.py" \
  seed_refined_menu --settings=config.settings_production
sudo -u yaponcha "$RELEASE/backend/.venv/bin/python" "$RELEASE/backend/manage.py" \
  seed_cafe_gallery --settings=config.settings_production
```

Agar localhostdagi tahrirlangan menyu va galereyani saqlab ko‘chirish kerak bo‘lsa, ikkala seed o‘rniga pastdagi variantni tanlang. Lokal bazada mahsulot va rasm tahrirlarini eksport paytida to‘xtating. Bu eksport admin hisoblari, sessiyalar va ish vaqti jadvalini qamramaydi. Jadval VPS’da migratsiya bilan paydo bo‘lgan qiymatlardan boshqariladi.

```bash
# Lokal kompyuter, repo ildizida
umask 077
backend/.venv/bin/python backend/manage.py dumpdata \
  menu.category menu.subcategory menu.product menu.galleryphoto \
  --indent 2 > /tmp/yaponcha-catalog.json
scp -i ~/.ssh/yaponcha_hetzner /tmp/yaponcha-catalog.json deploy@VPS_IP:
rsync -av -e 'ssh -i ~/.ssh/yaponcha_hetzner' backend/media/ deploy@VPS_IP:~/yaponcha-media-import/
```

VPS’da faqat yangi, bo‘sh katalogga import qiling. Eski katalog ustidan fixture ishlatish identifikatorlarni o‘zgartirishi mumkin.

```bash
sudo install -m 0600 -o yaponcha -g yaponcha "$HOME/yaponcha-catalog.json" /srv/yaponcha/shared/catalog-import.json
sudo rsync -a --chown=yaponcha:www-data --chmod=D2750,F640 \
  "$HOME/yaponcha-media-import/" /srv/yaponcha/shared/media/
sudo -u yaponcha "$RELEASE/backend/.venv/bin/python" "$RELEASE/backend/manage.py" \
  loaddata /srv/yaponcha/shared/catalog-import.json --settings=config.settings_production
```

Production administratorini yarating. Admin login formasi Django username’ni oladi, shuning uchun emailni username sifatida kiriting. Kuchli, yangi parol tanlang. Oddiy staff hisoblarini keyin Django ichki adminidan tegishli `menu` ruxsatlari bilan yaratasiz.

```bash
sudo -u yaponcha "$RELEASE/backend/.venv/bin/python" "$RELEASE/backend/manage.py" \
  createsuperuser --username admin@yaponcha.uz --email admin@yaponcha.uz \
  --settings=config.settings_production
```

### 7.2. Faol reliz va xizmatlar

```bash
ln -sfnT "$RELEASE" /srv/yaponcha/.current-next
mv -Tf /srv/yaponcha/.current-next /srv/yaponcha/current
readlink -f /srv/yaponcha/current

sudo install -m 0644 "$RELEASE/deploy/yaponcha-api.service" /etc/systemd/system/yaponcha-api.service
sudo systemd-analyze verify /etc/systemd/system/yaponcha-api.service
sudo systemctl daemon-reload
sudo systemctl enable --now yaponcha-api
sudo systemctl status yaponcha-api --no-pager

"$HOME/.local/bin/pm2" start "$RELEASE/deploy/ecosystem.config.cjs"
"$HOME/.local/bin/pm2" save
"$HOME/.local/bin/pm2" status
"$HOME/.local/bin/pm2" startup systemd -u deploy --hp /home/deploy
```

PM2 oxirida chiqaradigan `sudo env PATH=... pm2 startup ...` buyrug‘ini ishlating. `pm2-deploy.service` yoqilganini va process ro‘yxati aynan `deploy` foydalanuvchisida saqlanganini tekshiring. PM2 bilan boshqa buyruqlarda `sudo pm2` ishlatilsa, root uchun boshqa process ro‘yxati ochiladi. [PM2 startup va pm2 save](https://pm2.keymetrics.io/docs/usage/startup/)

```bash
sudo systemctl is-enabled pm2-deploy
sudo ss -lntp | grep -E ':(3000|8000|5432)\b'

curl -fsS -o /dev/null http://127.0.0.1:3000/
curl -fsS -o /dev/null http://127.0.0.1:3000/admin/
curl -fsS -H 'Host: yaponcha-anime-cafe.uz' -H 'X-Forwarded-Proto: https' \
  http://127.0.0.1:8000/api/menu/ | python3 -c '
import json, sys
menu = json.load(sys.stdin)
print([(c["name"]["uz"], len(c["products"]) + sum(len(s["products"]) for s in c["subcategories"])) for c in menu])
'
```

Gunicorn’ga to‘g‘ridan-to‘g‘ri tekshiruvda `Host` Django host nazoratidan o‘tish uchun, `X-Forwarded-Proto` esa TLS’dan kelgan so‘rovni taqlid qilish uchun berilgan. Tashqi foydalanuvchi bu headerlarni qo‘lda yuborishi kerak emas.

## 8. Nginx, DNS va HTTPS

### 8.1. Nginx virtual hostni yoqish

```bash
sudo install -m 0644 "$RELEASE/deploy/yaponcha.nginx.conf" \
  /etc/nginx/sites-available/yaponcha
sudo ln -s /etc/nginx/sites-available/yaponcha /etc/nginx/sites-enabled/yaponcha
sudo nginx -t
sudo systemctl reload nginx
curl -fsS -H 'Host: yaponcha-anime-cafe.uz' http://127.0.0.1/ -o /dev/null
```

Standart `default` vhost boshqa saytlarga ishlatilmasa, yangi VPS’da uni `sudo unlink /etc/nginx/sites-enabled/default` bilan o‘chirib, yana `sudo nginx -t && sudo systemctl reload nginx` qiling. Symlink oldindan yaratilgan bo‘lsa, uning manzilini tekshirish yetadi. Bu bosqichda admin parolini yuborishdan oldin HTTPS’ni yoqing.

### 8.2. Domen DNS’ini ulash

Domen qaysi nom serverlardan foydalanayotganini `dig +short NS yaponcha-anime-cafe.uz` bilan tekshiring. DNS yozuvlarini shu boshqaruv panelida, masalan domen registratori yoki Hetzner DNS zonasi ichida o‘zgartiring. `@ → A → VPS_IP` yozuvini kiriting. `AAAA` faqat VPSning real public IPv6 manzilida HTTP/HTTPS ishlashi tekshirilganda kiritiladi. Eski A yoki AAAA boshqa hostga qarab turgan bo‘lsa, to‘g‘ri qiymatga almashtiring. MX va boshqa mustaqil yozuvlar qoladi. Namuna faqat asosiy domen uchun. `www` ham ochilishi kerak bo‘lsa, unga DNS yozuvi, Nginx hosti yoki canonical redirect va TLS sertifikati kerak.

```bash
dig +short NS yaponcha-anime-cafe.uz
dig +short A yaponcha-anime-cafe.uz
dig +short AAAA yaponcha-anime-cafe.uz
curl -I http://yaponcha-anime-cafe.uz/
```

VPS tashqarisidan, masalan lokal kompyuterdan ham tekshiring. DNS resolverlari TTL tugagach yangilanadi. [Hetzner DNS](https://docs.hetzner.com/networking/dns/overview/)

### 8.3. Certbot va HTTPS

Domen VPSga kelayotgan va 80-port jamoat uchun ochiq bo‘lgach, VPS’da quyidagini bajaring. `CERT_EMAIL` o‘rniga siz o‘qiydigan email kiriting. Certbot HTTP-01 tekshiruvi uchun domen 80-port orqali shu serverga kelishi kerak. [Let’s Encrypt challenge turlari](https://letsencrypt.org/docs/challenge-types/)

```bash
sudo certbot --nginx --redirect --agree-tos --email CERT_EMAIL -d yaponcha-anime-cafe.uz
sudo nginx -t
sudo certbot certificates
sudo systemctl list-timers --all | grep certbot
sudo certbot renew --dry-run
curl -I http://yaponcha-anime-cafe.uz/
curl -I https://yaponcha-anime-cafe.uz/
```

APT’dagi `certbot.timer` o‘rnatilgan, lekin faol bo‘lmasa, `sudo systemctl enable --now certbot.timer` va `list-timers` bilan tekshiring. HTTPS va HTTP redirect tekshirilgach, `/etc/yaponcha/yaponcha.env` da `DJANGO_HSTS_SECONDS=3600` qiling va `sudo systemctl restart yaponcha-api` bilan yangi qiymatni yuklang. Ishonchli ishlash davridan keyin TTLni kattalashtirish mumkin. Subdomenlar HTTPSga tayyor bo‘lgachgina `includeSubDomains` yoki preload masalasini alohida ko‘rib chiqing. Namuna HSTS headerini Django HTTPS javoblariga qo‘shadi. [Certbot user guide](https://eff-certbot.readthedocs.io/en/stable/using.html) · [Django HSTS sozlamalari](https://docs.djangoproject.com/en/5.2/ref/settings/#secure-hsts-seconds)

Certbot o‘rnatilgan `/etc/nginx/sites-available/yaponcha` fayliga TLS qatorlari qo‘shadi. Keyingi relizda repodagi 80-port shablonini ustidan ko‘chirib yozish o‘rniga, kerakli o‘zgarishni TLS ishlayotgan faylga qo‘llang va `sudo nginx -t` bilan tekshiring.

## 9. Birinchi deploy qabul tekshiruvi

```bash
BASE_URL=https://yaponcha-anime-cafe.uz
curl -fsS -o /dev/null "$BASE_URL/"
curl -fsS -o /dev/null "$BASE_URL/admin/"
curl -fsS -o /dev/null "$BASE_URL/django-admin/login/"
curl -fsS -o /dev/null "$BASE_URL/static/admin/css/base.css"
curl -fsS "$BASE_URL/api/menu/" | python3 -c '
import json, sys
menu = json.load(sys.stdin)
groups = [section for category in menu for section in category["subcategories"]]
rows = [product for category in menu for product in category["products"]]
rows += [product for section in groups for product in section["products"]]
print(len(menu), "categories;", len(groups), "subcategories;", len(rows), "public products")
'
curl -fsSI "$BASE_URL/images/yaponcha_logo.svg"
curl -fsSI "$BASE_URL/media/products/refined-menu-placeholder.jpg"
curl -fsS "$BASE_URL/api/cafe/" | python3 -m json.tool
```

Seed bilan o‘rnatilganda kutilgan taqsimot 57 ichimlik, 13 taom va 14 shirinlik. Katalog lokal bazadan ko‘chirilgan bo‘lsa, natijani o‘sha eksport bilan solishtiring va umumiy test rasmi o‘rniga API’dagi haqiqiy `cover` manzilini sinang. SVG uchun `image/svg+xml`, JPEG uchun `image/jpeg`, `/api/menu/` uchun JSON qaytishi kerak. `200` bilan HTML kelishi SPA fallbackga tushganini anglatishi mumkin.

- Telefon orqali sahifani oching, kirish dialogidan menyuga o‘ting, 4 tilni va qidiruvni sinang. Brauzer Consolda JavaScript xatolari yoki mixed-content xabarlari yo‘qligini tekshiring.
- `/admin/` sahifasini bevosita yangi tabda oching. Production hisob bilan HTTPS orqali kiring. Vaqtinchalik draft mahsulotga kichik JPEG yuklab, admin preview va URL’ni tekshiring. Draft mehmon menyusida ko‘rinmasligini, public bo‘lgach ko‘rinishini, keyin vaqtinchalik mahsulotni o‘chira olishingizni sinang.
- Galereya, ish vaqti, xarita, logo va rasm yo‘llarini tekshiring.
- Ishga topshirishdan oldin rejalashtirilgan qayta yuklashdan keyin `systemctl is-active postgresql nginx yaponcha-api pm2-deploy` va HTTPS tekshiruvlarini takrorlang.
- Stol QR-kodlarini HTTPS sertifikati, asosiy domen va telefon tekshiruvi yakunlangach shu URL’ga bog‘lang. Birinchi QR-kodni mobil internetdan skanerlab ko‘ring.

## 10. Keyingi reliz va rollback

1. Tuzatishlar Git’ga tushgach, 6.3-bo‘lim orqali yangi commitni **alohida** worktree’ga build qiling. Faol reliz ishlashda davom etadi.
2. `sudo -u yaponcha "$RELEASE/backend/.venv/bin/python" "$RELEASE/backend/manage.py" migrate --plan --settings=config.settings_production` bilan DB o‘zgarishlarini ko‘ring. Active reliz yo‘lini `PREVIOUS_RELEASE="$(readlink -f /srv/yaponcha/current)"` orqali yozib oling.
3. Migratsiya bo‘lsa, 11-bo‘limdagi backupni oling. Schema va eski kod birga ishlashi tekshirilmagan holatda qisqa xizmat oynasini tanlang. Backendni to‘xtating, backupni yozing va yangi relizdan `migrate --noinput --settings=config.settings_production` bajaring. Muvaffaqiyatsiz migratsiyada symlink almashtirilmaydi. DB holatini ko‘rib, eski xizmatni qaytarish yoki zaxiradan tiklashni tanlang.
4. Migratsiyalar va build tugagach, faol reliz yo‘lini almashtiring. Backend, frontend va HTTPS endpointlarni tekshiring.
5. Brauzer testlaridan keyin Git SHA, deploy vaqti va zaxira joyini yozing. Oldingi relizni rollback muddati davomida saqlang. Relizlarni keyin `git worktree remove` orqali tozalang, `current` ko‘rsatgan relizga tegmang.

```bash
ln -sfnT "$RELEASE" /srv/yaponcha/.current-next
mv -Tf /srv/yaponcha/.current-next /srv/yaponcha/current
sudo systemctl restart yaponcha-api
"$HOME/.local/bin/pm2" restart yaponcha-frontend
"$HOME/.local/bin/pm2" save
curl -fsS -o /dev/null https://yaponcha-anime-cafe.uz/api/menu/
```

Agar systemd unit o‘zgargan bo‘lsa, yangi unitni `install` qilib `daemon-reload` qiling. PM2 konfiguratsiyasi o‘zgarsa, relizdagi ecosystem faylini `pm2 startOrRestart ... --update-env` bilan ishlating va `pm2 save` qiling. Nginx faqat proxy yoki boshqa vhost sozlamasi o‘zgarganda reload qilinadi. PDF seed va galereya seed yangilanishlarda takroran ishlatilmaydi.

**Kod rollbacki** eski reliz joriy DB sxemasi bilan ishlasa qo‘llanadi. `PREVIOUS_RELEASE` to‘liq yo‘lini `readlink` bilan qayta tekshirib, quyidagini bajaring.

```bash
test -f "$PREVIOUS_RELEASE/frontend/dist/index.html"
test -x "$PREVIOUS_RELEASE/backend/.venv/bin/gunicorn"
ln -sfnT "$PREVIOUS_RELEASE" /srv/yaponcha/.current-next
mv -Tf /srv/yaponcha/.current-next /srv/yaponcha/current
sudo systemctl restart yaponcha-api
"$HOME/.local/bin/pm2" restart yaponcha-frontend
"$HOME/.local/bin/pm2" save
```

Agar systemd yoki PM2 konfiguratsiyasi ham o‘zgargan bo‘lsa, ilgari ishlagan fayl nusxasini moslab qaytaring. Mos kelmaydigan migratsiyada symlinkni qaytarish DBni o‘zgartirmaydi. Avval staging tiklash tekshiruvi, so‘ng ma’lumot yo‘qotish oynasi kelishilganidan keyin DB va media rollbacki qilinadi.

## 11. Backup, tiklash va muammolarni aniqlash

### 11.1. PostgreSQL va media zaxirasi

Har muhim migratsiyadan oldin va muntazam ravishda DB dump bilan media arxivini bir juft qilib saqlang. Rasmlar va DB aynan bir holatni aks ettirishi kerak bo‘lsa, qisqa xizmat oynasida backend yozuvlarini to‘xtating. `deploy` foydalanuvchisida quyidagilar bajariladi.

```bash
set -e
umask 077
cd /srv/yaponcha
BACKUP_DIR="/srv/yaponcha/backups/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -m 0700 "$BACKUP_DIR"
sudo -u postgres pg_dump --format=custom --no-owner --no-privileges yaponcha > "$BACKUP_DIR/db.dump"
sudo tar -C /srv/yaponcha/shared -czf - media > "$BACKUP_DIR/media.tar.gz"
readlink -f /srv/yaponcha/current > "$BACKUP_DIR/release.txt"
pg_restore --list "$BACKUP_DIR/db.dump" >/dev/null
tar -tzf "$BACKUP_DIR/media.tar.gz" >/dev/null
printf '%s\n' "$BACKUP_DIR"
```

VPS’dan tashqarida shifrlangan nusxa saqlang. Sertifikat, production env va SSH recovery ma’lumotlarini alohida himoyalangan joyda saqlash tartibini belgilang. Backupdan oldin va keyin `df -h` bilan joyni tekshiring. Faqat snapshot borligi yoki arxiv ochilgani dastur tiklanishini isbotlamaydi.

**Sinov tiklashi** production `yaponcha` bazasiga yozmasdan yangi, bo‘sh DBga bajariladi. Har tekshiruv uchun yangi nom ishlating. Arxivni VPS’dagi `postgres` foydalanuvchisiga ochish uchun fayl stdin orqali uzatiladi, zaxira papkasini ommaviy qilish kerak emas.

```bash
sudo -u postgres createdb -O yaponcha_app yaponcha_restore_test
sudo -u postgres pg_restore --exit-on-error --single-transaction \
  --no-owner --no-privileges --role=yaponcha_app \
  --dbname=yaponcha_restore_test < "$BACKUP_DIR/db.dump"
sudo -u postgres psql -d yaponcha_restore_test -c 'SELECT status, count(*) FROM menu_product GROUP BY status;'
mkdir -m 0700 "$BACKUP_DIR/restore-test"
tar -xzf "$BACKUP_DIR/media.tar.gz" -C "$BACKUP_DIR/restore-test"
```

Tiklangan bazada mahsulot va galereya qatorlari borligini, DBdagi rasm yo‘llari arxivda mavjudligini tekshiring. To‘liq tiklashda oldingi production nusxasini saqlang, yozuvlarni to‘xtating, tasdiqlangan arxivni yangi bazaga va ajratilgan media papkasiga tiklang, keyin production env va Nginx media yo‘lini moslab almashing. Media owner/group avvalgi `yaponcha:www-data`, kataloglar `2750`, fayllar `0640` bo‘lib qolishi kerak. Rollback yakunida 9-bo‘limni takrorlang. [PostgreSQL backup](https://www.postgresql.org/docs/16/backup-dump.html) · [pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html)

### 11.2. Diagnostika

```bash
sudo journalctl -u yaponcha-api -n 100 --no-pager
sudo journalctl -u pm2-deploy -n 100 --no-pager
"$HOME/.local/bin/pm2" logs yaponcha-frontend --lines 80 --nostream
sudo tail -n 80 /var/log/nginx/yaponcha.error.log
sudo nginx -t
sudo ss -lntp
df -h
free -h
```

| Alomat | Tartib bilan tekshirish |
| --- | --- |
| DNS ishlamaydi yoki sertifikat olinmaydi | `dig` bilan A/AAAA, Hetzner firewall va VPSdagi 80-port; AAAA bo‘lsa IPv6 ulanishi; Nginx `server_name` |
| Faqat API 502 | `yaponcha-api` logi, `current/backend/.venv` mavjudligi, `/etc/yaponcha/yaponcha.env` ruxsati va PostgreSQL ulanishi; keyin 8000-portni bevosita sinash |
| Bosh sahifa yoki `/admin/` 502 | `deploy` foydalanuvchisidagi PM2 process, 3000-port va `current/frontend/dist/index.html` |
| Admin 403 yoki cheksiz redirect | DevTools’da `Origin` va HTTPS; Nginx `Host` va `X-Forwarded-Proto`, Django trusted origin, sessiya va CSRF cookie. Buzilgan holatda himoyani o‘chirmasdan header va domenni to‘g‘rilang |
| Admin CSS yoki menyu rasmlari 403/404 | `collectstatic`, Nginx alias, token talab qilmaydigan `cover` URL va kataloglar bo‘ylab huquq. `namei -l /srv/yaponcha/shared/media/products/refined-menu-placeholder.jpg` va `sudo -u www-data test -r ...` |
| Rasm upload 413 yoki 500 | 413 bo‘lsa Nginx `client_max_body_size`; 500 bo‘lsa backend logi, disk joyi, media papkasi yozish huquqi va systemd `ReadWritePaths` |
| Yangi relizdan so‘ng eski tabda JS xatosi | Brauzer yangi indeksni yuklaganini tekshiring va eski tabni yangilang. Vite chunk nomlari reliz bilan o‘zgaradi |
| Rebootdan keyin frontend yo‘q | `pm2-deploy`, `pm2 save` va ishga tushish faylidagi Node/PATH manzili. Node path o‘zgarganda PM2 startup konfiguratsiyasini yangilang |

