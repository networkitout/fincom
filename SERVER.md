# Run FinCom on a Linux server

These steps put FinCom on a Linux computer in your home so you can open it from any device on your network. Allow about 30 minutes.

FinCom holds your finances, so keep it on a network you trust:

- **Don't forward a port to it on your router**, and don't install it on a rented server with a public address. It isn't built to face the internet.
- It uses plain HTTP, so someone able to capture traffic on your network could read what you see. Use a password you don't use anywhere else.

In the commands below, replace `you` with your user name on the server, and `192.168.1.50` with the server's address from step 1.

## 1. Get the server ready

1. Install [Docker Engine](https://docs.docker.com/engine/install/), which includes Docker Compose. Then [let your user run Docker](https://docs.docker.com/engine/install/linux-postinstall/), and sign out and back in.
2. Make sure Docker starts with the server:

   ```bash
   sudo systemctl enable docker
   ```

3. Find the server's address. It's the first one listed:

   ```bash
   hostname -I
   ```

4. In your router's settings, reserve that address for the server so it doesn't change. Routers usually call this a DHCP reservation.

## 2. Copy FinCom to the server

**Starting fresh?** Get FinCom straight from GitHub **on the server**, then skip steps 4 and 5:

```bash
git clone https://github.com/networkitout/fincom.git ~/fincom
```

**Already using FinCom on your Mac?** Copy it from there instead. In the FinCom folder:

```bash
git archive --prefix=fincom/ HEAD | ssh you@192.168.1.50 tar -xf -
```

This copies the app as of your last commit into a `fincom` folder on the server. It leaves out your statements, workbook, and backups, which is why it's better than copying the folder.

## 3. Start it

**On the server:**

```bash
cd ~/fincom
```

```bash
cp .env.example .env
```

The `.env` file holds your settings. The ones in the example work for most people. Change `FINCOM_TIMEZONE` if you aren't in the Eastern time zone.

```bash
docker compose up -d --build --wait
```

Set your password. Nothing appears as you type:

```bash
docker compose exec fincom python -m fincom --set-password
```

On another device, open `http://192.168.1.50:8080` and sign in. You'll see an empty FinCom.

## 4. Move your data

Stop making changes on your Mac before you start, or they'll be left behind.

1. **On your Mac,** open http://localhost:8080. In **Settings → Backup and restore**, choose **Download backup**.
2. Open `http://192.168.1.50:8080`, sign in, and choose **Restore from backup**.
3. Choose the file you downloaded. Check that the counts look right, then choose **Replace workspace**.
4. Compare a few balances and the next payday between the two.
5. Delete the downloaded file. It has everything in it, and it isn't protected by your password.

A backup doesn't include your version history or password, and each browser remembers its own column layout.

## 5. Turn off the Mac copy

Two copies would drift apart. **On your Mac,** in the FinCom folder:

```bash
docker compose down
```

This keeps its data, so you can start it again with `docker compose up -d` if something's wrong.

## Keep backups somewhere else

FinCom saves a backup before the first change each day, but on the same disk as everything else. If that disk fails, you lose both. Copy them to another drive, replacing `/mnt/backup/fincom` with a folder there:

```bash
mkdir -p /mnt/backup/fincom
```

```bash
docker compose cp fincom:/data/backups/. /mnt/backup/fincom/
```

There's nothing to copy until you've made a couple of changes. Once that works, run it every night. Open your schedule with `crontab -e` and add this line:

```
15 2 * * * cd /home/you/fincom && docker compose cp fincom:/data/backups/. /mnt/backup/fincom/ >/dev/null 2>&1
```

Once the copy runs every night, you can stop FinCom's reminder to download backups: add `FINCOM_BACKUP_REMINDER_DAYS=0` to `.env`, then run `docker compose up -d`.

Each file shows how things stood before that day's first change. For the latest, use **Download backup** in Settings. FinCom keeps 30 days, and the copies are never deleted.

## Update FinCom

If you copied FinCom from your Mac, commit your changes and repeat step 2 from there. Then **on the server:**

```bash
cd ~/fincom
```

If you got FinCom from GitHub, fetch the latest version:

```bash
git pull
```

```bash
docker compose up -d --build --wait
```

Your data, password, and settings stay as they are.

## If something's wrong

| What you see | What to do |
| --- | --- |
| The page doesn't open | Run `docker compose ps` on the server. It should say `healthy` and `0.0.0.0:8080`. If it says `127.0.0.1:8080`, the `.env` file is missing or wasn't loaded. Fix it and run `docker compose up -d`. |
| It opens on the server but not on your phone | Check that the phone is on the same network. Guest Wi-Fi usually can't reach other devices. |
| "FinCom doesn't know this address" | Use the IP address, or add the name you typed to `FINCOM_ALLOWED_HOSTS` in `.env` and run `docker compose up -d`. |
| "port is already allocated" | Something else uses 8080. Set `FINCOM_PORT` in `.env` to another number, such as 8090, and run `docker compose up -d`. |
| You sign in and land back on the sign-in page | Remove `FINCOM_HTTPS` from `.env` and run `docker compose up -d`. |
| You forgot your password | Run the `--set-password` command from step 3 again. |

## Good to know

- **Firewalls:** Docker opens its ports ahead of common Linux firewalls such as `ufw`, so a rule there won't block FinCom. Every device on your network can reach the sign-in page. To go back to the server only, remove `FINCOM_BIND` from `.env` and run `docker compose up -d`.
- **HTTPS:** it's optional. If you run a proxy such as Caddy or nginx on the server, remove `FINCOM_BIND` from `.env` so the proxy is the only way in, list the proxy's name in `FINCOM_ALLOWED_HOSTS`, and set `FINCOM_HTTPS=on`. The proxy has to pass along the original host name and port.
- **Bank sync:** FinCom needs to reach `beta-bridge.simplefin.org` over HTTPS. Its connection file, `fincom.bank.sqlite3` in the `fincom-data` volume, isn't in backups, so connect again with a new SimpleFIN token after moving FinCom to this server.
- **Claude:** to let Claude Desktop or Claude Code read FinCom on the server, see “Connect FinCom to Claude” in the README. Point the connector’s `--url` at the server’s address.
