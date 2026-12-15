# Biashara Bridges - VPS Deployment Guide

**Server:** Contabo Cloud VPS 10  
**IP Address:** 167.86.90.106  
**Domain:** biasharabridges.com  
**Created:** January 30, 2026

---

## Server Configuration Summary

| Component | Configuration |
|-----------|---------------|
| OS | Ubuntu 22.04 |
| Web Server | Nginx |
| App Server | Gunicorn |
| Database | PostgreSQL 15 |
| Cache | Redis |
| Task Queue | Celery |
| SSL | Let's Encrypt |
| Process Manager | Supervisor |

---

## Pre-Deployment Checklist

- [ ] VPS accessible via SSH
- [ ] Domain DNS points to VPS IP (167.86.90.106)
- [ ] Email SMTP credentials ready (Truehost cPanel)

---

## Step 1: Initial Server Setup

### 1.1 Connect to Server
```bash
ssh root@167.86.90.106
```

### 1.2 Update System
```bash
apt update && apt upgrade -y
```

### 1.3 Create Deploy User
```bash
adduser biashara
usermod -aG sudo biashara
```

### 1.4 Configure Firewall
```bash
ufw allow OpenSSH
ufw allow 'Nginx Full'
ufw enable
```

---

## Step 2: Install Dependencies

### 2.1 Install Python & Build Tools
```bash
apt install -y python3.11 python3.11-venv python3.11-dev python3-pip
apt install -y build-essential libpq-dev libffi-dev
```

### 2.2 Install PostgreSQL
```bash
apt install -y postgresql postgresql-contrib
```

### 2.3 Install Redis
```bash
apt install -y redis-server
systemctl enable redis-server
systemctl start redis-server
```

### 2.4 Install Nginx
```bash
apt install -y nginx
systemctl enable nginx
```

### 2.5 Install Supervisor
```bash
apt install -y supervisor
systemctl enable supervisor
```

### 2.6 Install Tesseract (for OCR)
```bash
apt install -y tesseract-ocr tesseract-ocr-eng poppler-utils
```

### 2.7 Install Certbot (for SSL)
```bash
apt install -y certbot python3-certbot-nginx
```

---

## Step 3: Configure PostgreSQL

### 3.1 Create Database & User
```bash
sudo -u postgres psql
```

```sql
CREATE DATABASE biashara_bridges;
CREATE USER biashara_user WITH PASSWORD 'YOUR_SECURE_PASSWORD';
ALTER ROLE biashara_user SET client_encoding TO 'utf8';
ALTER ROLE biashara_user SET default_transaction_isolation TO 'read committed';
ALTER ROLE biashara_user SET timezone TO 'UTC';
GRANT ALL PRIVILEGES ON DATABASE biashara_bridges TO biashara_user;
\q
```

---

## Step 4: Deploy Application

### 4.1 Create Application Directory
```bash
mkdir -p /var/www/biashara_bridges
chown biashara:biashara /var/www/biashara_bridges
```

### 4.2 Clone Repository (as biashara user)
```bash
su - biashara
cd /var/www/biashara_bridges
git clone https://github.com/pmzomo/biasharaBB.git .
```

### 4.3 Create Virtual Environment
```bash
python3.11 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pip install gunicorn
```

### 4.4 Create Production .env File
```bash
nano /var/www/biashara_bridges/.env
```

```env
# Django Settings
DEBUG=False
SECRET_KEY=your-super-secret-key-here
ALLOWED_HOSTS=biasharabridges.com,www.biasharabridges.com,167.86.90.106

# Database
DATABASE_URL=postgres://biashara_user:YOUR_DB_PASSWORD@localhost:5432/biashara_bridges

# Site URL
SITE_URL=https://biasharabridges.com
CSRF_TRUSTED_ORIGINS=https://biasharabridges.com,https://www.biasharabridges.com

# Email (Truehost SMTP)
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=mail.biasharabridges.com
EMAIL_PORT=465
EMAIL_USE_SSL=True
EMAIL_HOST_USER=info@biasharabridges.com
EMAIL_HOST_PASSWORD=your-email-password
DEFAULT_FROM_EMAIL=Biashara Bridges <info@biasharabridges.com>

# Redis
REDIS_URL=redis://localhost:6379/0

# Payment Gateways (copy from existing .env)
STRIPE_PUBLISHABLE_KEY=pk_live_xxx
STRIPE_SECRET_KEY=sk_live_xxx
STRIPE_WEBHOOK_SECRET=whsec_xxx
PAYPAL_CLIENT_ID=xxx
PAYPAL_CLIENT_SECRET=xxx
MPESA_CONSUMER_KEY=xxx
MPESA_CONSUMER_SECRET=xxx
# ... other payment keys
```

