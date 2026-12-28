# Setting up server and website

For Ubuntu 24.04 with Apache. The installation was rehearsed on a test system with systemd
and Apache; it has not been used in production yet.

## What happens on the server

| | |
|---|---|
| New packages | `python3-flask`, `python3-cryptography`, `gunicorn` from the Ubuntu archive |
| New user | `schieflage`, cannot log in, may only write to its data folder |
| Program | `/opt/schieflage`, study plan in `/etc/schieflage/plan.json` |
| Data | `/var/lib/schieflage`, about 1 GB per station in eight weeks |
| Website | plain files in `/var/www/schieflage-check`, rebuilt every hour |
| Services | intake (only Apache can reach it), daily seal at 0:20, watch at 9:00, website |
| Apache | two new sites, as a separate step |

Other services and the firewall stay as they are. With less than 10 GB of free disk space
the server accepts nothing more, so that the others keep running.

Whoever can change the GitHub project can change what runs here after the next update.
Protect that account with two-factor authentication, and look at the changes before you
install them (see "New version").

## 1. Domain

These names must point to the server (A record, and AAAA if it has IPv6):
`schieflage-check.de`, `www.schieflage-check.de`, `daten.schieflage-check.de`. The mail
address you give for the imprint must exist.

## 2. Download and install

On the server. Read the script before you start it. Messages about quiet stations go to
the address after `--mail`:

    git clone https://github.com/scroom/schieflage-check /root/schieflage-check
    less /root/schieflage-check/deploy/install.sh
    bash /root/schieflage-check/deploy/install.sh --mail YOUR@ADDRESS

It asks for name, address, mail address and hosting company for the imprint. They are
stored in `/etc/schieflage/contact.json`, only on the server and never in the project.

## 3. Apache

    cd /root/schieflage-check
    cp deploy/apache-schieflage.conf /etc/apache2/sites-available/schieflage.conf
    cp deploy/apache-website.conf /etc/apache2/sites-available/schieflage-website.conf
    a2enmod proxy proxy_http headers
    a2ensite schieflage schieflage-website
    apache2ctl configtest

Only if that says `Syntax OK`:

    systemctl reload apache2
    certbot --apache --redirect -d daten.schieflage-check.de
    certbot --apache --redirect -d schieflage-check.de -d www.schieflage-check.de

`https://schieflage-check.de` now shows the website and `https://daten.schieflage-check.de`
a small status page. More domains for the same website: add them to `ServerAlias` in
`schieflage-website.conf` and to the last command.

## 4. First station

    schieflage invite "Your name, laptop"

Enter the code in the app, measure once, then:

    schieflage stations
    schieflage findings

All searches should have arrived without findings. `schieflage website` shows them on the
website at once; otherwise it is updated every hour.

## 5. People who rate channels

    schieflage invite-rater "Your name" --trial

Open `https://daten.schieflage-check.de/bewerten` and enter the code. Whom to invite and how
to evaluate the ratings: [analysis.md](analysis.md#rating-channels).

## Every day

`schieflage --help` lists all commands. Regular work is limited to `schieflage open` and
`schieflage decide`: suspicious deliveries wait there for a decision. Begin the name of a
station that should deliver around the clock with "Permanent"; it is reported after 12
hours of silence instead of 3 days.

## Changing the website

Texts and design are in `schieflage/website/`; install them like a new version (below).
Imprint, mail address and the link to the source code are in
`/etc/schieflage/contact.json`; after changing them just run `schieflage website`.

## New version

    cd /root/schieflage-check
    git fetch && git diff HEAD origin/main   # what is new?
    git pull
    bash /root/schieflage-check/deploy/install.sh

Your `/etc/schieflage/plan.json` is kept, and the script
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
