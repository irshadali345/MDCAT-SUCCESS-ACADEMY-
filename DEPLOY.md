# Deploying MDCAT Success Academy

Secrets (admin password) go in environment variables only. Never commit them.
`.gitignore` already excludes the database and uploads.

## Option A: VPS + Caddy (recommended; automatic HTTPS, full control)
1. Create an Ubuntu 22/24 VPS (about $5/month: Hetzner, DigitalOcean, Vultr).
2. Point your domain's A record (e.g. mdcatsuccess.pk) to the server IP.
3. On the server:
```
sudo apt update && sudo apt install -y python3 caddy
sudo useradd -r -m mdcat && sudo mkdir -p /opt/mdcat /var/lib/mdcat
# upload server.py and index.html to /opt/mdcat (scp or git clone)
sudo chown -R mdcat /opt/mdcat /var/lib/mdcat
```
4. Create `/etc/mdcat.env` (then `sudo chmod 600 /etc/mdcat.env`):
```
ADMIN_EMAIL=you@example.com
ADMIN_PASSWORD=choose-a-long-unique-password
DATA_DIR=/var/lib/mdcat
PRODUCTION=1
TRUST_PROXY=1
PORT=8000
```
5. `/etc/systemd/system/mdcat.service`:
```
[Unit]
Description=MDCAT Success Academy
After=network.target
[Service]
User=mdcat
WorkingDirectory=/opt/mdcat
EnvironmentFile=/etc/mdcat.env
ExecStart=/usr/bin/python3 server.py
Restart=always
[Install]
WantedBy=multi-user.target
```
6. `/etc/caddy/Caddyfile`:
```
mdcatsuccess.pk, www.mdcatsuccess.pk {
    request_body { max_size 25MB }
    reverse_proxy 127.0.0.1:8000
}
```
7. `sudo systemctl enable --now mdcat && sudo systemctl restart caddy`
8. Backups: copy `/var/lib/mdcat` (mdcat.db + uploads/) daily, e.g. a cron job with rsync to another machine.

## Option B: Render (no server admin)
Push this folder to a private GitHub repo, choose New > Blueprint on render.com, set ADMIN_EMAIL and
ADMIN_PASSWORD in the dashboard, then add your custom domain under Settings > Custom Domains
(HTTPS is automatic). The disk keeps your database and PDFs across restarts.

## Admin guide
Log in at your site's Log in page with the admin email/password and open Admin.
- Lectures: Admin > lectures. Pick a chapter, paste the YouTube link, add an optional notes link. Edit/Delete from the list.
- MCQs: Admin > questions. Fill four options, choose the correct answer (0=A, 1=B, 2=C, 3=D) and an explanation. Use Bulk import for many at once.
- PDFs: Admin > sheets. Choose a chapter and upload a PDF; students download it from the chapter page.
- Tests: Admin > tests. Types: full (200 MCQs mixed by subject), subject, chapter, grand (weekly). Set count and minutes. Tests need enough MCQs in the bank first.
- Announcements, students and results have their own tabs.