### 4.5 Run Migrations & Collect Static
```bash
source venv/bin/activate
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser
```

---

## Step 5: Configure Gunicorn

### 5.1 Create Gunicorn Socket File
```bash
sudo nano /etc/systemd/system/gunicorn.socket
```

```ini
[Unit]
Description=gunicorn socket

[Socket]
ListenStream=/run/gunicorn.sock

[Install]
WantedBy=sockets.target
```

### 5.2 Create Gunicorn Service File
```bash
sudo nano /etc/systemd/system/gunicorn.service
```

```ini
[Unit]
Description=gunicorn daemon for Biashara Bridges
Requires=gunicorn.socket
After=network.target

[Service]
User=biashara
Group=www-data
WorkingDirectory=/var/www/biashara_bridges
ExecStart=/var/www/biashara_bridges/venv/bin/gunicorn \
          --access-logfile - \
          --workers 3 \
          --bind unix:/run/gunicorn.sock \
          config.wsgi:application
EnvironmentFile=/var/www/biashara_bridges/.env

[Install]
WantedBy=multi-user.target
```

### 5.3 Start Gunicorn
```bash
sudo systemctl start gunicorn.socket
sudo systemctl enable gunicorn.socket
sudo systemctl start gunicorn
sudo systemctl enable gunicorn
```

---

## Step 6: Configure Nginx

### 6.1 Create Nginx Site Config
```bash
sudo nano /etc/nginx/sites-available/biashara_bridges
```

```nginx
server {
    listen 80;
    server_name biasharabridges.com www.biasharabridges.com;

    location = /favicon.ico { access_log off; log_not_found off; }
    
    location /static/ {
        alias /var/www/biashara_bridges/staticfiles/;
    }

    location /media/ {
        alias /var/www/biashara_bridges/media/;
    }

    location / {
        include proxy_params;
        proxy_pass http://unix:/run/gunicorn.sock;
    }

    client_max_body_size 10M;
}
```

### 6.2 Enable Site
```bash
sudo ln -s /etc/nginx/sites-available/biashara_bridges /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl restart nginx
```

---

## Step 7: Configure SSL (Let's Encrypt)

### 7.1 Obtain SSL Certificate
```bash
sudo certbot --nginx -d biasharabridges.com -d www.biasharabridges.com
```

### 7.2 Auto-Renewal (already configured by certbot)
```bash
sudo certbot renew --dry-run
```

---

## Step 8: Configure Celery

### 8.1 Create Celery Service
```bash
sudo nano /etc/systemd/system/celery.service
```

```ini
[Unit]
Description=Celery Service for Biashara Bridges
After=network.target

[Service]
Type=forking
User=biashara
Group=www-data
WorkingDirectory=/var/www/biashara_bridges
EnvironmentFile=/var/www/biashara_bridges/.env
ExecStart=/var/www/biashara_bridges/venv/bin/celery -A config worker -l info --detach
ExecStop=/bin/kill -s TERM $MAINPID
ExecReload=/bin/kill -s HUP $MAINPID

[Install]
WantedBy=multi-user.target
```

### 8.2 Start Celery
```bash
sudo systemctl start celery
sudo systemctl enable celery
```

---

## Step 9: DNS Configuration (Truehost)

In Truehost DNS management, add these records:

| Type | Name | Value | TTL |
|------|------|-------|-----|
| A | @ | 167.86.90.106 | 3600 |
| A | www | 167.86.90.106 | 3600 |
| CNAME | www | biasharabridges.com | 3600 |

---

## Step 10: Final Checks

### 10.1 Check All Services
```bash
sudo systemctl status gunicorn
sudo systemctl status nginx
sudo systemctl status postgresql
sudo systemctl status redis
sudo systemctl status celery
```

### 10.2 View Logs
```bash
# Gunicorn logs
sudo journalctl -u gunicorn

# Nginx logs
sudo tail -f /var/log/nginx/error.log

# Django logs
tail -f /var/www/biashara_bridges/logs/django.log
```

---

## Deployment Commands Cheatsheet

| Action | Command |
|--------|---------|
| Restart Gunicorn | `sudo systemctl restart gunicorn` |
| Restart Nginx | `sudo systemctl restart nginx` |
| Restart Celery | `sudo systemctl restart celery` |
| Pull Updates | `cd /var/www/biashara_bridges && git pull origin Main` |
| Run Migrations | `source venv/bin/activate && python manage.py migrate` |
| Collect Static | `source venv/bin/activate && python manage.py collectstatic --noinput` |

---

## Security Recommendations

- [ ] Change root password after setup
- [ ] Set up SSH key authentication
- [ ] Disable root SSH login
- [ ] Configure fail2ban
- [ ] Set up automated backups

---

*Deployment Guide by Sayari Cyber Technologies*
