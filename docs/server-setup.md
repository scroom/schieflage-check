# Setting up the server

For Ubuntu 24.04 with Apache. The installation was rehearsed on a test system; it has not
been used in production yet.

## What happens on the server

| | |
|---|---|
| New packages | `python3-flask`, `python3-cryptography`, `gunicorn` from the Ubuntu archive |
| New user | `schieflage`, cannot log in, may only write to its data folder |
| Program | `/opt/schieflage`, study plan in `/etc/schieflage/plan.json` |
| Data | `/var/lib/schieflage`, about 1 GB per station in eight weeks |
| Services | intake (only Apache can reach it), daily seal at 0:20, watch at 9:00 |
| Apache | one new subdomain, as a separate step |

Other services and the firewall stay as they are.

## 1. Domain

`daten.schieflage-check.de` must point to the server (A record, AAAA for IPv6).

## 2. Copy and install

On your own computer, in the project folder:

    rsync -a --exclude node_modules --exclude .venv --exclude data ./ root@YOUR-SERVER:/root/schieflage-check/

On the server. Read the script first; messages about quiet stations go to the address:

    less /root/schieflage-check/deploy/install.sh
    bash /root/schieflage-check/deploy/install.sh --mail YOUR@ADDRESS

## 3. Subdomain

    cd /root/schieflage-check
    cp deploy/apache-schieflage.conf /etc/apache2/sites-available/schieflage.conf
    a2enmod proxy proxy_http
    a2ensite schieflage
    apache2ctl configtest

Only if that says `Syntax OK`:

    systemctl reload apache2
    certbot --apache --redirect -d daten.schieflage-check.de

`https://daten.schieflage-check.de` now shows a small status page.

## 4. First station

    schieflage invite "Your name, laptop"

Enter the code in the app, measure once, then:

    schieflage stations
    schieflage findings

All searches should have arrived without findings.

## Every day

`schieflage --help` lists all commands. Regular work is limited to `schieflage open` and
`schieflage decide`: suspicious deliveries wait there for a decision. Begin the name of a
station that should deliver around the clock with "Permanent"; it is reported after 12
hours of silence instead of 3 days.

## New version

Copy and install as in step 2. Your `/etc/schieflage/plan.json` is kept, and the script
shows how it differs from `study/plan.json`. **Before you hand out a new app**, add its
measurement version to `measurement_versions`, otherwise its measurements do not count.

## Backup and restoring

Back up `/var/lib/schieflage`. The live database `data.sqlite` may be in use while it is
copied; the valid copy is `backup.sqlite`, renewed every night. `server.key` belongs to
the backup: without it the apps do not recognise the server.

To restore:

1. `systemctl stop schieflage`
2. Put the folder back, including `server.key`.
3. Copy `backup.sqlite` to `data.sqlite` and delete `data.sqlite-wal` and `data.sqlite-shm`.
4. `chown -R schieflage:schieflage /var/lib/schieflage`
5. `systemctl start schieflage`, then `schieflage verify`

Deliveries since the last backup are then missing on the server; the stations have signed
receipts for them.

## When someone leaves

"Leave the project" in the app or `schieflage forget` removes name, region and operating
system and blocks the station. Older backups still contain the name until they expire.
Whether this is legally sufficient has to be clarified before volunteers are invited.

## Removing everything

    bash /root/schieflage-check/deploy/uninstall.sh

The data stays until you delete it yourself.
